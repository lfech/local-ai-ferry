"""Report which verification suites have every dependency they need."""

from dataclasses import dataclass
from functools import lru_cache
import importlib.util
import shutil
import socket
import subprocess
import sys
from pathlib import Path

from . import acceleration, mcpo, setup, statusline, transfer


# Describe the requirements of one verification suite.
@dataclass(frozen=True)
class Suite:
    key: str
    label: str
    flag: str | None = None
    tools: tuple[str, ...] = ()
    modules: tuple[str, ...] = ()
    docker: bool = False
    gpu: bool = False
    network: tuple[tuple[str, int], ...] = ()
    images: tuple[str, ...] = ()
    min_python: tuple[int, int] = (3, 10)
    min_docker: int = 0


# Pair a suite with its missing dependencies and whether the environment enables it.
@dataclass(frozen=True)
class SuiteStatus:
    suite: Suite
    missing: tuple[str, ...]
    enabled: bool
    label: str = ""

    # A suite is runnable only when nothing is missing.
    @property
    def ok(self) -> bool:
        return not self.missing


# Conservative: a suite counts as runnable only when every skipped test could run too.
SUITES = (
    Suite("cli", "CLI baseline", tools=("git", "rsync", "sh", "tar", "bash", "gpg", "gpgconf"),
          min_python=(3, 11)),
    Suite("research", "Research and training", "run_research_tests", modules=("aiohttp",)),
    Suite("docker", "Docker and Compose", "run_docker_tests", tools=("bash", "openssl", "dpkg-deb"), docker=True),
    Suite("cpu", "CPU model workflow", "run_cpu_tests", docker=True, images=("ollama-offline", "open-webui")),
    # The GPU model workflow follows [images] ollama_mode: NVIDIA CUDA or AMD ROCm.
    Suite("gpu", "GPU inference", "run_gpu_tests", docker=True, gpu=True, images=("ollama-offline", "open-webui")),
    Suite("open-terminal", "Open Terminal", "run_terminal_server_tests", tools=("dpkg-deb", "ip"),
          modules=("aiohttp", "httpx", "open_terminal", "yarl"), docker=True, min_docker=26,
          images=("open-terminal", "open-webui")),
    Suite("catalog", "Model catalog", "run_catalog_tests", network=(("huggingface.co", 443),)),
    Suite("mcpo", "MCPO tools", "run_mcpo_tests", docker=True,
          network=(("registry.npmjs.org", 443), ("pypi.org", 443)), images=("mcpo", "open-webui")),
    # Training in the browser workflow needs an NVIDIA GPU, whatever GPU the deployment serves on.
    Suite("browser", "Browser workflow", "run_browser_tests", tools=("nvidia-smi",), docker=True,
          network=(("mcr.microsoft.com", 443), ("pypi.org", 443), ("huggingface.co", 443)), images=("ollama-offline",)),
)
IMAGE_ROLES = {
    "ollama-offline": lambda namespace: transfer.image_names(namespace)[1],
    "open-webui": lambda namespace: transfer.image_names(namespace)[2],
    "open-terminal": lambda namespace: transfer.image_names(namespace, include_terminal=True)[-1],
    "mcpo": mcpo.image_name,
}


# Prefer a system deployment's test environment when it exists and is safe to use.
@lru_cache(maxsize=None)
def test_python(project: Path, system: bool = False) -> Path:
    """Use the test environment when a system deployment has one, otherwise the launcher's Python."""
    if system:
        try:
            environment = setup.system_test_environment(project)
            if environment.exists():
                python = setup.venv_python(setup.trusted_system_test_environment(project))
                if python.is_file():
                    return python
        except (OSError, setup.SetupError):
            pass

    return Path(sys.executable)


