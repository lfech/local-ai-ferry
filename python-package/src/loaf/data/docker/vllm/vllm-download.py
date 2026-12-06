"""Stage pinned safetensors checkpoints and conventional LoRAs, or start the offline server."""

from hashlib import sha256
import json
from math import isfinite
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory

from huggingface_hub import snapshot_download

MODELS = Path("/vllm/models")
ADAPTERS = Path("/vllm/adapters")
PATTERNS = ["*.safetensors", "*.json", "*.txt", "*.model", "*.tiktoken", "LICENSE*"]
ADAPTER_FILES = ("adapter_config.json", "adapter_model.safetensors")
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
REVISION = re.compile(r"[0-9a-f]{40}")
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
FACTOR = re.compile(r"base_model\.model\.([A-Za-z0-9_.]+)\.lora_([AB])\.weight")


def pin(repository, revision):
    if not REPOSITORY.fullmatch(repository) or not REVISION.fullmatch(revision):
        raise ValueError("expected an OWNER/NAME repository and a 40-character commit")
    return repository, revision


def directory(repository: str, revision: str) -> Path:
    return MODELS / repository.replace("/", "--") / revision


def digest(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{path.name} must be a regular file")
    checksum = sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def validate_adapter(path, base, checkpoint, max_rank):
    from safetensors import safe_open
    import torch

    options = json.loads((path / ADAPTER_FILES[0]).read_text())
    if not isinstance(options, dict):
        raise ValueError("adapter_config.json must contain a JSON object")
    rank = options.get("r")
    alpha = options.get("lora_alpha")
    targets = options.get("target_modules")
    declared_base = options.get("base_model_name_or_path")
    if (options.get("peft_type") != "LORA" or options.get("task_type") not in (None, "CAUSAL_LM")
            or not isinstance(declared_base, str) or declared_base.lower() != base[0].lower()
            or options.get("revision") not in (None, base[1])):
        raise ValueError("adapter must be a PEFT LoRA for the configured base repository and revision")
    if (options.get("bias", "none") != "none" or any(options.get(key) for key in
            ("modules_to_save", "use_dora", "use_rslora", "lora_bias", "rank_pattern", "alpha_pattern",
             "target_parameters", "layer_replication", "fan_in_fan_out", "use_qalora", "trainable_token_indices"))):
        raise ValueError("adapter uses an unsupported LoRA variant or extra trainable weights")
    if type(rank) is not int or not 1 <= rank <= max_rank or type(alpha) not in (int, float) \
            or not isfinite(alpha) or alpha <= 0:
        raise ValueError(f"adapter needs a positive scale and a rank between 1 and {max_rank}")
    if targets != "all-linear" and (not isinstance(targets, list) or not targets
                                    or not all(isinstance(item, str) and item for item in targets)):
        raise ValueError("target_modules must be all-linear or a list of module suffixes")

    weights = path / ADAPTER_FILES[1]
    if weights.stat().st_size > 1024 ** 3:
        raise ValueError("adapter exceeds the 1 GiB limit")
    pairs = {}
    with safe_open(weights, framework="pt", device="cpu") as adapter:
        for key in adapter.keys():
            match = FACTOR.fullmatch(key)
            if not match:
                raise ValueError(f"unexpected adapter tensor {key}")
            module, factor = match.groups()
            if targets != "all-linear" and not any(module == item or module.endswith("." + item) for item in targets):
                raise ValueError(f"adapter tensor is outside target_modules: {key}")
            shape = tuple(adapter.get_slice(key).get_shape())
            if len(shape) != 2 or shape[0 if factor == "A" else 1] != rank:
                raise ValueError(f"adapter tensor has an incompatible shape: {key}")
            pairs.setdefault(module + ".weight", {})[factor] = shape

        if not pairs or any(set(pair) != {"A", "B"} for pair in pairs.values()):
            raise ValueError("every adapter target must have both LoRA factors")
        remaining = set(pairs)
        for shard in sorted(checkpoint.glob("*.safetensors")):
            with safe_open(shard, framework="pt", device="cpu") as weights_file:
                for key in remaining.intersection(weights_file.keys()):
                    shape = tuple(weights_file.get_slice(key).get_shape())
                    if shape != (pairs[key]["B"][0], pairs[key]["A"][1]):
                        raise ValueError(f"adapter factors do not match base tensor {key}")
                    remaining.remove(key)
        if remaining:
            raise ValueError(f"adapter target is absent from the base checkpoint: {min(remaining)}")
        for key in adapter.keys():
            tensor = adapter.get_tensor(key)
            if tensor.dtype not in (torch.float16, torch.bfloat16, torch.float32) or not torch.isfinite(tensor).all():
                raise ValueError(f"adapter tensor must contain finite floating-point values: {key}")
    return rank


def fetch(target, source, patterns, finalize):
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".download-", dir=target.parent) as scratch:
        partial = Path(scratch) / "snapshot"
        snapshot_download(source[0], revision=source[1], local_dir=partial, allow_patterns=patterns)
        shutil.rmtree(partial / ".cache", ignore_errors=True)
        if any(path.is_symlink() for path in partial.rglob("*")):
            raise ValueError("download contains a symbolic link")
        finalize(partial)
        for path in (partial, *partial.rglob("*")):
            path.chmod(0o755 if path.is_dir() else 0o644)
        partial.rename(target)
    print(f"Downloaded {source[0]} at {source[1]}.")


