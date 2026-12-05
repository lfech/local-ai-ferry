"""Read-only preflight for the selected Docker deployment."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import socket
import subprocess
from typing import TYPE_CHECKING

from . import acceleration, assets, config, login, mcpo, research, statusline, testdeps, transfer, websearch
from .deployment import PROFILES, SERVING_OLLAMA, SERVING_WEBUI, TERMINAL_PROFILE, Step

if TYPE_CHECKING:
    from .cli import Compose


MINIMUM_COMPOSE = (2, 26, 1)
NATIVE_GPU_COMPOSE = (2, 30, 0)


# Run a Docker command in the deployment directory and return its trimmed stdout.
def docker_output(compose: Compose, command: list[str]) -> str:
    result = subprocess.run(
        command, cwd=compose.project_dir, env=compose.environment(compose.variables()),
        capture_output=True, encoding="utf-8", errors="replace", timeout=30, check=True,
    )

    return result.stdout.strip()


# Parse a Compose version and reject anything older than the supported minimum.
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
    if research.active(compose.settings):
        profiles += (research.PROFILE,)
    if compose.settings.login_enabled:
        profiles += (login.PROFILE,)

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
        raise ValueError(unavailable) from exc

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
            raise ValueError("The model volume does not exist yet. Run loaf download or loaf restore models.")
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
echo 'No local model manifests or saved definitions with blobs. Run loaf download or loaf restore models.' >&2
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
def check_ports(compose: Compose, services: dict) -> str:
    host = os.environ.get("DOCKER_HOST") if not os.environ.get("DOCKER_CONTEXT") else None
    if not host:
        host = docker_output(compose, ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
    if not host.startswith("unix://"):
        raise ValueError("Cannot test host ports from this Docker endpoint. Run status on the Docker host.")

    # Published ports of already running containers, which are allowed to keep their bindings.
    containers = compose_containers(compose, *SERVING_WEBUI)
    published = [
        port for container in containers if container["State"] == "running" for port in (container["Publishers"] or ())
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
DETAILS = {"verbose": False}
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

    # Run independent checks concurrently, but report their results in the declared order.
    def report_many(self, checks, *, status="OK"):
        """Run independent read-only checks at the same time and report them in their order."""
        with ThreadPoolExecutor(max_workers=max(1, min(8, len(checks)))) as pool:
            futures = [pool.submit(check_item) for _, check_item in checks]

        return [self.report(label, future.result, status=status) for (label, _), future in zip(checks, futures)]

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
def _docker_report(compose: Compose, report, cpu: bool):
    # Compose version checks are deferred so the report can turn errors into a status line.
    def compose_version():
        version = docker_output(compose, ["docker", "compose", "version", "--short"])
        return parse_compose_release(version), version

    print("\nDocker and Compose", flush=True)
    engine = report("Docker Engine version check", lambda: _engine_version(compose), status=None)
    if engine is not None:
        major, version = engine
        # Only an enabled terminal server uses the bridge isolation.
        warning = 26 <= major <= 27 and compose.settings.terminal_server_enabled
        detail = f"{version} — Open Terminal uses legacy bridge isolation" if warning else version
        print_result("WARN" if warning else "OK", "Docker Engine", detail)

    compose_release = report("Docker Compose", compose_version, status=None)
    if compose_release is not None:
        release, version = compose_release
        if release < NATIVE_GPU_COMPOSE and not cpu and compose.settings.gpu_backend == "cuda":
            print_result("WARN", "Docker Compose", f"{version} — uses NVIDIA device reservations for GPU access")
        else:
            print_result("OK", "Docker Compose", version)

    return engine[0] if engine is not None else 0


# Resolve Compose configuration, validate enabled secrets, and list optional services.
def _configuration(compose: Compose, report, cpu: bool):
    print("\nConfiguration", flush=True)
    print_result("OK", "Launcher configuration")
    if cpu:
        print_result("OK", "Inference mode", "CPU")

    services = report(
        "Compose configuration",
        lambda: json.loads(compose_output(compose, "config", "--format", "json"))["services"],
    )

    # Validate the key file without exposing its contents.
    if compose.settings.terminal_server_enabled:
        # Read the terminal server key to confirm it is present and valid.
        def terminal_secret():
            config.read_terminal_secret(compose.terminal_secret_file())
            return "valid"

        report("Terminal server key file", terminal_secret)
    if research.active(compose.settings):
        # Confirm the research secret file without printing it.
        def research_secret():
            config.read_research_secret(compose.research_secret_file())
            return "valid"

        report("Research key file", research_secret)
        # Resolve the APT source exactly as serving will, catching missing inputs now.
        if compose.settings.terminal_server_apt_source_file or compose.settings.terminal_server_apt_repository_dir:
            # Validate the source and local repository pair together.
            def terminal_apt():
                source, repository = compose.terminal_apt_inputs(serving=True)
                if repository is not None:
                    compose.repository_source(repository, source)
                return "valid"

            report("Terminal server APT configuration", terminal_apt)

    # Behind a proxy, also verify that the certificate names the configured host.
    if compose.settings.login_enabled:
        # Check the secret and certificate host, reporting the expected sign-in URL.
        def login_secret():
            values = login.read_secrets(login.secret_file(compose.settings, compose.project_dir))
            if not login.behind_proxy(compose.settings):
                return f"valid; browsers sign in at {login.url(compose.settings)}"
            if values["TLS_HOST"] != compose.settings.login_tls_host:
                raise ValueError(f"the certificate names {values['TLS_HOST']}, not [login] tls_host, "
                                 f"{compose.settings.login_tls_host}. Run 'loaf setup login-key'.")
            end = login.certificate_end(values)
            return (f"valid; certificate for {values['TLS_HOST']}" + (f" until {end}" if end else "")
                    + f"; a reverse proxy serves {login.url(compose.settings)}")

        report("Login secret file", login_secret)

    # Optional services are reported even when disabled, so stale images never go unnoticed.
    terminal_image = transfer.image_names(compose.namespace, include_terminal=True)[-1]
    optional = (
        (compose.settings.terminal_server_enabled, terminal_image, "terminal server"),
        (compose.settings.mcpo_enabled, mcpo.image_name(compose.namespace), "MCPO"),
        (compose.settings.web_search_enabled, websearch.image_name(compose.namespace), "web search"),
        (compose.settings.login_enabled, login.image_name(compose.namespace), "login"),
    )
    # Every research image, enabled when its [research.<service>] section is.
    needed = research.images(compose.settings, compose.namespace)
    tag = config.namespace_name(compose.namespace) or "latest"
    optional += tuple((f"{image}:{tag}" in needed, f"{image}:{tag}", "research") for image in research.ALL_IMAGES)

    for enabled, _, label in optional[:4]:
        print_result("OK" if enabled else "SKIP", f"Optional service {label}", "enabled" if enabled else "disabled")
    print_result("OK" if research.active(compose.settings) else "SKIP", "Optional service research",
                 research.describe_modes(compose.settings))

    return services, optional


# Inspect an image's platform and translate absence into actionable build/restore advice.
def _local_image(compose: Compose, image: str) -> str:
    try:
        return docker_output(compose, ["docker", "image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", image])
    except subprocess.CalledProcessError as exc:
        problem = (exc.stderr or "").strip() or str(exc)
        raise ValueError(f"{problem} Run loaf build, or loaf restore images on an offline host.") from exc


# Check all required images, mention stale optional ones, then run backend-specific GPU checks.
def _images_report(compose: Compose, reporter: _Reporter, cpu: bool, services: dict, optional):
    report = reporter.report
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
    found = reporter.report_many([(f"Local image {image}", lambda image=image: _local_image(compose, image))
                                  for image in names])
    available = {image for image, platform in zip(names, found) if platform is not None}

    # Disabled services may still have stale images; report them without failing readiness.
    for enabled, image, label in optional:
        if enabled or image in images:
            continue
        try:
            platform = _local_image(compose, image)
        except ValueError:
            # The images of research services that are off are listed only when present.
            if label != "research":
                print_result("SKIP", f"Local image {image}", f"{label} is disabled")
        else:
            print_result("OK", f"Optional local image {image}", platform)

    # GPU validation only makes sense for a present backend image and the matching host stack.
    if rocm:
        _amd_report(compose, reporter, sorted(backend_images & available))
    elif not cpu:
        for image in sorted(backend_images & available):
            report(f"NVIDIA GPU access for {image}", lambda: check_gpu(compose, image))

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
    hint = "See docs/launcher.md#serve-on-amd-gpus."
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
                          "missing; build the loaf-ollama-rocm recipe with [images] ollama_image = loaf-ollama-rocm")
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
def _storage_report(compose: Compose, reporter: _Reporter, services: dict, backend_images: set,
                    available: set) -> None:
    print("\nStorage and networking", flush=True)
    helper = next(iter(sorted(backend_images & available)), None)

    if helper is not None:
        reporter.report_many([
            (f"Volume {volume}",
             lambda volume=volume, role=role: check_volume(compose, helper, volume, models=role == "ollama"))
            for volume, role in transfer.volume_names(compose.namespace).items()])
    else:
        print_result("SKIP", "Volume mount checks", "Requires a local Ollama serving image")

    reporter.report("WebUI host ports", lambda: check_ports(compose, services))


# Validate staged adapters, the serving dispatcher, and each enabled research component.
def _research_report(compose: Compose, reporter: _Reporter, available: set) -> None:
    """Research readiness: the staged adapters, the dispatcher in the serving Ollama and the controller."""
    print("\nResearch", flush=True)
    image = research.image_name(compose.namespace)
    config_volume, _ = research.volume_names(compose.namespace)

    # Ask the image's client to list staged adapters from the read-only config volume.
    def staged():
        if image not in available:
            raise ValueError(f"needs the local image {image}. Run loaf build.")
        if not volume_exists(compose, config_volume):
            raise ValueError(f"volume {config_volume} does not exist. Run loaf download research or loaf restore research.")

        mount = f"type=volume,source={config_volume},target=/research/config,volume-nocopy,readonly"
        listed = json.loads(docker_output(compose, [
            *probe_container("--mount", mount, "--entrypoint", "python3"),
            image, research.CLIENT[1], "staged"]))["adapters"]
        if not listed:
            raise ValueError(f"no adapters in {config_volume}. Run loaf download research.")

        return f"{len(listed)} in {config_volume}; {research.describe(compose.settings)}"

    reporter.report("Staged research adapters", staged)
    containers = reporter.report("Research containers", lambda: compose_containers(compose), status=None)
    if containers is None:
        return

    running = {item["Service"]: item.get("Health") for item in containers if item["State"] == "running"}
    serving = [service for service in SERVING_OLLAMA if service in running]
    if not serving:
        print_result("SKIP", "Research dispatcher", "no serving profile runs")
    else:
        # Verify the dispatcher from inside the running serving container.
        def dispatcher():
            profile = "offline" if serving[0] == "ollama-offline" else "online"
            try:
                docker_output(compose, compose.command(research.dispatcher_check(profile)))
            except subprocess.CalledProcessError as exc:
                raise ValueError(f"{serving[0]} has no research dispatcher. It started before [research] enabled = "
                                 "true or from an image without the research hook: run loaf build, then loaf run "
                                 "with its profile.") from exc
            return f"{serving[0]} port {research.DISPATCHER_PORT}"

        reporter.report("Research dispatcher", dispatcher)

    for component in research.COMPONENTS:
        selected = research.mode(compose.settings, component.name)
        if selected == "false":
            continue

        up = [service for service in component.services if service in running]
        if not up:
            starts = "the serving profile" if selected == "true" else "loaf run research"
            print_result("SKIP", component.label, f"stopped; it starts with {starts}")
            continue
        if len(up) < len(component.services):
            missing = ", ".join(service for service in component.services if service not in up)
            reporter.fail(component.label, f"{missing} not running; run loaf run research")
            continue
        if health := [f"{service} {running[service]}" for service in up if running[service] not in (None, "", "healthy")]:
            reporter.fail(component.label, ", ".join(health))
            continue
        if component.name == "telemetry":
            # Read the collector's delivery counters from inside its container.
            def collector():
                counts = json.loads(docker_output(compose, compose.command(research.collector_counts_step())))
                return research.describe_counts(counts)

            line, dropped = reporter.report(component.label, collector, status=None) or ("", False)
            if line:
                # Dropped data is lost for that destination only; the run records stay complete.
                print_result("WARN" if dropped else "OK", component.label, f"running; {line}")
        elif component.name == "controller":
            # With -v, include the controller's runner list in the status detail.
            def runners():
                output = docker_output(compose, compose.command(research.client_step("runners")))
                return "running\n" + output if compose.verbose else "running"

            reporter.report(component.label, runners)
        else:
            address = research.web_url(getattr(compose.settings, f"research_{component.name}_bind_address"),
                                       getattr(compose.settings, f"research_{component.name}_port"))
            print_result("OK", component.label, f"running at {address}")


# Run readiness with detail verbosity scoped to this call.
def check(compose: Compose, *, cpu: bool = False) -> bool:
    DETAILS["verbose"] = compose.verbose

    try:
        return _check(compose, cpu=cpu)
    finally:
        DETAILS["verbose"] = False


# Run every readiness phase in order, stopping when configuration cannot be resolved.
def _check(compose: Compose, *, cpu: bool) -> bool:
    reporter = _Reporter()
    report = reporter.report

    # Versions and configuration gate the later filesystem, network and image checks.
    docker_major = _docker_report(compose, report, cpu)
    services, optional = _configuration(compose, report, cpu)
    if services is None:
        return False

    images = _images_report(compose, reporter, cpu, services, optional)
    if images is None:
        return False

    _storage_report(compose, reporter, services, *images)
    if research.active(compose.settings):
        _research_report(compose, reporter, images[1])

    # The test-suite table reuses the results already gathered above where possible.
    testdeps.print_suites(verbose=compose.verbose, statuses=testdeps.check(
        compose.namespace, compose.settings, images=images[1], docker=True, docker_major=docker_major,
        gpu=reporter.gpu, python=testdeps.test_python(compose.project_dir, assets.debian_package()),
    ))
    return not reporter.failed