# Check modules in the current interpreter or, when different, in a subprocess for that Python.
def missing_modules(modules: tuple[str, ...], python: Path | None) -> list[str]:
    if not modules:
        return []

    if python is None or Path(python) == Path(sys.executable):
        return [module for module in modules if importlib.util.find_spec(module) is None]

    code = ("import importlib.util, sys\n"
            "print('\\n'.join(name for name in sys.argv[1:] if importlib.util.find_spec(name) is None))")
    try:
        result = subprocess.run([str(python), "-I", "-c", code, *modules],
                                capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return list(modules)

    return result.stdout.split() if result.returncode == 0 else list(modules)


# Probe Docker and Compose once and return availability with the Engine major version.
@lru_cache(maxsize=None)
def docker_release() -> tuple[bool, int]:
    """Return whether Docker and Compose work, and the Docker Engine major version."""
    try:
        engine = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"],
                                capture_output=True, text=True, timeout=10, check=True).stdout.strip()
        subprocess.run(["docker", "compose", "version", "--short"],
                       capture_output=True, text=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        return False, 0

    try:
        return True, int(engine.split(".", 1)[0])
    except ValueError:
        return False, 0


# Explain what the GPU workflow lacks, using a prior probe when one exists.
def gpu_missing(settings, gpu: bool | None) -> list[str]:
    """What the GPU model workflow lacks for the configured backend. gpu is a probe result when one ran."""
    if settings is not None and settings.gpu_backend == "rocm":
        if gpu is not None:
            return [] if gpu else ["a ROCm GPU that Ollama discovers in Docker"]

        return [str(path) for path in acceleration.missing_host_files(settings)]

    missing = [] if shutil.which("nvidia-smi") else ["nvidia-smi"]
    if not (gpu if gpu is not None else gpu_available()):
        missing.append("NVIDIA GPU access")

    return missing


# Add the configured GPU backend to the GPU suite's display label.
def suite_label(suite: "Suite", settings) -> str:
    if suite.gpu:
        backend = "AMD ROCm" if settings is not None and settings.gpu_backend == "rocm" else "NVIDIA CUDA"
        return f"{suite.label} ({backend})"

    return suite.label


# Probe NVIDIA visibility once; the result is cached for the process.
@lru_cache(maxsize=None)
def gpu_available() -> bool:
    if not shutil.which("nvidia-smi"):
        return False

    try:
        return subprocess.run(["nvidia-smi", "-L"], capture_output=True, timeout=10, check=True).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# Cache a short connection test per host and port.
@lru_cache(maxsize=None)
def network_available(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1.5):
            return True
    except OSError:
        return False


# Cache whether a local Docker image exists.
@lru_cache(maxsize=None)
def image_available(image: str) -> bool:
    try:
        return subprocess.run(["docker", "image", "inspect", image], capture_output=True,
                              timeout=10, check=True).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# Determine each suite's readiness, reusing caller-supplied Docker, image and GPU results.
def check(namespace: str, settings=None, *, images: set[str] | None = None, docker: bool | None = None,
          docker_major: int | None = None, gpu: bool | None = None,
          python: Path | None = None) -> list[SuiteStatus]:
    if docker is None:
        docker, major = docker_release()
        docker_major = major
    if docker_major is None:
        docker_major = 0

    statuses = []
    # Collect every missing prerequisite independently; one missing item does not stop the others.
    for suite in SUITES:
        missing = []

        if sys.version_info[:2] < suite.min_python:
            missing.append(f"Python {suite.min_python[0]}.{suite.min_python[1]}+")
        missing += [tool for tool in suite.tools if not shutil.which(tool)]
        missing += missing_modules(suite.modules, python)

        if suite.docker:
            if not docker:
                missing.append("Docker Engine and Compose")
            elif docker_major < suite.min_docker:
                missing.append(f"Docker Engine {suite.min_docker}+")
        if suite.gpu:
            missing += gpu_missing(settings, gpu)

        for host, port in suite.network:
            if not network_available(host, port):
                missing.append(f"network {host}:{port}")
        for role in suite.images:
            image = IMAGE_ROLES[role](namespace)
            if not (image in images if images is not None else image_available(image)):
                missing.append(f"image {image}")

        enabled = bool(settings is not None and suite.flag and getattr(settings, suite.flag, False))
        statuses.append(SuiteStatus(suite, tuple(missing), enabled, suite_label(suite, settings)))

    return statuses


# Print suite readiness and report whether the CLI baseline has everything it needs.
def print_suites(statuses: list[SuiteStatus], *, verbose: bool = False) -> bool:
    """Print the suite list and return whether the default CLI baseline is complete.

    The details follow a suite's state with verbose, and always for a missing CLI baseline.
    """
    print("\nTest suites", flush=True)
    baseline = True
    for status in statuses:
        if status.ok:
            detail = "ready"
            if status.suite.flag and not status.enabled:
                detail += f"; enable with {status.suite.flag.upper()}=1"
            state = "ok"
        else:
            detail = "missing: " + ", ".join(status.missing)
            state = "warn" if status.suite.key == "cli" else "skip"

        shown = verbose or state == "warn"
        print("  " + statusline.line(status.label or status.suite.label, state, detail if shown else ""))
        if status.suite.key == "cli":
            baseline = status.ok

    return baseline
