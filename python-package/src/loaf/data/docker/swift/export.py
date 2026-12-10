"""Merge an adapter into its own base model and convert the result to GGUF.

usage: export.py MODEL RUN OUTPUT [--quantization Q8_0|Q6_K|Q5_K_M|Q4_K_M|F16]

MODEL is a folder of /models, RUN a train.py output of /runs trained on it, and OUTPUT a new folder of /runs that
receives model.gguf and export-manifest.json. The GGUF always comes from the model's own safetensors.
"""

import argparse

import swift_common as common

# The converter writes F16 and Q8_0 itself; llama-quantize derives the K-quantizations from its F16 output.
CONVERTED = {"F16": "f16", "Q8_0": "q8_0"}
QUANTIZATIONS = ("Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M", "F16")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("model")
    parser.add_argument("run")
    parser.add_argument("output")
    parser.add_argument("--quantization", choices=QUANTIZATIONS, default="Q8_0")
    parser.add_argument("--template", help="MS-SWIFT chat template in place of the one its registry gives the model")
    args = parser.parse_args()

    folder, identity = common.model_folder(args.model)
    common.verify_model(folder, identity)
    adapter = common.verified_adapter(args.run, args.model)
    output = common.output_folder(args.output)

    common.run(["swift", "export", *common.model_arguments(folder, identity, args.template), "--adapters", adapter, "--merge_lora", "true",
                "--output_dir", output / "merged", "--use_hf", "true"], cwd=output)
    merged = output / "merged"
    if not list(merged.glob("*.safetensors")):
        common.fail("swift export wrote no merged safetensors")
    gguf = output / "model.gguf"
    converted = gguf if args.quantization in CONVERTED else output / "model-f16.gguf"
    common.run(["python3", common.LLAMA_CPP / "convert_hf_to_gguf.py", merged,
                "--outtype", CONVERTED.get(args.quantization, "f16"), "--outfile", converted], cwd=output)
    if converted != gguf:
        common.run([common.LLAMA_CPP / "llama-quantize", converted, gguf, args.quantization], cwd=output)
        converted.unlink()
    run_manifest = common.RUNS / args.run / "adapter-manifest.json"
    common.write_json(output / "export-manifest.json", {
        "gguf": {"file": gguf.name, "size": gguf.stat().st_size, "sha256": common.sha256(gguf)},
        "quantization": args.quantization,
        "base": {"name": args.model, "source": identity.get("source"), "revision": identity.get("revision"),
                 "origin": identity.get("origin")},
        "adapter": {"run": args.run, "manifest_sha256": common.sha256(run_manifest)},
        "converter": {"llama.cpp": (common.LLAMA_CPP / "COMMIT").read_text().strip()},
        "versions": common.versions()})
    print(f"gguf: {gguf}")


if __name__ == "__main__":
    main()
