"""Read-only preflight for the selected Docker deployment."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import socket
import subprocess
from typing import TYPE_CHECKING, Any

from . import acceleration, assets, config, insight, luntu, mcpo, setup, statusline, testdeps, training, transfer, websearch
from .deployment import LUNTU_PROFILE, PROFILES, SERVING_OLLAMA, SERVING_WEBUI, TERMINAL_PROFILE, Step

if TYPE_CHECKING:
    from .cli import Compose


MINIMUM_COMPOSE = (2, 26, 1)


# Run a Docker command in the deployment directory and return its trimmed stdout.
def docker_output(compose: Compose, command: list[str]) -> str:
    result = subprocess.run(
        command, cwd=compose.project_dir, env=compose.environment(compose.variables()),
        capture_output=True, encoding="utf-8", errors="replace", timeout=30, check=True,
    )

    return result.stdout.strip()


# Parse a Compose version and reject anything older than the supported minimum (GEN-1).
def parse_compose_release(version: str) -> tuple[int, int, int]:
    match = re.match(r"v?(\d+)\.(\d+)(?:\.(\d+))?(?=$|[-+])", version)
    if not match:
        raise ValueError(f"Unrecognized Docker Compose version {version!r}.")

    major, minor, patch = match.groups()
    release = int(major), int(minor), int(patch or 0)
    if release < MINIMUM_COMPOSE:
        raise ValueError(f"Found {version!r}. Compose 2.26.1 or newer is required.")

    return release


# Build the profile set for a Compose query, including optional services that are enabled.
def compose_output(compose: Compose, *arguments: str) -> str:
    profiles = ((*PROFILES, TERMINAL_PROFILE) if compose.settings.terminal_server_enabled else PROFILES)

    if compose.settings.mcpo_enabled:
        profiles += (mcpo.PROFILE,)
    if compose.settings.web_search_enabled:
        profiles += (websearch.PROFILE,)
    if insight.active(compose.settings):
        profiles += (insight.PROFILE,)
    profiles += (LUNTU_PROFILE,)

    step = Step(profiles, arguments)
    if compose.verbose >= 2:
        compose.trace(step)

    return docker_output(compose, compose.command(step))


# Build a one-shot probe container: no network, no writes, and no image pull.
def probe_container(*options: str) -> list[str]:
    return ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only", *options]


# Confirm that Docker can expose at least one GPU to the serving image.
def check_gpu(compose: Compose, image: str) -> str:
    unavailable = "Docker could not verify GPU access. Run 'loaf status --cpu' for CPU readiness."

    try:
        devices = docker_output(compose, probe_container(
            "--gpus", "all", "--entrypoint", "timeout", image, "10s", "nvidia-smi", "-L",
        ))
    except subprocess.SubprocessError as exc:
        raise ValueError(setup.NVIDIA_RUNTIME_HINT if setup.nvidia_runtime_missing() else unavailable) from exc

    if not any(line.startswith("GPU ") for line in devices.splitlines()):
        raise ValueError(unavailable)

    return devices


# Start the ROCm discovery probe and return Ollama's device log.
def rocm_probe(compose: Compose, image: str) -> str:
    """Start Ollama in a network-disabled probe container with the ROCm devices and return its discovery log."""

    command = probe_container(
        *acceleration.probe_options(compose.settings), "--tmpfs", "/tmp", "--tmpfs", "/root", "--tmpfs", "/ollama",
        "--entrypoint", "sh", image, "-c", acceleration.DISCOVERY_SCRIPT)
    result = subprocess.run(command, cwd=compose.project_dir, env=compose.environment(compose.variables()),
                            capture_output=True, encoding="utf-8", errors="replace", timeout=90)

    if result.returncode:
        detail = result.stderr.strip().splitlines() or ["no output"]
        raise ValueError(f"Docker could not start the probe: {detail[-1]}")

    return result.stdout


# Distinguish a missing volume from a Docker failure.
def volume_exists(compose: Compose, volume: str) -> bool:
    try:
        docker_output(compose, ["docker", "volume", "inspect", volume])
    except subprocess.CalledProcessError as exc:
        if "no such volume" not in (exc.stderr or "").lower():
            raise
        return False

    return True


# Verify that a volume can be mounted read-only, and for models that usable model data exists.
def check_volume(compose: Compose, image: str, volume: str, *, models: bool) -> str:
    if not volume_exists(compose, volume):
        if models:
            raise ValueError("The model volume does not exist yet. Run loaf download or loaf model import PATH --as NAME.")
        return "will be created on first startup"

    mount = f"type=volume,source={volume},target=/check,volume-nocopy,readonly"
    script = "ls -A /check >/dev/null"
    # Model data is valid with either manifests or saved definitions backed by complete blobs.
    if models:
        script = """\
