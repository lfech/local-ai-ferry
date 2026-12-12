"""Convert an MS-SWIFT checkpoint of the web UI to a GGUF file.

usage: export.py CHECKPOINT EXPORT [--quantization Q8_0|Q6_K|Q5_K_M|Q4_K_M|F16] [--template T]

CHECKPOINT is a checkpoint folder below /ui, given relative to it, whose args.json names a research model of /models as
its base. A LoRA checkpoint is merged into that base; a full-parameter checkpoint is converted as it is. EXPORT is a new
folder of /exports that receives model.gguf and export-manifest.json. No pickled file of the checkpoint is ever read.
"""

import argparse
from pathlib import Path
import shutil

import swift_common as common

# The converter writes F16 and Q8_0 itself; llama-quantize derives the K-quantizations from its F16 output.
CONVERTED = {"F16": "f16", "Q8_0": "q8_0"}
QUANTIZATIONS = ("Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M", "F16")
# The checkpoint files that are hashed: weights, configuration and tokenizer. The optimizer, scheduler and random state
# are pickles, which are neither read nor hashed.
HASHED = (".safetensors", ".json", ".jinja", ".txt", ".model", ".tiktoken")
UNSUPPORTED_TUNERS = "Only LoRA and full-parameter checkpoints can be exported, not {!r}"


def checkpoint_folder(relative):
    """Return the checkpoint folder below /ui; a path that leaves /ui (also through a link) is refused."""
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        common.fail(f"the checkpoint {relative!r} must be a path below ui/ without '..'")
    folder = (common.UI / path).resolve()
    if not folder.is_relative_to(common.UI.resolve()) or not folder.is_dir():
        common.fail(f"{common.UI / path} is not a checkpoint folder below ui/")
    return folder


def checkpoint_files(folder):
    return {path.name: {"size": path.stat().st_size, "sha256": common.sha256(path)}
            for path in sorted(folder.iterdir()) if path.is_file() and path.suffix in HASHED}


def base_name(arguments):
    """The research model that the checkpoint was trained on: /models/NAME in the web UI container."""
    model = Path(str(arguments.get("model") or ""))
    if model.parent != common.MODELS or model.name in ("", ".", ".."):
        common.fail(f"the base model {arguments.get('model')!r} of the checkpoint is not a research model of the "
                    "store: select the folder /models/NAME in the web UI")
    return model.name


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("checkpoint")
    parser.add_argument("export")
    parser.add_argument("--quantization", choices=QUANTIZATIONS, default="Q8_0")
    parser.add_argument("--template", help="MS-SWIFT chat template in place of the one of the checkpoint's args.json")
    args = parser.parse_args()

    checkpoint = checkpoint_folder(args.checkpoint)
    arguments = common.read_json(checkpoint / "args.json")
    if arguments.get("external_plugins"):
        common.fail("the checkpoint's args.json loads external plugins, which an export never runs")
    name = base_name(arguments)
    folder, identity = common.model_folder(name)
    common.verify_model(folder, identity)
    files = checkpoint_files(checkpoint)

    # An adapter folder has adapter_config.json, a full-parameter checkpoint its own weights.
    tuner = arguments.get("tuner_type") or arguments.get("train_type")
    if tuner == "lora" and (checkpoint / "adapter_config.json").is_file():
        if "adapter_model.safetensors" not in files:
            common.fail("the LoRA checkpoint holds no adapter_model.safetensors (pickled adapters are not read)")
    elif tuner == "full":
        if not any(file.endswith(".safetensors") for file in files) or "config.json" not in files:
            common.fail("the full-parameter checkpoint holds no safetensors weights and config.json")
    else:
        common.fail(UNSUPPORTED_TUNERS.format(tuner))

    output = common.output_folder(args.export)
    # A failed export leaves no half-written folder behind, which would otherwise block the same name.
    try:
        if tuner == "lora":
            merged = output / "merged"
            common.run(["swift", "export", *common.model_arguments(folder, arguments.get("model_type"),
                                                                    args.template or arguments.get("template")),
                        "--adapters", checkpoint, "--merge_lora", "true", "--load_args", "false",
                        "--output_dir", merged, "--use_hf", "true"], cwd=output)
            if not list(merged.glob("*.safetensors")):
                common.fail("swift export wrote no merged safetensors")
            source = merged
        else:
            source = checkpoint

        gguf = output / "model.gguf"
        converted = gguf if args.quantization in CONVERTED else output / "model-f16.gguf"
        common.run(["python3", common.LLAMA_CPP / "convert_hf_to_gguf.py", source,
                    "--outtype", CONVERTED.get(args.quantization, "f16"), "--outfile", converted], cwd=output)
        if converted != gguf:
            common.run([common.LLAMA_CPP / "llama-quantize", converted, gguf, args.quantization], cwd=output)
            converted.unlink()
        # The merged model is as large as the base model and is not needed once the GGUF exists.
        shutil.rmtree(output / "merged", ignore_errors=True)
        if checkpoint_files(checkpoint) != files:
            common.fail("the checkpoint changed during the export; the web UI may still be writing it")
        common.write_json(output / "export-manifest.json", {
            "checkpoint": {"path": args.checkpoint, "tuner": tuner, "args": arguments, "files": files},
            "base": {"name": name, "source": identity.get("source"), "revision": identity.get("revision"),
                     "origin": identity.get("origin"),
                     "loaf_model_json_sha256": common.sha256(folder / "loaf-model.json")},
            "gguf": {"file": gguf.name, "size": gguf.stat().st_size, "sha256": common.sha256(gguf)},
            "quantization": args.quantization,
            "converter": {"llama.cpp": (common.LLAMA_CPP / "COMMIT").read_text().strip()},
            "versions": common.versions()})
    except BaseException:
        shutil.rmtree(output, ignore_errors=True)
        raise
    print(f"gguf: {gguf}")


if __name__ == "__main__":
    main()
