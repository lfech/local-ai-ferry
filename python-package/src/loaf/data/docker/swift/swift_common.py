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
# The record of a research model with the size and SHA-256 of every file: the importer's, or that of Luntu's downloader.
RECORDS = ("loaf-model.json", "loaf-download.json")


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


def model_name(path_text):
    """NAME of /models/NAME or hub/NAME of the download /models/hub/NAME; None for any other path (EXP-2)."""
    path = Path(str(path_text or ""))
    parts = path.relative_to(MODELS).parts if path.is_relative_to(MODELS) else ()
    if ".." in parts or not (len(parts) == 1 and parts != ("hub",) or len(parts) == 2 and parts[0] == "hub"):
        return None
    return "/".join(parts)


def base_name(arguments):
    """The research model that the checkpoint was trained on, from its args.json (EXP-2)."""
    name = model_name(arguments.get("model"))
    if name is None:
        fail(f"the base model {arguments.get('model')!r} of the checkpoint is not a research model of the store: "
             "choose a base model below /models in Luntu")
    return name


def model_folder(name):
    """Return the folder of a research model, its record file and its identity (source, revision, origin and files)."""
    folder = MODELS / name
    record = next((folder / file for file in RECORDS if (folder / file).is_file()), None)
    if record is None:
        fail(f"research model {name!r} has no {' or '.join(RECORDS)} in {folder}: import or download it again")
    identity = read_json(record)
    if record.name == "loaf-download.json":
        identity = {"source": f"hf.co/{identity['repository']}", "revision": identity["commit"], "origin": None,
                    "files": identity["files"]}
    return folder, record, identity


def base_record(name, record, identity):
    """The base model as an export manifest names it; loaf compares it before it resumes an export (EXP-4)."""
    return {"name": name, "source": identity.get("source"), "revision": identity.get("revision"),
            "origin": identity.get("origin"), "record": record.name, "loaf_model_json_sha256": sha256(record)}


def model_arguments(folder, model_type, template):
    """MS-SWIFT's model arguments for the base model; the model type and template come from the checkpoint's args.json
    unless --template overrides the template."""
    if not model_type or not template:
        fail("args.json of the checkpoint names no model_type or template. Pass --template and train with MS-SWIFT "
             "4.6 or later")
    return ["--model", folder, "--model_type", model_type, "--template", template]


def verify_model(folder, record, identity):
    """Check every recorded file's size and SHA-256 so a damaged or altered model never trains."""
    for name, entry in identity["files"].items():
        path = folder / name
        if not path.is_file() or path.stat().st_size != entry["size"] or sha256(path) != entry["sha256"]:
            fail(f"{path} differs from {record.name}")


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
