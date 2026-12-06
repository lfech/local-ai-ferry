"""The optional vLLM backend: one pinned Hugging Face checkpoint served beside Ollama on the NVIDIA GPU."""

from . import config

# The local image, built from [images] vllm_image, and its Compose services and profiles.
IMAGE = "loaf/vllm"
SERVICE = "vllm"
PROFILE = "vllm"
# With [login], Open WebUI reaches vLLM only through this router, which checks each request's signed account.
ROUTER = "inference-vllm"
# The one vLLM container with an outbound network; loaf download vllm runs it once and removes it.
DOWNLOAD_SERVICE = "vllm-download"
DOWNLOAD_PROFILE = "vllm-download"


# Namespace the shared image by deployment, defaulting to "latest".
def image_name(namespace: str) -> str:
    return f"{IMAGE}:{config.namespace_name(namespace) or 'latest'}"


# The services that serve vLLM: the router joins them with the login service.
def services(settings: config.Settings) -> tuple[str, ...]:
    return (SERVICE, *((ROUTER,) if settings.login_enabled else ()))


# vLLM's image runs on NVIDIA's CUDA runtime only, so CPU and ROCm serving cannot start it.
def serving_problem(settings: config.Settings, *, cpu: bool) -> str | None:
    if not settings.vllm_enabled:
        return None
    if cpu:
        return "[vllm] enabled = true needs an NVIDIA GPU; serve without --cpu or set [vllm] enabled = false."
    if settings.gpu_backend != "cuda":
        return "[vllm] enabled = true needs [ollama] gpu_backend = cuda; vLLM's image supports NVIDIA GPUs only."
    return None
