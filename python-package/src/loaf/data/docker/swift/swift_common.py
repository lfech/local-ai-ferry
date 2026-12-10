"""Shared helpers of the loaf/swift worker scripts: hashing, manifests, versions and the model identity."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version

MODELS = Path("/models")
RUNS = Path("/runs")
DATASETS = Path("/datasets")
# The llama.cpp commit of the converter in the image; the Dockerfile writes it next to the converter.
LLAMA_CPP = Path("/opt/llama.cpp")


def fail(message):
    sys.exit(f"error: {message}")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def model_folder(name):
    """Return the research model folder and its loaf-model.json; the importer's record must exist."""
    folder = MODELS / name
    record = folder / "loaf-model.json"
    if "/" in name or name in ("", ".", "..") or not record.is_file():
        fail(f"research model {name!r} has no {record} written by the importer")
    return folder, json.loads(record.read_text(encoding="utf-8"))


def model_arguments(folder, identity, template=None):
    """MS-SWIFT's model arguments. Its registry chooses the model type and chat template from the pinned Hugging Face
    repository that loaf-model.json records, or else from the folder name; --template overrides the template."""
    from swift.model.model_meta import get_matched_model_meta

    source = (identity.get("source") or "").removeprefix("hf.co/")
    meta = (source and get_matched_model_meta(source)) or get_matched_model_meta(str(folder))
    template = template or (meta and meta.template)
    if not template:
        fail(f"MS-SWIFT does not know the model {source or folder.name!r}. Pass --template and check that MS-SWIFT "
             "supports its architecture")
    # An unregistered model keeps the architecture type of its config.json.
    kind = meta.model_type if meta else json.loads((folder / "config.json").read_text(encoding="utf-8"))["model_type"]
    return ["--model", folder, "--model_type", kind, "--template", template]


def verify_model(folder, identity):
    """Check every recorded file's size and SHA-256 so a damaged or altered model never trains."""
    for name, entry in identity["files"].items():
        path = folder / name
        if not path.is_file() or path.stat().st_size != entry["size"] or sha256(path) != entry["sha256"]:
            fail(f"{path} differs from loaf-model.json")


def prompt_of(messages):
    """The prompt of a result record: every turn but a final assistant turn, so earlier assistant turns of a
    multi-turn prompt stay."""
    return messages[:-1] if messages and messages[-1]["role"] == "assistant" else list(messages)


def output_folder(name):
    """Return a new empty folder below /runs; an existing one is refused so earlier results stay intact."""
    if "/" in name or name in ("", ".", ".."):
        fail(f"invalid output name {name!r}")
    folder = RUNS / name
    if folder.exists():
        fail(f"{folder} already exists")
    folder.mkdir(parents=True)
    return folder


def vllm_version():
    """vLLM's version, or None in the CPU variant, which does not contain it."""
    try:
        return version("vllm")
    except PackageNotFoundError:
        return None


def versions():
    return {"ms-swift": version("ms-swift"), "vllm": vllm_version() or "absent", "torch": version("torch"),
            "transformers": version("transformers"), "peft": version("peft"),
            "llama.cpp": (LLAMA_CPP / "COMMIT").read_text().strip()}


def has_gpu():
    import torch
    return torch.cuda.is_available()


def run(args, **kwargs):
    """Run one fixed argument vector; there is never a shell."""
    print("+", " ".join(map(str, args)), flush=True)
    subprocess.run([str(arg) for arg in args], check=True, **kwargs)


def verified_adapter(run, model):
    """Return the adapter folder of a train.py run after checking its files against the manifest and the model."""
    if "/" in run or run in ("", ".", ".."):
        fail(f"invalid run name {run!r}")
    manifest = json.loads((RUNS / run / "adapter-manifest.json").read_text(encoding="utf-8"))
    if manifest["base"]["name"] != model:
        fail(f"run {run} was trained on {manifest['base']['name']!r}, not {model!r}")
    adapter = RUNS / run / "adapter"
    for name, entry in manifest["adapter_files"].items():
        if sha256(adapter / name) != entry["sha256"]:
            fail(f"{adapter / name} differs from the adapter manifest")
    return adapter
