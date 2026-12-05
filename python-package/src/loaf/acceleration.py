"""Select the GPU runtime of the Ollama serving services: NVIDIA CUDA, or AMD ROCm on native Debian or in WSL2.

The backend and its image recipe come from the settings, the platform from the host that serves. A ROCm
deployment adds one Compose overlay with the platform's device nodes. Device nodes prove neither the vendor nor
a working runtime, so serving checks Ollama's own GPU discovery and never falls back to the CPU silently.
"""

from pathlib import Path
import re

from . import assets


BACKENDS = ("cuda", "rocm")
PLATFORMS = ("auto", "native", "wsl2")
CPU_RECIPE = "loaf-ollama-cpu"
CUDA_RECIPES = ("loaf-ollama-cuda12", "loaf-ollama-cuda13")
ROCM_RECIPE = "loaf-ollama-rocm"
# One overlay per platform. Each resets the NVIDIA device request of the base Compose file.
OVERLAYS = {"native": "compose.rocm.yml", "wsl2": "compose.rocm-wsl.yml"}
OSRELEASE = Path("/proc/sys/kernel/osrelease")
# WSL2 supplies DXCore; the ROCDXG library and its device list come with AMD's ROCm installation for WSL.
WSL_DXCORE = Path("/usr/lib/wsl/lib/libdxcore.so")
ROCDXG_FILES = (Path("lib/librocdxg.so"), Path("share/rocdxg/dids.conf"))
DEVICES = {"native": (Path("/dev/kfd"), Path("/dev/dri")), "wsl2": (Path("/dev/dxg"),)}
# Ollama logs each GPU it will use as "inference compute" with its library; CPU-only serving names cpu.
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
DIAGNOSTIC = re.compile(r"discover|inference compute|rocm|hip|hsa|gpu|^Error", re.IGNORECASE)
INFERENCE_COMPUTE = re.compile(r'msg="inference compute".*?\blibrary=(?P<library>\S+)', re.IGNORECASE)


class AccelerationError(ValueError):
    """The GPU runtime settings conflict, or the host lacks what the selected runtime needs."""


# Read the kernel release; a WSL kernel carries "microsoft", and unreadable means native.
def host_platform(osrelease: Path = OSRELEASE) -> str:
    try:
        release = osrelease.read_text(encoding="utf-8", errors="replace").lower()
    except OSError:
        return "native"

    return "wsl2" if "microsoft" in release else "native"


# Resolve "auto" to the detected platform; an explicit setting wins.
def platform(settings) -> str:
    return host_platform() if settings.gpu_platform == "auto" else settings.gpu_platform


def check_image(backend: str, image: str) -> None:
    """Refuse a bundled recipe whose runtime differs from the backend. External images are the user's choice."""
    if backend == "rocm" and image in (CPU_RECIPE, *CUDA_RECIPES):
        raise AccelerationError(f"[ollama] gpu_backend = rocm needs [images] ollama_image = {ROCM_RECIPE}, "
                                f"not {image}.")

    if backend == "cuda" and image == ROCM_RECIPE:
        raise AccelerationError(f"[images] ollama_image = {ROCM_RECIPE} needs [ollama] gpu_backend = rocm.")


def overlay(settings, *, cpu: bool) -> Path | None:
    """The Compose overlay of the GPU runtime, or None for CUDA, which the base file requests, and for CPU."""
    if cpu or settings.gpu_backend != "rocm":
        return None

    return assets.DATA_DIR / OVERLAYS[platform(settings)]


def host_files(settings) -> list[Path]:
    """The device nodes and WSL libraries that ROCm serving maps into Ollama."""
    selected = platform(settings)
    required = list(DEVICES[selected])
    if selected == "wsl2":
        required += [WSL_DXCORE, *(settings.rocdxg_dir / path for path in ROCDXG_FILES)]

    return required


# The ROCm device nodes and WSL libraries that must exist before serving.
def missing_host_files(settings) -> list[Path]:
    return [path for path in host_files(settings) if not path.exists()]


