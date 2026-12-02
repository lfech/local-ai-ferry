"""Read-only preflight for the selected Docker deployment."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
from typing import TYPE_CHECKING

from . import acceleration, assets, config, mcpo, testdeps, transfer, websearch
from .deployment import PROFILES, SERVING_OLLAMA, SERVING_WEBUI, TERMINAL_PROFILE, Step

if TYPE_CHECKING:
    from .cli import Compose


MINIMUM_COMPOSE = (2, 26, 1)
NATIVE_GPU_COMPOSE = (2, 30, 0)


def docker_output(compose: Compose, command: list[str]) -> str:
    result = subprocess.run(
        command, cwd=compose.project_dir, env=compose.environment(compose.variables()),
        capture_output=True, encoding="utf-8", errors="replace", timeout=30, check=True,
    )
    return result.stdout.strip()


def parse_compose_release(version: str) -> tuple[int, int, int]:
    match = re.match(r"v?(\d+)\.(\d+)(?:\.(\d+))?(?=$|[-+])", version)
    if not match:
        raise ValueError(f"Unrecognized Docker Compose version {version!r}.")
    major, minor, patch = match.groups()
    release = int(major), int(minor), int(patch or 0)
    if release < MINIMUM_COMPOSE:
        raise ValueError(f"Found {version!r}. Compose 2.26.1 or newer is required.")
    return release


def compose_output(compose: Compose, *arguments: str) -> str:
    profiles = ((*PROFILES, TERMINAL_PROFILE) if compose.settings.terminal_server_enabled else PROFILES)
    if compose.settings.mcpo_enabled:
        profiles += (mcpo.PROFILE,)
    if compose.settings.web_search_enabled:
        profiles += (websearch.PROFILE,)
    step = Step(profiles, arguments)
    if compose.verbose:
        compose.trace(step)
    return docker_output(compose, compose.command(step))


def probe_container(*options: str) -> list[str]:
    return ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only", *options]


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


def check_rocm(compose: Compose, image: str) -> str:
    """Start Ollama in a network-disabled probe container with the ROCm devices and require a ROCm GPU."""
    if missing := acceleration.missing_host_files(compose.settings):
        raise ValueError(f"The host lacks {', '.join(map(str, missing))}.")
    command = probe_container(
        *acceleration.probe_options(compose.settings), "--tmpfs", "/tmp", "--tmpfs", "/root", "--tmpfs", "/ollama",
        "--entrypoint", "sh", image, "-c", acceleration.DISCOVERY_SCRIPT)
    result = subprocess.run(command, cwd=compose.project_dir, env=compose.environment(compose.variables()),
                            capture_output=True, encoding="utf-8", errors="replace", timeout=90)
    if result.returncode:
        detail = result.stderr.strip().splitlines() or ["no output"]
        raise ValueError(f"Docker could not start the probe: {detail[-1]}")
    acceleration.require_rocm(result.stdout)
    return "; ".join(acceleration.rocm_devices(result.stdout))


def check_volume(compose: Compose, image: str, volume: str, *, models: bool) -> str:
    try:
        docker_output(compose, ["docker", "volume", "inspect", volume])
    except subprocess.CalledProcessError as exc:
        if "no such volume" not in (exc.stderr or "").lower():
            raise
        if models:
            raise ValueError("The model volume does not exist yet. Run loaf download or loaf restore models.") from exc
        return "will be created on first startup"
    mount = f"type=volume,source={volume},target=/check,volume-nocopy,readonly"
    script = "ls -A /check >/dev/null"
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
    docker_output(compose, probe_container(
        "--env", "NVIDIA_VISIBLE_DEVICES=void", "--mount", mount, "--entrypoint", "/bin/sh", image, "-c", script,
    ))
    return "readable; local model data found" if models else "readable"


def compose_containers(compose: Compose, *services: str) -> list[dict]:
    output = compose_output(compose, "ps", "--format", "json", *services)
    # Compose versions emit either newline-delimited objects or a JSON array.
    return json.loads(output) if output.startswith("[") else [json.loads(line) for line in output.splitlines()]


def probe_address(address: str) -> str:
    """Probe wildcard binds on loopback; it still conflicts with a wildcard listener."""
    return {"0.0.0.0": "127.0.0.1", "": "127.0.0.1", "::": "::1", "::0": "::1"}.get(address, address)


def check_ports(compose: Compose, services: dict) -> str:
    host = os.environ.get("DOCKER_HOST") if not os.environ.get("DOCKER_CONTEXT") else None
    if not host:
        host = docker_output(compose, ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
    if not host.startswith("unix://"):
        raise ValueError("Cannot test host ports from this Docker endpoint. Run status on the Docker host.")

    containers = compose_containers(compose, *SERVING_WEBUI)
    published = [
        port for container in containers if container["State"] == "running" for port in (container["Publishers"] or ())
    ]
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


def print_result(status: str, label: str, detail: str = "") -> None:
    # CodeQL py/clear-text-logging-sensitive-data: detail holds endpoints, image
    # references and error text, never key material; secrets are only read to
    # validate their file and are not passed to this reporter.
    lines = detail.strip().splitlines()
    prefix = f"  {status:<4}  {label}"
    print(prefix + (f" — {lines[0]}" if lines else ""), flush=True)
    for line in lines[1:]:
        print(f"        {line}", flush=True)


class _Reporter:
    def __init__(self):
        self.failed = False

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


def _docker_report(compose: Compose, report, cpu: bool):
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


def _configuration(compose: Compose, report, cpu: bool):
    print("\nConfiguration", flush=True)
    print_result("OK", "Launcher configuration")
    if cpu:
        print_result("OK", "Inference mode", "CPU")
    services = report(
        "Compose configuration",
        lambda: json.loads(compose_output(compose, "config", "--format", "json"))["services"],
    )
    if compose.settings.terminal_server_enabled:
        def terminal_secret():
            config.read_terminal_secret(compose.terminal_secret_file())
            return "valid"

        report("Terminal server key file", terminal_secret)
        if compose.settings.terminal_server_apt_source_file or compose.settings.terminal_server_apt_repository_dir:
            def terminal_apt():
                source, repository = compose.terminal_apt_inputs(serving=True)
                if repository is not None:
                    compose.repository_source(repository, source)
                return "valid"

            report("Terminal server APT configuration", terminal_apt)
    # Optional services are reported even when disabled, so stale images never go unnoticed.
    terminal_image = transfer.image_names(compose.namespace, include_terminal=True)[-1]
    optional = (
        (compose.settings.terminal_server_enabled, terminal_image, "terminal server"),
        (compose.settings.mcpo_enabled, mcpo.image_name(compose.namespace), "MCPO"),
        (compose.settings.web_search_enabled, websearch.image_name(compose.namespace), "web search"),
    )
    for enabled, _, label in optional:
        print_result("OK" if enabled else "SKIP", f"Optional service {label}", "enabled" if enabled else "disabled")
    return services, optional


def _local_image(compose: Compose, image: str) -> str:
    try:
        return docker_output(compose, ["docker", "image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", image])
    except subprocess.CalledProcessError as exc:
        problem = (exc.stderr or "").strip() or str(exc)
        raise ValueError(f"{problem} Run loaf build, or loaf restore images on an offline host.") from exc


def _images_report(compose: Compose, report, cpu: bool, services: dict, optional):
    try:
        backend_images = {services[service]["image"] for service in SERVING_OLLAMA}
        images = backend_images | {services[service]["image"] for service in (*SERVING_WEBUI, "ollama-online")}
        images.add(transfer.image_names(compose.namespace)[0])
        for enabled, image, _ in optional:
            if enabled:
                images.add(image)
    except KeyError as exc:
        print_result("FAIL", "Serving configuration", f"Missing service or image {exc}")
        return None
    print("\nLocal images" if cpu else "\nLocal images and GPU", flush=True)
    available = set()
    for image in sorted(images):
        platform = report(f"Local image {image}", lambda: _local_image(compose, image))
        if platform is not None:
            available.add(image)
    for enabled, image, label in optional:
        if enabled or image in images:
            continue
        try:
            platform = _local_image(compose, image)
        except ValueError:
            print_result("SKIP", f"Local image {image}", f"{label} is disabled")
        else:
            print_result("OK", f"Local image {image} — optional", platform)
    if not cpu:
        rocm = compose.settings.gpu_backend == "rocm"
        for image in sorted(backend_images & available):
            if rocm:
                report(f"AMD ROCm GPU for {image} on {acceleration.platform(compose.settings)}",
                       lambda: check_rocm(compose, image))
            else:
                report(f"NVIDIA GPU access for {image}", lambda: check_gpu(compose, image))
    return backend_images, available


def _storage_report(compose: Compose, report, services: dict, backend_images: set, available: set) -> None:
    print("\nStorage and networking", flush=True)
    helper = next(iter(sorted(backend_images & available)), None)
    if helper is not None:
        for volume, role in transfer.volume_names(compose.namespace).items():
            report(f"Volume {volume}", lambda: check_volume(compose, helper, volume, models=role == "ollama"))
    else:
        print_result("SKIP", "Volume mount checks", "Requires a local Ollama serving image")
    report("WebUI host ports", lambda: check_ports(compose, services))


def check(compose: Compose, *, cpu: bool = False) -> bool:
    reporter = _Reporter()
    report = reporter.report
    docker_major = _docker_report(compose, report, cpu)
    services, optional = _configuration(compose, report, cpu)
    if services is None:
        return False
    images = _images_report(compose, report, cpu, services, optional)
    if images is None:
        return False
    _storage_report(compose, report, services, *images)
    testdeps.print_suites(testdeps.check(
        compose.namespace, compose.settings, images=images[1], docker=True, docker_major=docker_major,
        python=testdeps.test_python(compose.project_dir, assets.debian_package()),
    ))
    return not reporter.failed
