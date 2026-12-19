"""Merge or copy an MS-SWIFT checkpoint into a new research model folder.

usage: promote.py CHECKPOINT --name NAME

CHECKPOINT is a checkpoint folder below /ui whose args.json names a research model of /models as its base. A LoRA
checkpoint is merged into that base; a full-parameter checkpoint is copied with only its model files. /out is the
empty staging folder that the runner mounted; it receives the new safetensors model and loaf-model.json. The worker
never writes /models itself; the runner's root helper publishes the staging folder as /models/NAME after success (G4).
"""

import argparse
import fnmatch
import os
from pathlib import Path
import shutil
import sys

import swift_common as common

OUTPUT = Path("/out")
MODEL_FILES = ("*.safetensors", "*.json", "*.txt", "*.model", "*.tiktoken", "*.jinja", "LICENSE*")
SKIP_JSON = {"args.json", "trainer_state.json", "training_args.json", "adapter_config.json", "all_results.json"}
HASHED = (".safetensors", ".json", ".jinja", ".txt", ".model", ".tiktoken")
UNSUPPORTED_TUNERS = "Only LoRA and full-parameter checkpoints can become research models, not {!r}"


def model_member(name: str) -> bool:
    return (name not in SKIP_JSON and "/" not in name and not name.startswith(".")
            and any(fnmatch.fnmatchcase(name, pattern) for pattern in MODEL_FILES))


def checkpoint_folder(relative):
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        common.fail(f"the checkpoint {relative!r} must be a path below ui/ without '..'")
    folder = (common.UI / path).resolve()
    if not folder.is_relative_to(common.UI.resolve()) or not folder.is_dir():
        common.fail(f"{common.UI / path} is not a checkpoint folder below ui/")
    return folder


def checkpoint_files(folder: Path) -> dict:
    return {path.name: {"size": path.stat().st_size, "sha256": common.sha256(path)}
            for path in sorted(folder.iterdir()) if path.is_file() and not path.is_symlink()
            and path.suffix in HASHED}


def base_name(arguments):
    model = Path(str(arguments.get("model") or ""))
    if model.parent != common.MODELS or model.name in ("", ".", ".."):
        common.fail(f"the base model {arguments.get('model')!r} of the checkpoint is not a research model of the "
                    "store: choose a base model below /models in Luntu")
    return model.name


def copy_model_files(source: Path, *, weights: bool):
    """Copy model files flat into /out; base files only fill gaps and weights only come from the checkpoint/merge."""
    for path in sorted(source.iterdir()):
        if path.is_symlink() or not path.is_file() or not model_member(path.name):
            continue
        if path.name.endswith(".safetensors") and not weights:
            continue
        target = OUTPUT / path.name
        if not target.exists():
            shutil.copy2(path, target)


def finish_manifest(name: str, checkpoint: str, base: str, tuner: str):
    files = {path.name: {"size": path.stat().st_size, "sha256": common.sha256(path)}
             for path in sorted(OUTPUT.iterdir()) if path.is_file() and not path.is_symlink()
             and path.name != "loaf-model.json"}
    if "config.json" not in files or not any(entry.endswith(".safetensors") for entry in files):
        common.fail("the promoted model holds no config.json and safetensors weights")
    common.write_json(OUTPUT / "loaf-model.json", {
        "format": 1, "name": name, "source": f"checkpoint {checkpoint}", "checkpoint": checkpoint,
        "base": f"/models/{base}", "tuner": tuner, "files": files})


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("checkpoint")
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    if "/" in args.name or not args.name or args.name in (".", "..", "hub"):
        common.fail(f"invalid research model name {args.name!r}")

    checkpoint = checkpoint_folder(args.checkpoint)
    arguments = common.read_json(checkpoint / "args.json")
    if arguments.get("external_plugins"):
        common.fail("the checkpoint's args.json loads external plugins, which a promotion never runs")
    base = base_name(arguments)
    folder, identity = common.model_folder(base)
    common.verify_model(folder, identity)
    files = checkpoint_files(checkpoint)
    template = arguments.get("template")

    tuner = arguments.get("tuner_type") or arguments.get("train_type")
    if tuner == "lora" and (checkpoint / "adapter_config.json").is_file():
        if "adapter_model.safetensors" not in files:
            common.fail("the LoRA checkpoint holds no adapter_model.safetensors (pickled adapters are not read)")
    elif tuner == "full":
        if not any(name.endswith(".safetensors") for name in files) or "config.json" not in files:
            common.fail("the full-parameter checkpoint holds no safetensors weights and config.json")
    else:
        common.fail(UNSUPPORTED_TUNERS.format(tuner))

    if not OUTPUT.is_dir() or any(OUTPUT.iterdir()):
        common.fail(f"{OUTPUT} is not an empty folder")
    # A failed promotion leaves nothing half-written behind; the runner's discard helper removes the staging folder.
    try:
        if tuner == "lora":
            merged = OUTPUT / "merged"
            common.run(["swift", "export", *common.model_arguments(folder, arguments.get("model_type"), template),
                        "--adapters", checkpoint, "--merge_lora", "true", "--load_args", "false",
                        "--output_dir", merged, "--use_hf", "true"], cwd=OUTPUT)
            if not list(merged.glob("*.safetensors")):
                common.fail("swift export wrote no merged safetensors")
            for path in sorted(merged.iterdir()):
                if path.is_file() and not path.is_symlink() and model_member(path.name):
                    shutil.move(str(path), OUTPUT / path.name)
            shutil.rmtree(merged, ignore_errors=True)
            copy_model_files(folder, weights=False)
        else:
            copy_model_files(checkpoint, weights=True)
            # The base fills in tokenizer/template files that a full checkpoint may not have saved.
            copy_model_files(folder, weights=False)
        if checkpoint_files(checkpoint) != files:
            common.fail("the checkpoint changed during the promotion; a training run may still be writing it")
        finish_manifest(args.name, args.checkpoint, base, tuner)
    except BaseException:
        common.clear_folder(OUTPUT)
        raise
    print(f"model: /models/{args.name}")


if __name__ == "__main__":
    main()
