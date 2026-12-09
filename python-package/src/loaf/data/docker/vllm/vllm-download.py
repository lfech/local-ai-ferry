"""Stage a pinned GGUF or safetensors model and conventional LoRAs, or start the offline server."""

from contextlib import contextmanager
from hashlib import sha256
import json
from math import isfinite
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory

from huggingface_hub import list_repo_files, snapshot_download

MODELS = Path("/vllm/models")
ADAPTERS = Path("/vllm/adapters")
# loaf download vllm mounts the operator's own adapters here.
LOCAL_ADAPTERS = Path("/adapters")
FOLDER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
PATTERNS = ["*.safetensors", "*.json", "*.txt", "*.model", "*.tiktoken", "*.jinja", "LICENSE*"]
# A GGUF file takes its configuration and tokenizer from the base model, without that model's weights.
GGUF_BASE_IGNORED = ["*.safetensors", "*.safetensors.index.json"]
BASE_MANIFEST = "loaf-base.json"
ADAPTER_FILES = ("adapter_config.json", "adapter_model.safetensors")
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
REVISION = re.compile(r"[0-9a-f]{40}")
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
QUANTIZATION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
FACTOR = re.compile(r"base_model\.model\.([A-Za-z0-9_.]+)\.lora_([AB])\.weight")


def pin(repository, revision):
    if not REPOSITORY.fullmatch(repository) or not REVISION.fullmatch(revision):
        raise ValueError("expected an OWNER/NAME repository and a 40-character commit")
    return repository, revision


def gguf_pin():
    """The GGUF quantization and its pinned base model, or None for a safetensors model."""
    quantization = os.environ.get("LOAF_VLLM_QUANTIZATION", "")
    if not quantization:
        return None
    if not QUANTIZATION.fullmatch(quantization):
        raise ValueError("expected a GGUF quantization such as Q4_K_M")
    return quantization, pin(os.environ["LOAF_VLLM_BASE_MODEL"], os.environ["LOAF_VLLM_BASE_REVISION"])


def directory(repository: str, revision: str, gguf=None) -> Path:
    name = revision if gguf is None else f"{revision}-{gguf[0]}-{gguf[1][1]}"
    return MODELS / repository.replace("/", "--") / name


def gguf_file(files, quantization):
    """The one GGUF file of a quantization, such as qwen-q4_k_m.gguf for Q4_K_M, or with that exact name."""
    if quantization.lower().endswith(".gguf") and quantization in files:
        return quantization
    ending = re.compile(rf"(?:.*[-._/])?{re.escape(quantization)}(?:-[0-9]+-of-[0-9]+)?\.gguf", re.IGNORECASE)
    matches = sorted(name for name in files if ending.fullmatch(name))
    if len(matches) != 1:
        raise ValueError(f"expected one GGUF file of the quantization {quantization}, found "
                         f"{', '.join(matches) or 'none'}")
    return matches[0]


def digest(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{path.name} must be a regular file")
    checksum = sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def trained_on(declared, base):
    """Whether an adapter's declared base is this repository, or its staged directory, which local training names."""
    return (declared.lower() == base[0].lower()
            or declared.rstrip("/").endswith("/" + "/".join((base[0].replace("/", "--"), base[1]))))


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
            or not isinstance(declared_base, str) or not trained_on(declared_base, base)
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
        for shapes in base_shapes(checkpoint):
            for key in remaining.intersection(shapes):
                shape = shapes[key]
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


def base_shapes(checkpoint):
    """The base model's tensor shapes by name: each shard's, or for a GGUF file those of its configuration."""
    from safetensors import safe_open

    shards = sorted(checkpoint.glob("*.safetensors"))
    for shard in shards:
        with safe_open(shard, framework="pt", device="cpu") as weights:
            yield {key: tuple(weights.get_slice(key).get_shape()) for key in weights.keys()}
    if not shards:
        import torch
        from transformers import AutoConfig, AutoModelForCausalLM

        # The meta device builds the model's shape without any weights.
        options = AutoConfig.from_pretrained(checkpoint, local_files_only=True, trust_remote_code=False)
        with torch.device("meta"):
            model = AutoModelForCausalLM.from_config(options, trust_remote_code=False)
        yield {key: tuple(tensor.shape) for key, tensor in model.state_dict().items()}


@contextmanager
def local_copy(parent, source):
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".local-", dir=parent) as scratch:
        partial = Path(scratch) / "adapter"
        partial.mkdir()
        for name in ADAPTER_FILES:
            shutil.copyfile(source / name, partial / name)
        yield partial