def check_checkpoint(path):
    if path.resolve() != path or (path / "config.json").is_symlink() or not (path / "config.json").is_file() \
            or not any(checkpoint.is_file() and not checkpoint.is_symlink() for checkpoint in path.glob("*.safetensors")):
        raise ValueError("configured base model has no safetensors checkpoint; run loaf download vllm")


def adapter_entries(base):
    aliases = {os.environ.get("LOAF_VLLM_NAME", "vllm")}
    for alias, repository, revision in json.loads(os.environ.get("LOAF_VLLM_ADAPTERS", "[]")):
        source = pin(repository, revision)
        if not NAME.fullmatch(alias) or alias in aliases:
            raise ValueError(f"invalid or duplicate vLLM adapter name {alias!r}")
        aliases.add(alias)
        yield alias, source, ADAPTERS.joinpath(*base, *source)


def adapter_manifest(path, source, base, rank):
    return {"base": list(base), "source": list(source), "rank": rank,
            "sha256": {name: digest(path / name) for name in ADAPTER_FILES}}


def check_adapter(path, source, base, max_rank):
    stamp = path / "loaf-adapter.json"
    if path.resolve() != path or stamp.is_symlink() or not stamp.is_file():
        raise ValueError(f"adapter {source[0]} is not staged; run loaf download vllm")
    manifest = json.loads(stamp.read_text())
    if not isinstance(manifest, dict):
        raise ValueError(f"adapter {source[0]} has an invalid staged manifest")
    rank = manifest.get("rank")
    if type(rank) is not int or not 1 <= rank <= max_rank or manifest != adapter_manifest(path, source, base, rank):
        raise ValueError(f"adapter {source[0]} failed its staged identity or rank check")


def main() -> int:
    try:
        base = pin(os.environ["LOAF_VLLM_MODEL"], os.environ["LOAF_VLLM_REVISION"])
        checkpoint = directory(*base)
        adapters = tuple(adapter_entries(base))
        max_rank = int(os.environ.get("LOAF_VLLM_MAX_LORA_RANK", "16"))
        if sys.argv[1:2] == ["serve"]:
            check_checkpoint(checkpoint)
            command = ["vllm", "serve", str(checkpoint), *sys.argv[2:]]
            if adapters:
                for _, source, path in adapters:
                    check_adapter(path, source, base, max_rank)
                command += ["--enable-lora", "--max-loras", os.environ["LOAF_VLLM_MAX_LORAS"],
                            "--max-lora-rank", str(max_rank), "--max-cpu-loras", os.environ["LOAF_VLLM_MAX_CPU_LORAS"],
                            "--lora-modules", *(f"{alias}={path}" for alias, _, path in adapters)]
            os.execvp(command[0], command)
            return 0
        if checkpoint.exists():
            check_checkpoint(checkpoint)
        else:
            fetch(checkpoint, base, PATTERNS, check_checkpoint)
        for _, source, path in adapters:
            if path.exists():
                check_adapter(path, source, base, max_rank)
                continue

            def finalize(partial):
                rank = validate_adapter(partial, base, checkpoint, max_rank)
                (partial / "loaf-adapter.json").write_text(json.dumps(adapter_manifest(partial, source, base, rank)))

            fetch(path, source, [*ADAPTER_FILES, "LICENSE*"], finalize)
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"vLLM setup: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