set -eu
ls -A /check >/dev/null
for catalog in /check/models/manifests /check/models/manifests-v2; do
    if [ -d "$catalog" ] && [ -n "$(find -L "$catalog" -type f -print -quit)" ]; then
        exit 0
    fi
done
if [ -d /check/config ] && [ -d /check/models/blobs ] &&
    [ -n "$(find /check/config -type f -name '*.model' -print -quit)" ] &&
    [ -n "$(find /check/models/blobs -type f -name 'sha256-*' ! -name '*-partial*' -print -quit)" ]; then
    exit 0
fi
echo 'No local model manifests or saved definitions with blobs. Run loaf download or loaf model import PATH --as NAME.' >&2
exit 1
"""

    # Mount read-only in a disposable container; the script decides success.
    docker_output(compose, probe_container(
        "--env", "NVIDIA_VISIBLE_DEVICES=void", "--mount", mount, "--entrypoint", "/bin/sh", image, "-c", script,
    ))

    return "readable; local model data found" if models else "readable"


# Accept both the JSON array and newline-delimited output of different Compose versions.
def compose_containers(compose: Compose, *services: str) -> list[dict]:
    output = compose_output(compose, "ps", "--format", "json", *services)

    # Compose versions emit either newline-delimited objects or a JSON array.
    return json.loads(output) if output.startswith("[") else [json.loads(line) for line in output.splitlines()]


# Map wildcard binds to loopback so a bind probe stays local while still detecting conflicts.
def probe_address(address: str) -> str:
    """Probe wildcard binds on loopback; it still conflicts with a wildcard listener."""
    return {"0.0.0.0": "127.0.0.1", "": "127.0.0.1", "::": "::1", "::0": "::1"}.get(address, address)


# Ensure the WebUI host ports are either already owned by this deployment or free to bind.
def check_ports(compose: Compose, services: dict, containers: list[dict]) -> str:
    host = os.environ.get("DOCKER_HOST") if not os.environ.get("DOCKER_CONTEXT") else None
    if not host:
        host = docker_output(compose, ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
    if not host.startswith("unix://"):
        raise ValueError("Cannot test host ports from this Docker endpoint. Run status on the Docker host.")

    # Published ports of the running WebUI containers, which are allowed to keep their bindings.
    published = [
        port for container in containers if container.get("Service") in SERVING_WEBUI and container["State"] == "running"
        for port in (container["Publishers"] or ())
    ]

    # Configured host ports from the resolved Compose services.
    ports = {
        (port.get("host_ip") or "0.0.0.0", int(port["published"]), port.get("protocol", "tcp"))
        for service in SERVING_WEBUI for port in services[service].get("ports", ())
    }
    results = []

    for address, number, protocol in sorted(ports):
        endpoint = f"[{address}]:{number}" if ":" in address else f"{address}:{number}"
        wildcard = "::" if ":" in address else "0.0.0.0"
        if any(
            item["PublishedPort"] == number and item["Protocol"] == protocol and item["URL"] in (address, wildcard)
            for item in published
        ):
            results.append(f"{endpoint}/{protocol} belongs to this deployment")
            continue
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        kind = socket.SOCK_DGRAM if protocol == "udp" else socket.SOCK_STREAM
        # CodeQL py/bind-socket-all-network-interfaces: this probe is transient and
        # only checks port availability. Probe wildcard binds on loopback, which
        # still conflicts with a process holding 0.0.0.0/:: on the same port.
        address_to_probe = probe_address(address)
        try:
            with socket.socket(family, kind) as probe:
                if os.name != "nt":
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                probe.bind((address_to_probe, number))
                if kind == socket.SOCK_STREAM:
                    probe.listen()
        except OSError as exc:
            raise ValueError(f"Cannot bind {endpoint}/{protocol}. {exc.strerror}") from exc
        results.append(f"{endpoint}/{protocol} available")

    return ", ".join(results) or "no configured host ports"


# With --verbose, status shows the details of every check; otherwise only those of warnings and failures.
DETAILS: dict[str, int] = {"verbose": False}
STATES = {"OK": "ok", "WARN": "warn", "FAIL": "fail", "SKIP": "skip"}


# Print one status line and indent any details that the verbosity or status makes relevant.
def print_result(status: str, label: str, detail: str = "") -> None:
    # CodeQL py/clear-text-logging-sensitive-data: detail holds endpoints, image
    # references and error text, never key material; secrets are only read to
    # validate their file and are not passed to this reporter.
    shown = DETAILS["verbose"] or status in ("WARN", "FAIL")
    lines = detail.strip().splitlines() if shown else []

    print("  " + statusline.line(label, STATES[status], lines[0] if lines else ""), flush=True)
    for line in lines[1:]:
        print(f"    {line}", flush=True)


# Accumulate pass/fail state while printing each individual check.
class _Reporter:
    # Track overall failure and the optional GPU probe result.
    def __init__(self):
        self.failed = False
        # Whether the GPU probe found a usable GPU, for the test suite table; None when it did not run.
        self.gpu = None

    # Mark the whole readiness run as failed.
    def fail(self, label, detail):
        self.failed = True
        print_result("FAIL", label, detail)

    # Convert check exceptions into a failure line and return the check's value.
    def report(self, label, check_item, *, status="OK"):
        try:
            value = check_item()
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            self.failed = True
            details = getattr(exc, "stderr", None) or str(exc)
            print_result("FAIL", label, details)
            return None

        if status is not None:
            print_result(status, label, value if isinstance(value, str) else "")

        return value


# Validate the Docker Engine version and return its major version with the raw string.
def _engine_version(compose: Compose):
    version = docker_output(compose, ["docker", "version", "--format", "{{.Server.Version}}"])
    match = re.match(r"(\d+)\.", version)
    if not match:
        raise ValueError(f"Unrecognized Docker Engine version {version!r}.")

    major = int(match[1])
    if major < 26 and compose.settings.terminal_server_enabled:
        raise ValueError(f"Found {version!r}. Open Terminal requires Docker Engine 26 or newer.")
    if major < 26 and compose.settings.mcpo_enabled:
        raise ValueError(f"Found {version!r}. MCPO requires Docker Engine 26 or newer.")

    return major, version


# Report Docker and Compose versions, with warnings for older-but-usable combinations.
def _docker_report(compose: Compose, report, early: dict):
    # Parse the version that _check fetched, so the report can turn errors into a status line.
    def compose_version():
        version = early["compose"].result()
        return parse_compose_release(version), version

    print("\nDocker and Compose", flush=True)
    engine = report("Docker Engine version check", early["engine"].result, status=None)
    if engine is not None:
        major, version = engine
        # Only an enabled terminal server uses the bridge isolation.
        warning = 26 <= major <= 27 and compose.settings.terminal_server_enabled
        detail = f"{version} — Open Terminal uses legacy bridge isolation" if warning else version
        print_result("WARN" if warning else "OK", "Docker Engine", detail)

    compose_release = report("Docker Compose", compose_version, status=None)
    if compose_release is not None:
        print_result("OK", "Docker Compose", compose_release[1])

    return engine[0] if engine is not None else 0


# Resolve Compose configuration, validate enabled secrets, and list optional services.
def _configuration(compose: Compose, report, cpu: bool, early: dict):
    print("\nConfiguration", flush=True)
    print_result("OK", "Launcher configuration")
    if cpu:
        print_result("OK", "Inference mode", "CPU")

    services = report("Compose configuration", lambda: json.loads(early["config"].result())["services"])

    if reason := luntu.unreadable(compose.project_dir, compose.namespace):
        def unreadable():
            raise ValueError(reason)

        report("Settings database", unreadable)
    elif luntu.has_store(compose.project_dir, compose.namespace):
        print_result("OK", "Settings database", f"in the volume {luntu.volume_name(compose.namespace)}")
    else:
        print_result("SKIP", "Settings database", "the first 'loaf run' creates it from the settings files")

    # Resolve the APT source exactly as serving will, catching missing inputs now.
    if compose.settings.terminal_server_apt_source_file or compose.settings.terminal_server_apt_repository_dir:
        # Validate the source and local repository pair together.
        def terminal_apt():
            source, repository = compose.terminal_apt_inputs(serving=True)
            if repository is not None:
                compose.repository_source(repository, source)
            return "valid"

        report("Terminal server APT configuration", terminal_apt)

    # Optional services are reported even when disabled, so stale images never go unnoticed.
    terminal_image = transfer.image_names(compose.namespace, include_terminal=True)[-1]
    optional: tuple[tuple[bool, str, str], ...] = (
        (compose.settings.terminal_server_enabled, terminal_image, "terminal server"),
        (compose.settings.mcpo_enabled, mcpo.image_name(compose.namespace), "MCPO"),
        (compose.settings.web_search_enabled, websearch.image_name(compose.namespace), "web search"),
    )
    # Every image of the insight and research profiles, enabled when its service needs it.
    needed = insight.images(compose.settings, compose.namespace)
    tag = config.namespace_name(compose.namespace) or "latest"
    optional += tuple((f"{image}:{tag}" in needed, f"{image}:{tag}", "insight") for image in (*insight.ALL_IMAGES, training.PREPARE_IMAGE))

    for enabled, _, label in optional[:4]:
        print_result("OK" if enabled else "SKIP", f"Optional service {label}", "enabled" if enabled else "disabled")
    print_result("OK", "Luntu", "always on")
    print_result("OK" if insight.active(compose.settings) else "SKIP", "Insight services",
                 insight.describe_modes(compose.settings))

    return services, optional


# Inspect an image's platform and translate absence into actionable build/restore advice.
def _local_image(compose: Compose, image: str) -> str:
    try:
        return docker_output(compose, ["docker", "image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", image])
    except subprocess.CalledProcessError as exc:
        problem = (exc.stderr or "").strip() or str(exc)
        raise ValueError(f"{problem} Run loaf build, or loaf import images on an offline host.") from exc


# Check all required images, mention stale optional ones, then run backend-specific GPU checks.
def _images_report(compose: Compose, reporter: _Reporter, cpu: bool, services: dict, optional, pool):
    # Required images are the serving backend, WebUI, download helper and every enabled optional service.
    try:
        backend_images = {services[service]["image"] for service in SERVING_OLLAMA}
        images = backend_images | {services[service]["image"] for service in (*SERVING_WEBUI, "ollama-download")}
        images.add(transfer.image_names(compose.namespace)[0])
        for enabled, image, _ in optional:
            if enabled:
                images.add(image)
    except KeyError as exc:
        print_result("FAIL", "Serving configuration", f"Missing service or image {exc}")
        return None

    rocm = not cpu and compose.settings.gpu_backend == "rocm"
    print("\nLocal images" if cpu or rocm else "\nLocal images and GPU", flush=True)
    names = sorted(images)
    stale = [(image, label, pool.submit(_local_image, compose, image))
             for enabled, image, label in optional if not enabled and image not in images]
    found = [reporter.report(f"Local image {image}", future.result)
             for image, future in [(image, pool.submit(_local_image, compose, image)) for image in names]]
    available = {image for image, platform in zip(names, found) if platform is not None}

    # Disabled services may still have stale images; report them without failing readiness.
    for image, label, future in stale:
        try:
            platform = future.result()
        except ValueError:
            # The images of insight services that are off are listed only when present.
            if label != "insight":
                print_result("SKIP", f"Local image {image}", f"{label} is disabled")
        else:
            print_result("OK", f"Optional local image {image}", platform)

    return backend_images, available


# Report host ROCm prerequisites, then probe each backend image for runtime and GPU discovery.
def _amd_report(compose: Compose, reporter: _Reporter, images: list[str]) -> None:
    """AMD readiness: the essentials, and with -v every host file, the image runtime and Ollama's discovery log."""
    settings, verbose = compose.settings, compose.verbose
    print("\nAMD GPU (ROCm)", flush=True)
    selected = acceleration.platform(settings)
    print_result("OK", "Platform", f"{selected} ({'detected' if settings.gpu_platform == 'auto' else 'configured'})")
    missing = acceleration.missing_host_files(settings)

    # Verbose output lists every expected host path, not just the first missing one.
    if verbose:
        for path in acceleration.host_files(settings):
            print_result("FAIL" if path in missing else "OK", f"Host file {path}",
                         "missing" if path in missing else "present")
        print_result("OK", "Visible GPUs", settings.rocr_visible_devices or "all")

    # Without the host devices and libraries, probing images would only produce misleading failures.
    hint = "See docs/loaf/launcher.md#serve-on-amd-gpus."
    if missing:
        reporter.fail("Host devices and libraries", f"missing {', '.join(map(str, missing))}. {hint}")
        for image in images:
            print_result("SKIP", f"ROCm GPU in {image}", "requires the host devices and libraries")
        return

    print_result("OK", "Host devices and libraries",
                 f"{len(acceleration.host_files(settings))} present" + ("" if verbose else "; -v lists them"))

    # Record the probe result for the test-suite table and inspect each available image.
    reporter.gpu = False
    for image in images:
        try:
            log = rocm_probe(compose, image)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            reporter.fail(f"ROCm GPU in {image}", str(exc))
            continue

        runtime = acceleration.rocm_runtime(log)
        if not runtime:
            reporter.fail(f"ROCm runtime in {image}",
                          "missing; set [images] ollama_mode = rocm with a -rocm ollama_image and build")
        elif verbose:
            print_result("OK", f"ROCm runtime in {image}", runtime)
        discovery = "\n".join(acceleration.discovery_log(log)) if verbose else ""
        if problem := acceleration.no_rocm_gpu(log):
            reporter.fail(f"ROCm GPU in {image}",
                          f"{problem} {hint}" + (f"\n{discovery}" if verbose else "\nRun loaf -v status for "
                                                 "Ollama's discovery log."))
        else:
            reporter.gpu = True
            print_result("OK", f"ROCm GPU in {image}",
                         "; ".join(acceleration.rocm_devices(log)) + (f"\n{discovery}" if verbose else ""))


