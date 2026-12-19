"""Shared helpers of the loaf/swift export script: hashing, manifests, versions and the model identity."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version

MODELS = Path("/models")
# The MS-SWIFT web UI's folder of the training volume, read-only, and the folder that receives the exports.
UI = Path("/ui")
EXPORTS = Path(os.environ.get("LOAF_EXPORTS_DIR") or "/exports")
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


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        fail(f"cannot read {path}: {exc}")


def model_folder(name):
    """Return the research model folder and its loaf-model.json; the importer's record must exist."""
    folder = MODELS / name
    record = folder / "loaf-model.json"
    if "/" in name or name in ("", ".", "..") or not record.is_file():
        fail(f"research model {name!r} has no {record} written by the importer")
    return folder, json.loads(record.read_text(encoding="utf-8"))


def model_arguments(folder, model_type, template):
    """MS-SWIFT's model arguments for the base model; the model type and template come from the checkpoint's args.json
    unless --template overrides the template."""
    if not model_type or not template:
        fail("args.json of the checkpoint names no model_type or template. Pass --template and train with MS-SWIFT "
             "4.6 or later")
    return ["--model", folder, "--model_type", model_type, "--template", template]


def verify_model(folder, identity):
    """Check every recorded file's size and SHA-256 so a damaged or altered model never trains."""
    for name, entry in identity["files"].items():
        path = folder / name
        if not path.is_file() or path.stat().st_size != entry["size"] or sha256(path) != entry["sha256"]:
            fail(f"{path} differs from loaf-model.json")


def output_folder():
    """Return /exports, the export's own folder that loaf mounted; it must be empty so earlier results stay intact."""
    if not EXPORTS.is_dir() or any(EXPORTS.iterdir()):
        fail(f"{EXPORTS} is not an empty folder")
    return EXPORTS


def clear_folder(folder):
    """Remove the content of a folder but not the folder, which may be a mount point."""
    for path in Path(folder).iterdir():
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)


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


def run(args, **kwargs):
    """Run one fixed argument vector; there is never a shell."""
    print("+", " ".join(map(str, args)), flush=True)
    subprocess.run([str(arg) for arg in args], check=True, **kwargs)
