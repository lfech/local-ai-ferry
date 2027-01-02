"""Run Docker test commands with captured output and bounded waits."""

import dataclasses
import hashlib
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch
from uuid import uuid4

from loaf import acceleration, cli, config, readiness, transfer
from loaf.testing import Precondition
from tests import CACHE, DATA, ROOT


# The downloader, serving and WebUI images of the default deployment. LOAF_TEST_TAG selects other ones, so that new images
# are tested before they get the tag that a running deployment uses.
TEST_TAG = os.environ.get("LOAF_TEST_TAG", "latest")
DEFAULT_IMAGES = tuple(f"{image}:{TEST_TAG}" for image in transfer.IMAGES)
# The Luntu image, which also runs the Docker socket proxies; LOAF_TEST_LUNTU_IMAGE selects another one.
TEST_LUNTU_IMAGE = os.environ.get("LOAF_TEST_LUNTU_IMAGE", f"loaf/luntu:{TEST_TAG}")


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


# A rendered template already holds the insight overlays, and perhaps not every service that a plan stops.
class FixtureCompose(cli.Compose):
    """A Compose project of exactly its own file."""

    # Assemble the command line without overlays, and stop only services that the fixture has.
    def command(self, step):
        if step.arguments[0] == "stop":
            services = json.loads(self.files[0].read_text(encoding="utf-8"))["services"]
            step = dataclasses.replace(step, arguments=("stop", *(name for name in step.arguments[1:] if name in services)))
        with patch("loaf.cli.insight.compose_files", return_value=()):
            return super().command(step)


# loaf writes this secret from the settings database; a fixture without Luntu writes a random one.
def provide_terminal_key(project, namespace):
    """Create the Luntu volume of a fixture with the terminal server's key, which the services mount. Remove it with
    `down --volumes`."""
    transfer.ensure_compose_volume(project, namespace, "luntu")
    command(["docker", "run", "--rm", "--pull", "never", "--network", "none", "--user", "0:0",
             "--mount", f"type=volume,source={namespace}-luntu,target=/luntu,volume-nocopy",
             "--entrypoint", "python3", TEST_LUNTU_IMAGE, "-c",
             "from pathlib import Path; import secrets; folder = Path('/luntu/secrets/terminal'); "
             "folder.mkdir(parents=True, exist_ok=True); key = folder / 'terminal-server-key'; "
             "key.exists() or key.write_text(secrets.token_urlsafe(32)); key.chmod(0o444)"])


# Build the GPU settings the CLI passes to the Docker workflows.
def gpu_settings():
    """The GPU runtime of the model workflow: loaf test passes the GPU vendor of [images] ollama_mode and its platform settings."""
    rocm = os.environ.get("GPU_BACKEND", "cuda") == "rocm"
    return config.Settings(ollama_mode="rocm" if rocm else "cuda13",
                           ollama_image="ollama/ollama:0.40.26-rocm" if rocm else config.OLLAMA_IMAGE,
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


# --- Builders of test images (loaf.testing.TestImage), which loaf test builds before the suites ---

# Twelve hex digits of the hash of a recipe's files, for the tag of a kept image: a changed recipe gets a new image.
def recipe_digest(folder, extra=""):
    digest = hashlib.sha256(extra.encode())
    for path in sorted(path for path in Path(folder).rglob("*") if path.is_file() and "__pycache__" not in path.parts):
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


# Wrap the build of a kept image: remove the older tags of its repository, and record it in the test cache as
# RECORD.image, from which loaf clean removes it.
def kept_build(record, build):
    def run(tag):
        build(tag)
        repository = tag.rpartition(":")[0]
        older = command(["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}", repository]).split()
        for name in set(older) - {tag}:
            subprocess.run(["docker", "image", "rm", name], capture_output=True)
        CACHE.mkdir(parents=True, exist_ok=True)
        (CACHE / f"{record}.image").write_text(tag + "\n", encoding="utf-8")
    return run


# The namespace NAME of a warm-up: a build that fills Docker's build cache for a test and starts no container.
def warm_up_name():
    return f"test-images-{uuid4().hex[:8]}"


# Remove the images that loaf built for a namespace NAME: every loaf/IMAGE:NAME. The build cache keeps their layers.
def remove_namespace_images(name):
    images = command(["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}",
                      "--filter", f"reference=loaf/*:{name}"]).split()
    if images:
        subprocess.run(["docker", "image", "rm", *images], capture_output=True)