# Check volume mounts with any available Ollama image, then test the WebUI ports.
def _storage_report(reporter: _Reporter, late: dict) -> None:
    print("\nStorage and networking", flush=True)
    if late["volumes"]:
        for volume, future in late["volumes"].items():
            reporter.report(f"Volume {volume}", future.result)
    else:
        print_result("SKIP", "Volume mount checks", "Requires a local Ollama serving image")

    reporter.report("WebUI host ports", late["ports"].result)


# Validate each enabled component of the insight and research profiles (INS-4).
def _insight_report(compose: Compose, reporter: _Reporter, containers) -> None:
    """Readiness of the insight and research profiles: the dashboards, the collector and Luntu.

    containers returns the running containers, which status fetched earlier.
    """
    print("\nResearch and insight", flush=True)
    containers = reporter.report("Insight containers", containers, status=None)
    if containers is None:
        return

    running = {item["Service"]: item.get("Health") for item in containers if item["State"] == "running"}

    # Read the collector's delivery counters from inside its container.
    def collector():
        counts = json.loads(docker_output(compose, compose.command(insight.collector_counts_step())))
        return insight.describe_counts(counts)

    # A component is ready when all its services run and none reports a health other than healthy.
    def ready(component):
        return all(running.get(service, "missing") in (None, "", "healthy") for service in component.services)

    # The probes inside running containers are independent, so they run at the same time.
    with ThreadPoolExecutor(max_workers=1) as pool:
        probes = {}
        if insight.enabled(compose.settings, "telemetry") and ready(insight.COMPONENT["telemetry"]):
            probes["telemetry"] = pool.submit(collector)

        for component in insight.DISPLAY_COMPONENTS:
            if not insight.enabled(compose.settings, component.name):
                continue

            members = luntu.SERVICES if component.name == "ui" else component.services
            start = "loaf run" if component.name == "ui" else "loaf run insight"
            up = [service for service in members if service in running]
            if not up:
                print_result("SKIP", component.label, f"stopped; start it with {start}")
                continue
            if len(up) < len(members):
                missing = ", ".join(service for service in members if service not in up)
                reporter.fail(component.label, f"{missing} not running; run {start}")
                continue
            if health := [f"{service} {running[service]}" for service in up
                          if running[service] not in (None, "", "healthy")]:
                reporter.fail(component.label, ", ".join(health))
                continue
            if component.name == "telemetry":
                line, dropped = reporter.report(component.label, probes["telemetry"].result, status=None) or ("", False)
                if line:
                    # Dropped data is lost for that destination only.
                    print_result("WARN" if dropped else "OK", component.label, f"running; {line}")
            elif component.name == "ui":
                address = insight.research_url(compose.settings.research_ui_port)
                print_result("OK", component.label, f"running at {address}")
            else:
                address = insight.dashboard_url(compose.settings, component.name)
                print_result("OK", component.label, f"running at {address}")


