"""Answer a JSONL list of prompts with a research model and an optional adapter.

usage: evaluate.py MODEL PROMPTS OUTPUT [--run RUN] [--template T] [--gpu-memory-share F]

MODEL is a folder of /models, PROMPTS a JSONL file of /datasets whose lines hold "messages" ending in a user turn,
RUN a train.py output of /runs whose adapter is applied, and OUTPUT a new folder of /runs with answers.jsonl.
vLLM answers on a GPU, the MS-SWIFT `pt` backend on a CPU.
"""

import argparse
import json

import swift_common as common


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("model")
    parser.add_argument("prompts")
    parser.add_argument("output")
    parser.add_argument("--run")
    parser.add_argument("--gpu-memory-share", type=float, default=0.5,
                        help="share of each GPU's memory that vLLM may take, beside other users of the GPU")
    parser.add_argument("--template", help="MS-SWIFT chat template in place of the one its registry gives the model")
    args = parser.parse_args()
    if not 0.05 <= args.gpu_memory_share <= 0.95:
        common.fail("the GPU memory share must be between 0.05 and 0.95")

    folder, identity = common.model_folder(args.model)
    common.verify_model(folder, identity)
    prompts = common.DATASETS / args.prompts
    if not prompts.is_file():
        common.fail(f"{prompts} does not exist")
    adapter = []
    if args.run:
        adapter = ["--adapters", common.verified_adapter(args.run, args.model)]
    output = common.output_folder(args.output)
    backend = "vllm" if common.has_gpu() and common.vllm_version() else "pt"
    if not common.vllm_version():
        print("vLLM is not part of this worker image (the CPU variant), so the MS-SWIFT pt backend answers.", flush=True)
    swift_args = ["swift", "infer", *common.model_arguments(folder, identity, args.template), *adapter, "--infer_backend", backend,
                  "--val_dataset", prompts, "--result_path", output / "swift-result.jsonl",
                  "--max_new_tokens", 128, "--temperature", 0, "--stream", "false", "--use_hf", "true"]
    if backend == "vllm":
        swift_args += ["--vllm_max_model_len", 2048, "--vllm_gpu_memory_utilization", args.gpu_memory_share]
    common.run(swift_args, cwd=output)

    answers = output / "answers.jsonl"
    with open(output / "swift-result.jsonl", encoding="utf-8") as source, open(answers, "w", encoding="utf-8") as target:
        for line in source:
            record = json.loads(line)
            target.write(json.dumps({"messages": common.prompt_of(record["messages"]),
                                     "answer": record["response"]}) + "\n")
    common.write_json(output / "evaluation-manifest.json", {
        "base": args.model, "run": args.run, "backend": backend,
        "adapter_manifest_sha256": common.sha256(common.RUNS / args.run / "adapter-manifest.json") if args.run else None,
        "prompts_sha256": common.sha256(prompts),
        "answers_sha256": common.sha256(answers), "versions": common.versions()})
    print(f"answers: {answers}")


if __name__ == "__main__":
    main()