# Name the image's ROCm runtime, start Ollama until it reports its compute devices, then show its log.
# Ollama prints one line per device right after discovery, so a short grace period collects them all.
RUNTIME_PREFIX = "loaf-rocm-runtime:"
DISCOVERY_SCRIPT = f"""\
echo {RUNTIME_PREFIX} $(cd /usr/lib/ollama 2>/dev/null && ls -d rocm* 2>/dev/null)
ollama serve >/tmp/ollama.log 2>&1 &
for attempt in $(seq 300); do
    grep -q 'msg="inference compute"' /tmp/ollama.log && break
    sleep 0.1
done
sleep 0.3
cat /tmp/ollama.log
"""


def probe_options(settings) -> list[str]:
    """Docker run options with the devices, libraries and environment of the platform's Compose overlay."""
    selected = platform(settings)
    options = [option for device in DEVICES[selected] for option in ("--device", str(device))]
    options += ["--env", "OLLAMA_VULKAN=0"]
    if settings.rocr_visible_devices:
        options += ["--env", f"ROCR_VISIBLE_DEVICES={settings.rocr_visible_devices}"]
    if selected == "wsl2":
        mounts = {WSL_DXCORE: "/usr/lib/libdxcore.so",
                  settings.rocdxg_dir / ROCDXG_FILES[0]: "/usr/lib/librocdxg.so",
                  settings.rocdxg_dir / ROCDXG_FILES[1]: "/usr/share/rocdxg/dids.conf"}
        for source, target in mounts.items():
            options += ["--mount", f"type=bind,source={source},target={target},readonly"]
        options += ["--env", "HSA_ENABLE_DXG_DETECTION=1"]

    return options


def discovered_libraries(log: str) -> list[str]:
    """The compute libraries that Ollama reported in its log, for example ROCm, CUDA or cpu."""
    return [match["library"].strip('"') for match in INFERENCE_COMPUTE.finditer(log)]


def rocm_devices(log: str) -> list[str]:
    """Describe each ROCm device in Ollama's log by its name and total memory."""
    devices = []
    for line in log.splitlines():
        if INFERENCE_COMPUTE.search(line) and re.search(r"\blibrary=\"?rocm\b", line, re.IGNORECASE):
            # Ollama logs key=value pairs; keep only the describing fields.
            fields = dict(re.findall(r'(\w+)=("[^"]*"|\S+)', line))
            devices.append(" ".join(fields.get(key, "").strip('"') for key in ("description", "compute", "total"))
                           .strip() or "ROCm device")

    return devices


# Return the ROCm runtime directory the image reported, if any.
def rocm_runtime(log: str) -> str:
    """The ROCm runtime directories that the probe found in the image, or an empty string."""
    for line in log.splitlines():
        if line.startswith(RUNTIME_PREFIX):
            return line.removeprefix(RUNTIME_PREFIX).strip()

    return ""


# Keep only the discovery and error lines; request logs would bury them.
def discovery_log(log: str) -> list[str]:
    """Ollama's discovery lines and errors, which explain the result; request logs would hide them."""
    return [line for line in ANSI_ESCAPE.sub("", log).splitlines()
            if DIAGNOSTIC.search(line) and 'msg="server config"' not in line
            and not line.startswith(RUNTIME_PREFIX)][-8:]


# Return an explanation when Ollama found no ROCm GPU, else an empty string.
def no_rocm_gpu(log: str) -> str:
    """Describe what Ollama found instead of a ROCm GPU, or return an empty string when it found one."""
    libraries = discovered_libraries(ANSI_ESCAPE.sub("", log))
    if any(library.lower() == "rocm" for library in libraries):
        return ""

    return f"Ollama discovered no ROCm GPU (found {', '.join(dict.fromkeys(libraries)) or 'nothing'})."


# Raise on missing ROCm support so a GPU request never silently falls back to CPU.
def require_rocm(log: str) -> None:
    """Fail unless Ollama discovered a ROCm GPU, so that a GPU request never ends up on the CPU unnoticed."""
    if problem := no_rocm_gpu(log):
        tail = "\n".join(discovery_log(log))

        raise AccelerationError(
            f"{problem} The GPU, its driver or the ROCm runtime does not work in the container. Check "
            "docs/launcher.md#serve-on-amd-gpus, or serve on CPU with --cpu."
            + (f"\nOllama's GPU discovery log:\n{tail}" if tail else ""))