# Run readiness with detail verbosity scoped to this call (STS-1).
def check(compose: Compose, *, cpu: bool = False) -> bool:
    DETAILS["verbose"] = compose.verbose

    try:
        return _check(compose, cpu=cpu)
    finally:
        DETAILS["verbose"] = False


# Run every readiness phase in order, stopping when configuration cannot be resolved.
def _check(compose: Compose, *, cpu: bool) -> bool:
    """Status asks Docker only read-only questions, so it asks each as soon as its inputs are known and prints
    the answers in the report's order: it waits for the slowest question of each stage instead of their sum."""
    with ThreadPoolExecutor(max_workers=16) as pool:
        return _report(compose, cpu, pool)


# Print the readiness sections in order while their Docker queries run in the pool.
def _report(compose: Compose, cpu: bool, pool: ThreadPoolExecutor) -> bool:
    reporter = _Reporter()
    report = reporter.report
    early = {
        "engine": pool.submit(_engine_version, compose),
        "compose": pool.submit(docker_output, compose, ["docker", "compose", "version", "--short"]),
        "config": pool.submit(compose_output, compose, "config", "--format", "json"),
        "containers": pool.submit(compose_containers, compose),
    }

    # Versions and configuration gate the later filesystem, network and image checks.
    docker_major = _docker_report(compose, report, early)
    services, optional = _configuration(compose, report, cpu, early)
    if services is None:
        return False

    images = _images_report(compose, reporter, cpu, services, optional, pool)
    if images is None:
        return False
    backend_images, available = images

    # The probes that need the local images start together; the GPU lines end the images section.
    present = sorted(backend_images & available)
    rocm = not cpu and compose.settings.gpu_backend == "rocm"
    helper = next(iter(present), None)
    late: dict[str, Any] = {
        "gpu": {} if cpu or rocm else {image: pool.submit(check_gpu, compose, image) for image in present},
        "volumes": {} if helper is None else {
            volume: pool.submit(check_volume, compose, helper, volume, models=role == "models")
            for volume, role in transfer.volume_names(compose.namespace).items()},
        "ports": pool.submit(lambda: check_ports(compose, services, early["containers"].result())),
    }
    # GPU validation only makes sense for a present backend image and the matching host stack.
    if rocm:
        _amd_report(compose, reporter, present)
    for image, future in late["gpu"].items():
        report(f"NVIDIA GPU access for {image}", future.result)

    _storage_report(reporter, late)
    _insight_report(compose, reporter, early["containers"].result)

    # The test-suite table reuses the results already gathered above where possible.
    testdeps.print_suites(verbose=bool(compose.verbose), statuses=testdeps.check(
        compose.namespace, compose.settings, images=images[1], docker=True, docker_major=docker_major,
        gpu=reporter.gpu, python=testdeps.test_python(compose.project_dir, assets.debian_package()),
    ))
    return not reporter.failed