@contextmanager
def snapshot(parent, source, patterns, gguf=None):
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".download-", dir=parent) as scratch:
        partial = Path(scratch) / "snapshot"
        if gguf is None:
            snapshot_download(source[0], revision=source[1], local_dir=partial, allow_patterns=patterns)
        else:
            quantization, base = gguf
            weights = gguf_file(list_repo_files(source[0], revision=source[1]), quantization)
            snapshot_download(base[0], revision=base[1], local_dir=partial, allow_patterns=patterns,
                              ignore_patterns=GGUF_BASE_IGNORED)
            snapshot_download(source[0], revision=source[1], local_dir=partial, allow_patterns=[weights])
        shutil.rmtree(partial / ".cache", ignore_errors=True)
        if any(path.is_symlink() for path in partial.rglob("*")):
            raise ValueError("download contains a symbolic link")
        yield partial


def publish(partial, target):
    for path in (partial, *partial.rglob("*")):
        path.chmod(0o755 if path.is_dir() else 0o644)
    partial.rename(target)


def check_checkpoint(path, gguf=None):
    if gguf is not None:
        if path.resolve() != path or (path / "config.json").is_symlink() or not (path / "config.json").is_file():
            raise ValueError("configured GGUF model is not staged; run loaf download vllm")
        return
    if path.resolve() != path or (path / "config.json").is_symlink() or not (path / "config.json").is_file() \
            or not any(checkpoint.is_file() and not checkpoint.is_symlink() for checkpoint in path.glob("*.safetensors")):
        raise ValueError("configured base model has no safetensors checkpoint; run loaf download vllm")


def canonical_json(record):
    return json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)


def read_object(path):
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} must contain a JSON object")
    return data


def base_manifest(path, base, gguf=None):
    check_checkpoint(path, gguf)
    files = {}
    for file in sorted(path.rglob("*")):
        if file.is_symlink():
            raise ValueError(f"checkpoint contains a symbolic link: {file.name}")
        if file.is_dir() or file == path / BASE_MANIFEST:
            continue
        files[file.relative_to(path).as_posix()] = {"sha256": digest(file), "bytes": file.stat().st_size}

    shards = sorted(name for name in files if name.endswith(".safetensors"))
    if gguf is not None:
        shards = [gguf_file(files, gguf[0])]
    index_name = "model.safetensors.index.json"
    if index_name in files:
        indexes = read_object(path / index_name).get("weight_map")
        if not isinstance(indexes, dict) or not indexes or any(not isinstance(name, str) or name not in shards
                                                               for name in indexes.values()):
            raise ValueError("the safetensors index references an unstaged shard")
    options = read_object(path / "config.json")
    tokenizer_config = "tokenizer_config.json"
    inline = read_object(path / tokenizer_config).get("chat_template") if tokenizer_config in files else None
    identity = {
        "schema": "loaf.base.v1",
        "source": {"repository": base[0], "revision": base[1]},
        "representation": "safetensors" if gguf is None else "gguf",
        "weights": shards,
        "config": "config.json",
        "tokenizer": sorted(name for name in files if Path(name).name.startswith(
            ("tokenizer", "special_tokens", "added_tokens", "vocab", "merges", "spiece", "sentencepiece"))),
        "chat_template": {"files": sorted(name for name in files if name.endswith(".jinja")),
                          "inline_sha256": sha256(canonical_json(inline).encode()).hexdigest() if inline is not None
                          else None},
        "quantization": {key: options[key] for key in ("quantization_config", "compression_config") if key in options},
        "files": files,
    }
    if gguf is not None:
        identity["gguf"] = {"quantization": gguf[0], "base": {"repository": gguf[1][0], "revision": gguf[1][1]}}
    return {**identity, "identity": sha256(canonical_json(identity).encode()).hexdigest()}


def verify_base(path, base, gguf=None):
    manifest = path / BASE_MANIFEST
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError("the base checkpoint manifest is missing; run loaf download vllm")
    if read_object(manifest) != base_manifest(path, base, gguf):
        raise ValueError("the base checkpoint differs from its manifest")


