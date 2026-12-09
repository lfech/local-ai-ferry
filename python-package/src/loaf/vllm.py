"""The optional vLLM backend serving one pinned model on one NVIDIA GPU."""

from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
import dataclasses
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from . import assets, config

# The local image, built from [images] vllm_image, and its Compose services and profiles.
IMAGE = "loaf/vllm"
SERVICE = "vllm"
PROFILE = "vllm"
# With [login], Open WebUI reaches vLLM only through this router, which checks each request's signed account.
ROUTER = "inference-vllm"
# The one vLLM container with an outbound network; loaf download vllm runs it once and removes it.
DOWNLOAD_SERVICE = "vllm-download"
DOWNLOAD_PROFILE = "vllm-download"
# Trained adapters in a settings layer, one folder each, and where the download container reads them.
ADAPTERS_DIR = Path("vllm/adapters")
ADAPTERS_MOUNT = "/adapters"
ADAPTER_FILES = ("adapter_config.json", "adapter_model.safetensors")


# Namespace the shared image by deployment, defaulting to "latest".
def image_name(namespace: str) -> str:
    return f"{IMAGE}:{config.namespace_name(namespace) or 'latest'}"


# The services that serve vLLM: the router joins them with the login service.
def services(settings: config.Settings) -> tuple[str, ...]:
    return (SERVICE, *((ROUTER,) if settings.login_enabled else ()))


def with_model(settings: config.Settings, models: Iterable[config.VllmModel], path: object) -> config.Settings:
    """Select the one model that the model INI at path gives to vLLM."""
    selected = list(models)
    if len(selected) != 1:
        found = "no entry" if not selected else f"{len(selected)} entries"
        raise config.ConfigError(f"[vllm] enabled = true needs one model with backend = vllm; {path} has {found}.")
    if any(name == selected[0].name for name, _, _ in settings.vllm_adapters):
        raise config.ConfigError("[vllm] adapter names must differ from the name of vLLM's model.")
    return dataclasses.replace(settings, vllm_model=selected[0])


@contextmanager
def local_adapters(settings: config.Settings, layer_dirs: Sequence[Path]) -> Iterator[Path | None]:
    """Copy the configured adapters of the settings layers for the download container, which may lack the rights to
    read the originals. Adapters that no layer has must already be in the vllm volume."""
    folders = {source: config.select_file(layer_dirs, ADAPTERS_DIR / source)
               for _, source, revision in settings.vllm_adapters if not revision}
    folders = {name: path for name, path in folders.items() if path.is_dir()}
    if not folders:
        yield None
        return
    with TemporaryDirectory(prefix="loaf-vllm-", dir=assets.disk_temp_dir()) as scratch:
        for name, path in folders.items():
            target = Path(scratch) / name
            target.mkdir()
            for file in ADAPTER_FILES:
                if not (path / file).is_file():
                    raise config.ConfigError(f"The vLLM adapter {path} has no {file}.")
                shutil.copyfile(path / file, target / file)
                (target / file).chmod(0o644)
            target.chmod(0o755)
        Path(scratch).chmod(0o755)
        yield Path(scratch)


def duplicate_base(model: config.VllmModel, models: Iterable[tuple[str, str]]) -> str | None:
    """Return the Ollama source if it shares the vLLM model's repository or base model."""
    def lineage(repository: str, base: str) -> set[str]:
        repository = repository.lower()
        return {repository, repository.removesuffix("-gguf"), base.lower()} - {""}

    served = lineage(model.repository, model.base_model)
    for source, declared_base in models:
        if served & lineage(source.removeprefix("hf.co/").partition(":")[0], declared_base):
            return source
    return None


# vLLM's image runs on NVIDIA's CUDA runtime only, so CPU and ROCm serving cannot start it.
def serving_problem(settings: config.Settings, *, cpu: bool) -> str | None:
    if not settings.vllm_enabled:
        return None
    if cpu:
        return "[vllm] enabled = true needs an NVIDIA GPU; serve without --cpu or set [vllm] enabled = false."
    if settings.gpu_backend != "cuda":
        return "[vllm] enabled = true needs [ollama] gpu_backend = cuda; vLLM's image supports NVIDIA GPUs only."
    return None
