"""Train a LoRA adapter on a research model with `swift sft`.

usage: train.py MODEL DATASET OUTPUT [--epochs N] [--learning-rate X] [--rank N] [--max-steps N] [--seed N]

MODEL is a folder of /models, DATASET a JSONL file of /datasets with a "messages" list per line, and OUTPUT a new
folder of /runs that receives adapter/ and adapter-manifest.json.
"""

import argparse
import json
import os
from pathlib import Path

import swift_common as common


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("model")
    parser.add_argument("dataset")
    parser.add_argument("output")
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--learning-rate", type=float, default=1e-4)
    parser.add_argument("--rank", type=int, default=8)
    parser.add_argument("--max-steps", type=int, default=-1)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--template", help="MS-SWIFT chat template in place of the one its registry gives the model")
    args = parser.parse_args()
    if min(args.epochs, args.rank) < 1 or args.learning_rate <= 0 or args.max_steps == 0:
        common.fail("epochs and rank must be positive, as must the learning rate and the maximum steps")

    folder, identity = common.model_folder(args.model)
    common.verify_model(folder, identity)
    dataset = common.DATASETS / args.dataset
    if not dataset.is_file():
        common.fail(f"{dataset} does not exist")
    for number, line in enumerate(dataset.read_text(encoding="utf-8").splitlines(), 1):
        if not isinstance(json.loads(line).get("messages"), list):
            common.fail(f"{dataset} line {number} has no messages list")
    output = common.output_folder(args.output)

    # The fixed argument vector: only the numbers above vary, and no network or telemetry is reachable.
    swift_args = ["swift", "sft", *common.model_arguments(folder, identity, args.template),
                  "--tuner_type", "lora", "--dataset", dataset, "--output_dir", output / "swift",
                  "--num_train_epochs", args.epochs, "--learning_rate", args.learning_rate,
                  "--lora_rank", args.rank, "--lora_alpha", args.rank * 2, "--max_steps", args.max_steps,
                  "--seed", args.seed, "--data_seed", args.seed, "--save_steps", 1000000,
                  "--save_only_model", "true", "--per_device_train_batch_size", 1,
                  "--gradient_accumulation_steps", 1, "--logging_steps", 1, "--max_length", 512,
                  "--torch_dtype", "bfloat16" if common.has_gpu() else "float32",
                  "--split_dataset_ratio", 0, "--report_to", "none", "--use_hf", "true"]
    common.run(swift_args, cwd=output)

    # swift writes <output>/swift/vN-DATE/checkpoint-N; the last checkpoint holds the adapter.
    checkpoints = sorted((output / "swift").glob("*/checkpoint-*"), key=lambda path: int(path.name.split("-")[1]))
    if not checkpoints:
        common.fail("swift sft wrote no checkpoint")
    adapter = output / "adapter"
    checkpoints[-1].rename(adapter)
    files = {path.name: {"size": path.stat().st_size, "sha256": common.sha256(path)}
             for path in sorted(adapter.iterdir()) if path.is_file()
             and path.suffix in (".safetensors", ".json")}
    if "adapter_model.safetensors" not in files:
        common.fail("the checkpoint holds no adapter_model.safetensors")
    common.write_json(output / "adapter-manifest.json", {
        "base": {"name": args.model, "source": identity.get("source"), "revision": identity.get("revision"),
                 "origin": identity.get("origin"), "files": identity["files"]},
        "dataset": {"name": args.dataset, "sha256": common.sha256(dataset)},
        "versions": common.versions(),
        "arguments": {"epochs": args.epochs, "learning_rate": args.learning_rate, "rank": args.rank,
                      "max_steps": args.max_steps, "seed": args.seed, "device": "cuda" if common.has_gpu() else "cpu"},
        "adapter_files": files})
    print(f"adapter: {adapter}")


if __name__ == "__main__":
    main()