def stage_base(path, base, gguf=None):
    if (path / BASE_MANIFEST).is_file():
        verify_base(path, base, gguf)
        return
    with snapshot(path.parent, base, PATTERNS, gguf) as partial:
        manifest = base_manifest(partial, base, gguf)
        record = partial / BASE_MANIFEST
        record.write_text(canonical_json(manifest) + "\n")
        if path.exists():
            if base_manifest(path, base, gguf) != manifest:
                raise ValueError("the unsealed checkpoint differs from the pinned download; stage it in a fresh namespace")
            record.chmod(0o644)
            os.replace(record, path / BASE_MANIFEST)
        else:
            publish(partial, path)
    print(f"Verified the base checkpoint {base[0]} at {base[1]}.")


def adapter_entries(base):
    aliases = {os.environ.get("LOAF_VLLM_NAME", "vllm")}
    for alias, repository, revision in json.loads(os.environ.get("LOAF_VLLM_ADAPTERS", "[]")):
        if revision:
            source = pin(repository, revision)
            path = ADAPTERS.joinpath(*base, *source)
        elif FOLDER.fullmatch(repository):
            # A repository owner never starts with a dot, so downloads cannot collide with the operator's adapters.
            source = (repository, "")
            path = ADAPTERS.joinpath(*base, ".local", repository)
        else:
            raise ValueError(f"invalid adapter folder {repository!r}")
        if not NAME.fullmatch(alias) or alias in aliases:
            raise ValueError(f"invalid or duplicate vLLM adapter name {alias!r}")
        aliases.add(alias)
        yield alias, source, path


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
        gguf = gguf_pin()
        checkpoint = directory(*base, gguf)
        # Adapters name the base model that they were trained on, which a GGUF file only derives from.
        adapter_base = base if gguf is None else gguf[1]
        adapters = tuple(adapter_entries(adapter_base))
        max_rank = int(os.environ.get("LOAF_VLLM_MAX_LORA_RANK", "16"))
        if sys.argv[1:2] == ["serve"]:
            if deployment := os.environ.get("VLLM_API_KEY"):
                pins = (*base, *((gguf[0], *gguf[1]) if gguf else ("", "", "")), os.environ["LOAF_VLLM_NAME"],
                        sorted((alias, *source) for alias, source, _ in adapters))
                if deployment != sha256(json.dumps(pins).encode()).hexdigest():
                    raise ValueError("the vLLM deployment identity does not match the configured model pins")
            verify_base(checkpoint, base, gguf)
            command = ["vllm", "serve", str(checkpoint), *sys.argv[2:]]
            if gguf is not None:
                weights = read_object(checkpoint / BASE_MANIFEST)["weights"][0]
                command[2] = str(checkpoint / weights)
                command += ["--tokenizer", str(checkpoint), "--hf-config-path", str(checkpoint)]
            if quantization := os.environ.get("LOAF_VLLM_LOAD_QUANTIZATION"):
                command += ["--quantization", quantization]
            if parser := os.environ.get("LOAF_VLLM_TOOL_CALL_PARSER"):
                command += ["--enable-auto-tool-choice", "--tool-call-parser", parser]
            if adapters:
                for _, source, path in adapters:
                    check_adapter(path, source, adapter_base, max_rank)
                command += ["--enable-lora", "--max-loras", os.environ["LOAF_VLLM_MAX_LORAS"],
                            "--max-lora-rank", str(max_rank), "--max-cpu-loras", os.environ["LOAF_VLLM_MAX_CPU_LORAS"],
                            "--lora-modules", *(f"{alias}={path}" for alias, _, path in adapters)]
            os.execvp(command[0], command)
            return 0
        stage_base(checkpoint, base, gguf)
        for _, source, path in adapters:
            local = None if source[1] else LOCAL_ADAPTERS / source[0]
            if path.exists():
                check_adapter(path, source, adapter_base, max_rank)
                # A staged adapter never changes, so that its name always means the same weights.
                if local and local.is_dir() and any(digest(local / name) != digest(path / name)
                                                    for name in ADAPTER_FILES):
                    raise ValueError(f"adapter {source[0]} is already staged with other files; give the new version "
                                     "another folder name")
                continue
            if local and not local.is_dir():
                raise ValueError(f"adapter {source[0]} is neither staged nor in config/vllm/adapters/")

            with (local_copy(path.parent, local) if local
                  else snapshot(path.parent, source, [*ADAPTER_FILES, "LICENSE*"])) as partial:
                rank = validate_adapter(partial, adapter_base, checkpoint, max_rank)
                (partial / "loaf-adapter.json").write_text(json.dumps(adapter_manifest(partial, source, adapter_base, rank)))
                publish(partial, path)
            print(f"Downloaded {source[0]} at {source[1]}." if source[1] else f"Staged {source[0]}.")
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"vLLM setup: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
