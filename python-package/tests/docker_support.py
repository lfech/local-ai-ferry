"""Run Docker test commands with captured output and bounded waits."""

import json
import os
from pathlib import Path
import subprocess

from loaf import acceleration, cli, config, readiness, transfer
from loaf.testing import Precondition
from tests import DATA, ROOT


# Docker and accelerator suites stay opt-in so default discovery needs no daemon.
DOCKER_TESTS = os.environ.get("RUN_DOCKER_TESTS") == "1"
CPU_TESTS = DOCKER_TESTS and os.environ.get("RUN_CPU_TESTS") == "1"
GPU_TESTS = DOCKER_TESTS and os.environ.get("RUN_GPU_TESTS") == "1"
# The downloader, serving and WebUI images of the default deployment.
DEFAULT_IMAGES = transfer.image_names(config.DEPLOYMENT)


# Run a command and raise AssertionError with captured diagnostics on failure.
def command(args, *, input=None, timeout=180, decode_errors="strict", env=None, cwd=None):
    # Work with bytes so a host locale cannot break UTF-8 or hide Docker diagnostics.
    try:
        result = subprocess.run(
            args, input=input.encode("utf-8") if input is not None else b"",
            capture_output=True, timeout=timeout, env=env, cwd=cwd,
        )
    except subprocess.TimeoutExpired as exc:
        problem = f"Command timed out after {timeout}s"
        stdout, stderr = exc.stdout, exc.stderr
    else:
        if result.returncode == 0:
            return result.stdout.decode("utf-8", errors=decode_errors)
        problem = f"Command exited with status {result.returncode}"
        stdout, stderr = result.stdout, result.stderr

    details = [problem, repr(args)]
    for name, output in (("stdout", stdout), ("stderr", stderr)):
        if output:
            details.extend((name, output.decode("utf-8", errors="replace").rstrip()))
    raise AssertionError("\n".join(details))


# Ask the daemon for its version so an unreachable engine fails this probe.
def docker_server_version():
    return command(["docker", "version", "--format", "{{.Server.Version}}"], timeout=15).strip()


# Precondition probe: a reachable Docker Engine is required by the Docker suites.
def check_docker_engine():
    try:
        docker_server_version()
    except (AssertionError, OSError) as exc:
        raise AssertionError(f"Start a local Docker Engine and verify your user can access it.\n{exc}") from None


# Open Terminal and MCPO need a recent daemon, so reject older major versions.
def check_docker_engine_26():
    version = docker_server_version()
    if int(version.partition(".")[0]) < 26:
        raise AssertionError(f"Found Docker Engine {version}. Open Terminal and MCPO require Docker Engine 26 or newer.")


# Precondition probe: reuse the CLI's own Compose version parser so the gate matches.
def check_docker_compose():
    try:
        readiness.parse_compose_release(command(["docker", "compose", "version", "--short"], timeout=15).strip())
    except (AssertionError, OSError, ValueError) as exc:
        raise AssertionError(f"Install the Docker Compose plugin, version 2.26.1 or newer.\n{exc}") from None


# Build an image-existence precondition with a helpful build hint on failure.
def local_image_precondition(image, hint="Run `loaf build --namespace ''` to build the default test images."):
    def check():
        result = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{.Id}}", image], timeout=15,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
        )
        if result.returncode:
            raise AssertionError(f"{result.stderr.strip() or f'Could not inspect {image}.'}\n{hint}")

    return Precondition(f"Docker image {image}", check, (DOCKER_ENGINE,))


# Shared, dependency-ordered preconditions for the Docker-backed suites.
DOCKER_ENGINE = Precondition("Docker Engine access", check_docker_engine)
DOCKER_ENGINE_26 = Precondition("Docker Engine 26 or newer", check_docker_engine_26, (DOCKER_ENGINE,))
DOCKER_COMPOSE = Precondition("Docker Compose", check_docker_compose)
PROJECT_IMAGES = tuple(local_image_precondition(image) for image in DEFAULT_IMAGES)


# Invoke one Compose step from its project directory with rendered variables.
def compose_command(compose, step, *, env=None, **options):
    if env is None:
        env = dict(os.environ, **compose.prepare_step(step))
    return command(compose.command(step), env=env, cwd=compose.project_dir, **options)


# Build the GPU settings the CLI passes to the Docker workflows.
def gpu_settings():
    """The GPU runtime of the model workflow: loaf test passes the GPU vendor of [images] ollama_mode and its platform settings."""
    rocm = os.environ.get("GPU_BACKEND", "cuda") == "rocm"
    return config.Settings(ollama_mode="rocm" if rocm else "cuda13",
                           ollama_image="ollama/ollama:0.40.18-rocm" if rocm else config.OLLAMA_IMAGE,
                           gpu_platform=os.environ.get("GPU_PLATFORM", "auto"),
                           rocdxg_dir=Path(os.environ.get("ROCDXG_DIR", "/opt/rocm")),
                           rocr_visible_devices=os.environ.get("ROCR_VISIBLE_DEVICES", ""))


# Render the effective Compose model for a namespace, CPU/GPU and backend options.
def compose_config(namespace=config.DEPLOYMENT, *, profiles=cli.PROFILES, cpu=False, settings=None):
    files = (DATA / "compose.yml",)
    # The CPU overlay drops the GPU reservations of the base file.
    if cpu:
        files += (DATA / "compose.cpu.yml",)
    # A ROCm backend replaces the NVIDIA request with the AMD devices of its platform.
    if settings is not None and (overlay := acceleration.overlay(settings, cpu=cpu)):
        files += (overlay,)
    compose = cli.Compose(ROOT, files=files, namespace=namespace, settings=settings)
    step = cli.Step(profiles, ("config", "--format", "json"))
    # Render the packaged configuration without the caller's profiles or .env.
    env = dict(os.environ, **compose.variables(step))
    env.pop("COMPOSE_ENV_FILES", None)
    env.update(COMPOSE_PROFILES="", COMPOSE_DISABLE_ENV_FILE="1", OLLAMA_CONTEXT_LENGTH="", OLLAMA_STARTUP_TIMEOUT="")
    return json.loads(compose_command(compose, step, env=env))


# Speed up fixture health checks without weakening their retry/window budget.
def poll_fixture_health(services):
    """Poll real health checks sooner without shortening their failure windows."""
    for service in services.values():
        if "healthcheck" in service:
            health = service["healthcheck"]
            health.update(interval="1s", start_interval="1s", retries=health["retries"] * 5)
            if health.get("start_period") in (None, "0s", 0):
                health["start_period"] = "1s"
