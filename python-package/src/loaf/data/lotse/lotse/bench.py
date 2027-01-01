"""The Python-side measurements of the Lotse engine plan, milestone M1 (docs/proposals/lotse-backend.md section 6).

- `layer`: the seven LoRA linears of one Qwen3 decoder layer (q, k, v, o, gate, up, down) as MS-SWIFT builds them
  with PEFT: bf16 base, float32 adapters (PEFT's `autocast_adapter_dtype`), r 16, alpha 32, dropout 0.05 or 0.
  Forward and backward (input gradients and adapter gradients, the base frozen) are timed with CUDA events; q, k and
  v share one input, gate and up another, as in the model. The base linears without adapters are timed beside them.
- `profile`: torch.profiler over steps 10 to 20 of a plain MS-SWIFT run of an experiment specification, the step's
  time by kind: base GEMMs, LoRA path, attention, logits and loss, norms and elementwise, optimizer, host gaps.

How a kernel gets its kind. Module hooks open profiler ranges while the profile runs: `lotse::lora` around each PEFT
LoRA layer, `lotse::base` around its frozen base linear, `lotse::decoder` around the decoder stack (embedding, layers,
final norm), `lotse::head` around the output head, `lotse::forward` around the trainer's `compute_loss` (so the loss
and the token accuracy are inside it but outside the decoder) and `lotse::clip` around gradient clipping. A kernel
belongs to the CPU operator that launched it; the operator's enclosing ranges decide. The backward runs on
autograd's own thread, where no range is open: an `autograd::engine::evaluate_function` takes the ranges of the
forward operator that recorded the same sequence number on its forward thread. Recomputed forwards under gradient
checkpointing run the module hooks again and so carry their own ranges.

Run in the loaf/swift image, the data folder at /work:
    python -m lotse.bench layer --config /work/models/Qwen3-0.6B-Base/config.json --out /work/bench/m1/peft-layer.json
    python -m lotse.bench profile --spec /work/experiments/triage-1.json --arm plain --rate 1e-4 --seed 1 \
        --out /work/bench/m1/swift-profile.json
"""

import argparse
import json
import os
import platform
import statistics as stats
import sys
import time

LINEARS = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")
# Which linears read the same input tensor in a Qwen3 decoder layer.
INPUTS = {"q_proj": "attention", "k_proj": "attention", "v_proj": "attention", "o_proj": "o",
          "gate_proj": "mlp", "up_proj": "mlp", "down_proj": "down"}
RANK, ALPHA = 16, 32
KINDS = ("base_gemm", "lora", "attention", "logits_loss", "norms_elementwise", "optimizer", "other")


# --- the layer benchmark -----------------------------------------------------------------------------------------

def layer_shapes(config: dict) -> dict[str, tuple[int, int]]:
    """`{linear: (in_features, out_features)}` of one decoder layer of a Qwen3 `config.json`."""
    hidden, inner = config["hidden_size"], config["intermediate_size"]
    head = config.get("head_dim") or hidden // config["num_attention_heads"]
    q, kv = config["num_attention_heads"] * head, config["num_key_value_heads"] * head
    return {"q_proj": (hidden, q), "k_proj": (hidden, kv), "v_proj": (hidden, kv), "o_proj": (q, hidden),
            "gate_proj": (hidden, inner), "up_proj": (hidden, inner), "down_proj": (inner, hidden)}


def layer_flops(shapes: dict, tokens: int, rank: int | None) -> dict:
    """Matrix-multiply FLOPs of the seven linears, `{"forward", "backward"}`; rank None is the base alone.

    Forward per linear: 2·T·i·o for the base, 2·T·r·(i + o) for x·Aᵀ and h·Bᵀ. Backward with a frozen base: the input
    gradient 2·T·i·o through the base; through the adapter dB, dh, dA and dx, 2·T·r·o + 2·T·r·o + 2·T·r·i + 2·T·r·i.
    """
    forward = backward = 0
    for i, o in shapes.values():
        forward += 2 * tokens * i * o
        backward += 2 * tokens * i * o
        if rank:
            forward += 2 * tokens * rank * (i + o)
            backward += 4 * tokens * rank * (i + o)
    return {"forward": forward, "backward": backward}


def build_layer(shapes: dict, dropout: float | None, device: str, seed: int):
    """The seven bf16 linears in a module, wrapped by PEFT as MS-SWIFT does (dropout None: no adapter)."""
    import torch

    torch.manual_seed(seed)
    layer = torch.nn.Module()
    for name, (i, o) in shapes.items():
        setattr(layer, name, torch.nn.Linear(i, o, bias=False))
    layer = layer.to(device=device, dtype=torch.bfloat16).requires_grad_(False)
    if dropout is None:
        return layer
    from peft import LoraConfig, get_peft_model
    model = get_peft_model(layer, LoraConfig(r=RANK, lora_alpha=ALPHA, lora_dropout=dropout,
                                             target_modules=list(LINEARS)))
    model.train()
    # PEFT starts B at zero; random values keep the timing free of zero shortcuts.
    generator = torch.Generator(device="cpu").manual_seed(seed + 1)
    for name, parameter in model.named_parameters():
        if "lora_B" in name:
            parameter.data.copy_(torch.randn(parameter.shape, generator=generator) * 0.01)
    return model


def layer_step(model, shapes: dict, inputs: dict) -> dict:
    """One forward (returned outputs) of the seven linears; the caller times it and the backward apart."""
    root = model.base_model.model if hasattr(model, "base_model") else model
    return {name: getattr(root, name)(inputs[INPUTS[name]]) for name in shapes}


def time_layer(shapes: dict, tokens: int, dropout: float | None, device: str = "cuda", repeats: int = 50,
               warmup: int = 10, seed: int = 1) -> dict:
    """Median milliseconds of forward and backward of the seven linears at `tokens` tokens."""
    import torch

    model = build_layer(shapes, dropout, device, seed)
    generator = torch.Generator(device="cpu").manual_seed(seed + 2)
    widths = {INPUTS[name]: i for name, (i, _o) in shapes.items()}
    inputs = {key: torch.randn(tokens, width, generator=generator).to(device, torch.bfloat16).requires_grad_(True)
              for key, width in widths.items()}
    grads = {name: torch.randn(tokens, o, generator=generator).to(device, torch.bfloat16)
             for name, (_i, o) in shapes.items()}
    cuda = device.startswith("cuda")

    def mark():
        if cuda:
            event = torch.cuda.Event(enable_timing=True)
            event.record()
            return event
        return time.perf_counter()

    def elapsed(a, b):
        if cuda:
            b.synchronize()
            return a.elapsed_time(b)
        return (b - a) * 1e3

    forward, backward = [], []
    for repeat in range(warmup + repeats):
        for tensor in inputs.values():
            tensor.grad = None
        model.zero_grad(set_to_none=True)
        start = mark()
        outputs = layer_step(model, shapes, inputs)
        middle = mark()
        torch.autograd.backward([outputs[n] for n in shapes], [grads[n] for n in shapes])
        end = mark()
        if repeat >= warmup:
            forward.append(elapsed(start, middle))
            backward.append(elapsed(middle, end))
    flops = layer_flops(shapes, tokens, RANK if dropout is not None else None)
    f, b = stats.median(forward), stats.median(backward)
    return {"tokens": tokens, "lora": dropout is not None, "dropout": dropout, "forward_ms": f, "backward_ms": b,
            "total_ms": f + b, "forward_tflops": flops["forward"] / f / 1e9,
            "backward_tflops": flops["backward"] / b / 1e9,
            "forward_ms_spread": [min(forward), max(forward)], "backward_ms_spread": [min(backward), max(backward)]}


def run_layer(config_path: str, out: str, tokens: list[int], repeats: int, seed: int, device: str = "cuda") -> dict:
    import peft
    import torch

    with open(config_path, encoding="utf-8") as stream:
        shapes = layer_shapes(json.load(stream))
    results = [time_layer(shapes, t, dropout, device, repeats=repeats, seed=seed)
               for t in tokens for dropout in (0.05, 0.0, None)]
    report = {"what": "seven linears of one decoder layer, PEFT LoRA as MS-SWIFT builds it, forward + backward",
              "config": config_path, "shapes": shapes, "rank": RANK, "alpha": ALPHA, "base_dtype": "bfloat16",
              "adapter_dtype": "float32 (PEFT autocast_adapter_dtype)", "repeats": repeats, "seed": seed,
              "statistic": "median over repeats, CUDA events", "torch": torch.__version__, "peft": peft.__version__,
              "device": torch.cuda.get_device_name() if device.startswith("cuda") else platform.processor(),
              "results": results,
              "by_dropout": {("base" if r["dropout"] is None else f"{r['dropout']:g}"): {} for r in results}}
    for r in results:
        key = "base" if r["dropout"] is None else f"{r['dropout']:g}"
        report["by_dropout"][key][str(r["tokens"])] = {k: r[k] for k in ("forward_ms", "backward_ms", "total_ms")}
    write_json(out, report)
    return report


# --- the profile: attribution of kernels to kinds -----------------------------------------------------------------

EVALUATE = "autograd::engine::evaluate_function: "
LABELS = ("lotse::base", "lotse::lora", "lotse::head", "lotse::decoder", "lotse::forward", "lotse::clip")
ATTENTION = ("scaled_dot_product", "flash", "attention", "fmha", "efficient_attention", "cudnn_sdpa")
GEMM_KERNELS = ("gemm", "cutlass", "xmma", "nvjet", "cublas", "splitk")
GEMM_OPS = ("aten::mm", "aten::addmm", "aten::bmm", "aten::baddbmm", "aten::matmul", "aten::linear")
CASTS = ("aten::to", "aten::_to_copy", "aten::copy_", "ToCopyBackward")
DROPOUT = ("dropout", "bernoulli", "NativeDropoutBackward")


def is_gemm(kernel: str, chain: list[str]) -> bool:
    """A matrix-multiply kernel: by its name, or launched by a matrix-multiply operator (not its epilogues)."""
    low = kernel.lower()
    if any(k in low for k in GEMM_KERNELS):
        return True
    return bool(chain) and chain[0] in GEMM_OPS and "elementwise" not in low and "reduce" not in low


def kind_of(kernel: str, chain: list[str]) -> tuple[str, str]:
    """`(kind, detail)` of a device kernel from the names of its enclosing operators and ranges, innermost first
    (a backward operator's chain continues with its forward operator's chain)."""
    label = next((n for n in chain if n in LABELS), None)
    if label == "lotse::clip" or any(n.startswith("Optimizer.") for n in chain):
        return "optimizer", "step" if label != "lotse::clip" else "clip"
    if label == "lotse::base":
        return ("base_gemm", "gemm") if is_gemm(kernel, chain) else ("norms_elementwise", "base other")
    if label == "lotse::lora":
        if is_gemm(kernel, chain):
            return "lora", "small gemm"
        if any(n.startswith(CASTS) for n in chain[:4]):
            return "lora", "cast"
        if any(d.lower() in n.lower() for n in chain[:4] for d in DROPOUT):
            return "lora", "dropout"
        return "lora", "elementwise"
    if label == "lotse::decoder":
        inner = chain[:chain.index(label)]
        if any(a in n.lower() for n in inner for a in ATTENTION):
            return "attention", "sdpa"
        if is_gemm(kernel, chain):
            return "base_gemm", "other gemm"
        return "norms_elementwise", "decoder"
    if label is None and any(a in n.lower() for n in chain for a in ATTENTION):
        return "attention", "sdpa outside the decoder range"
    if label == "lotse::head":
        return "logits_loss", "head gemm" if is_gemm(kernel, chain) else "head other"
    if label == "lotse::forward":
        return "logits_loss", "loss"
    if any(n.startswith(EVALUATE + "torch::autograd::AccumulateGrad") for n in chain):
        return "lora", "accumulate grad"  # only the adapters have gradients
    return "other", chain[0] if chain else "no operator"


def chains(records: list[dict]) -> dict[int, list[str]]:
    """`{correlation id: [names of the operator and its enclosing ranges, innermost first]}` for every CPU operator,
    a backward operator's chain resolved through its forward operator (module docstring)."""
    cpu = [r for r in records if r["activity"] in ("cpu_op", "user_annotation")]
    parent, by_id = {}, {}
    for thread in {r["thread"] for r in cpu}:
        stack = []
        for r in sorted((r for r in cpu if r["thread"] == thread), key=lambda r: (r["start"], -r["end"])):
            while stack and stack[-1]["end"] < r["end"]:
                stack.pop()
            parent[r["id"]] = stack[-1]["id"] if stack else None
            stack.append(r)
    for r in cpu:
        by_id[r["id"]] = r

    def own(identifier):
        out = []
        while identifier is not None:
            out.append(by_id[identifier])
            identifier = parent[identifier]
        return out

    # The forward operator of each (thread, sequence number); the deepest one is the one that built the node.
    forward = {}
    for r in cpu:
        if r["seq"] >= 0 and not r["name"].startswith(EVALUATE) and r["activity"] == "cpu_op":
            key = (r["thread"], r["seq"])
            if key not in forward or len(own(r["id"])) > len(own(forward[key]["id"])):
                forward[key] = r
    memo = {}

    def resolve(identifier, depth=0):
        # A forward operator can itself sit in a backward (a recomputed forward under reentrant checkpointing):
        # its chain is resolved the same way, so it reaches the ranges of the original forward.
        if identifier in memo:
            return memo[identifier]
        path, names = own(identifier), []
        for i, event in enumerate(path):
            names.append(event["name"])
            if event["name"] in LABELS:
                names.extend(e["name"] for e in path[i + 1:])
                break
            if event["name"].startswith(EVALUATE) and event["seq"] >= 0:
                source = forward.get((event["fwd_thread"], event["seq"]))
                if source is not None and source["id"] != identifier and depth < 16:
                    names.extend(resolve(source["id"], depth + 1))
                    break
        memo[identifier] = names
        return names

    return {r["id"]: resolve(r["id"]) for r in cpu}


def union_length(intervals: list[tuple[float, float]]) -> float:
    """Total length covered by the intervals."""
    total, end = 0.0, None
    for a, b in sorted(intervals):
        if end is None or a > end:
            total += b - a
            end = b
        elif b > end:
            total += b - end
            end = b
    return total


def breakdown(records: list[dict], wall_ms: float, steps: int, step_ms: float | None = None) -> dict:
    """The step's time by kind, in ms per step, from flat profiler records (`records`). The profiler slows the host
    side; with `step_ms`, the step time measured without it, the host gaps and shares are also given against that
    step (`at_unprofiled_step`), the device times taken as measured."""
    names = chains(records)
    device = [r for r in records if r["activity"] in ("kernel", "gpu_memcpy", "gpu_memset")]
    kinds = {k: 0.0 for k in KINDS}
    details, top = {}, {}
    for r in device:
        chain = names.get(r["link"], [])
        kind, detail = kind_of(r["name"], chain) if r["activity"] == "kernel" else ("other", r["activity"])
        ms = (r["end"] - r["start"]) / 1e3
        kinds[kind] += ms
        details.setdefault(kind, {}).setdefault(detail, 0.0)
        details[kind][detail] += ms
        top.setdefault(kind, {}).setdefault(r["name"][:120], 0.0)
        top[kind][r["name"][:120]] += ms
    busy = union_length([(r["start"], r["end"]) for r in device]) / 1e3
    step = wall_ms / steps
    per_step = {k: v / steps for k, v in kinds.items()}
    per_step["host_gaps"] = max(wall_ms - busy, 0.0) / steps
    inside = per_step["base_gemm"] + per_step["attention"]
    head = details.get("logits_loss", {}).get("head gemm", 0.0) / steps
    out = {"steps": steps, "step_ms": step, "gpu_busy_ms": busy / steps, "kernel_sum_ms": sum(kinds.values()) / steps,
            "ms_per_step": per_step, "share": {k: v / step for k, v in per_step.items()},
            "share_outside_base_gemm_and_attention": 1 - inside / step,
            "share_outside_base_gemm_head_gemm_and_attention": 1 - (inside + head) / step,
            "detail_ms_per_step": {k: {d: v / steps for d, v in sorted(ds.items(), key=lambda x: -x[1])}
                                   for k, ds in details.items()},
            "top_kernels_ms_per_step": {k: dict(sorted(((n, v / steps) for n, v in ns.items()),
                                                       key=lambda x: -x[1])[:6]) for k, ns in top.items()}}
    if step_ms:
        fixed = {**{k: v for k, v in per_step.items() if k != "host_gaps"},
                 "host_gaps": max(step_ms - busy / steps, 0.0)}
        out["at_unprofiled_step"] = {"step_ms": step_ms, "ms_per_step": fixed,
                                     "share": {k: v / step_ms for k, v in fixed.items()},
                                     "share_outside_base_gemm_and_attention": 1 - inside / step_ms,
                                     "share_outside_base_gemm_head_gemm_and_attention":
                                         1 - (inside + head) / step_ms}
    return out


def kineto_records(profiler) -> list[dict]:
    """Flat records (name, activity, thread, start and end in µs, ids, sequence number) of a finished profiler."""
    out = []
    for e in profiler.profiler.kineto_results.events():
        out.append({"name": e.name(), "activity": str(e.activity_type()), "thread": e.start_thread_id(),
                    "start": e.start_ns() / 1e3, "end": e.end_ns() / 1e3, "id": e.correlation_id(),
                    "link": e.linked_correlation_id(), "seq": e.sequence_nr(), "fwd_thread": e.fwd_thread_id()})
    return out


class Labels:
    """Opens the `lotse::` ranges of the module docstring on a model and a trainer; `close` removes them."""

    def __init__(self, model, trainer=None):
        import torch
        from peft.tuners.lora import LoraLayer

        self.handles, self.restore = [], []

        def scope(module, label):
            opened = []

            def enter(_module, _args):
                opened.append(torch.profiler.record_function(label).__enter__())

            def leave(_module, _args, _output):
                if opened:
                    opened.pop().__exit__(None, None, None)

            self.handles.append(module.register_forward_pre_hook(enter))
            self.handles.append(module.register_forward_hook(leave, always_call=True))

        for module in model.modules():
            if isinstance(module, LoraLayer) and hasattr(module, "base_layer"):
                scope(module, "lotse::lora")
                scope(module.base_layer, "lotse::base")
            elif hasattr(module, "layers") and hasattr(module, "embed_tokens"):
                scope(module, "lotse::decoder")
        head = next((m for n, m in model.named_modules() if n.endswith("lm_head")), None)
        if head is not None:
            scope(head, "lotse::head")
        if trainer is not None:
            self.wrap(trainer, "compute_loss", "lotse::forward")
            self.wrap(trainer, "_clip_grad_norm", "lotse::clip")

    def wrap(self, owner, name, label):
        import torch
        original = getattr(owner, name)

        def wrapped(*args, **kwargs):
            with torch.profiler.record_function(label):
                return original(*args, **kwargs)

        setattr(owner, name, wrapped)
        self.restore.append((owner, name))

    def close(self):
        for handle in self.handles:
            handle.remove()
        for owner, name in self.restore:
            delattr(owner, name)  # the instance attribute; the class method shows again
        self.handles, self.restore = [], []


# --- the profile: the MS-SWIFT run --------------------------------------------------------------------------------

def swift_arguments(spec: dict, arm: str, rate: float, seed: int, output_dir: str) -> list[str]:
    """The argv of the experiment's job (`lotse.experiment.run_one`), saving nothing, with the profile callback."""
    from . import experiment

    job = next((j for j in experiment.jobs(spec) if j["arm"] == arm and j["rate"] == rate and j["seed"] == seed), None)
    if job is None:
        raise SystemExit(f"no job {arm}/lr{rate:g}/seed{seed} in the specification")
    if job["modules"]:
        raise SystemExit(f"arm {arm} has modules; the profile measures plain MS-SWIFT")
    arguments = {**spec["swift"], **job["swift"], "model": job["model"], "learning_rate": rate, "seed": seed,
                 "data_seed": seed, "output_dir": output_dir, "add_version": "false", "report_to": "none",
                 "check_model": "false", "save_strategy": "no", "callbacks": [CALLBACK]}
    return experiment.swift_argv(arguments)


CALLBACK = "lotse-bench-profile"


def run_profile(spec_path: str, arm: str, rate: float, seed: int, out: str, first: int = 10, last: int = 20) -> dict:
    """Train with MS-SWIFT up to step `last`, profiling steps `first` to `last`; write and return the breakdown."""
    import torch
    from swift.callbacks import TrainerCallback, callbacks_map
    from swift.cli.utils import try_use_single_device_mode

    with open(spec_path, encoding="utf-8") as stream:
        spec = json.load(stream)
    argv = swift_arguments(spec, arm, rate, seed, os.path.join(os.path.dirname(out), "swift-run"))
    report = {"spec": spec_path, "arm": arm, "rate": rate, "seed": seed, "steps": [first, last], "argv": argv,
              "torch": torch.__version__}

    class Profile(TrainerCallback):
        def __init__(self, args, trainer):
            super().__init__(args, trainer)
            self.trainer, self.ends, self.labels, self.profiler, self.started = trainer, [], None, None, 0.0

        def on_step_end(self, args, state, control, model=None, **kwargs):
            self.ends.append((state.global_step, time.perf_counter()))
            if state.global_step == first - 1:
                torch.cuda.synchronize()
                self.labels = Labels(model or self.trainer.model, self.trainer)
                self.profiler = torch.profiler.profile(activities=[torch.profiler.ProfilerActivity.CPU,
                                                                   torch.profiler.ProfilerActivity.CUDA])
                self.profiler.start()
                self.started = time.perf_counter()
            elif state.global_step == last:
                torch.cuda.synchronize()
                wall = (time.perf_counter() - self.started) * 1e3
                self.profiler.stop()
                self.labels.close()
                control.should_training_stop = True
                plain = [b - a for (s, a), (_t, b) in zip(self.ends, self.ends[1:]) if 2 <= s < first - 1]
                report["unprofiled_step_ms"] = 1e3 * stats.mean(plain) if plain else None
                report["unprofiled_steps"] = [3, first - 1]
                report["peak_gib"] = torch.cuda.max_memory_allocated() / 2 ** 30
                report.update(breakdown(kineto_records(self.profiler), wall, last - first + 1,
                                        report["unprofiled_step_ms"]))
                write_json(out, report)

    try_use_single_device_mode()
    callbacks_map[CALLBACK] = Profile
    import swift.pipelines
    getattr(swift.pipelines, {"pt": "pretrain_main", "sft": "sft_main"}[spec["command"]])(argv)
    return report


def write_json(path: str, value: dict):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2)
    os.replace(path + ".tmp", path)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m lotse.bench", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="what", required=True)
    layer = sub.add_parser("layer", help="PEFT LoRA linears of one decoder layer")
    layer.add_argument("--config", required=True, help="the model's config.json")
    layer.add_argument("--out", required=True)
    layer.add_argument("--tokens", type=int, nargs="+", default=[2276, 3250])
    layer.add_argument("--repeats", type=int, default=50)
    layer.add_argument("--seed", type=int, default=1)
    profile = sub.add_parser("profile", help="torch.profiler over steps of a plain MS-SWIFT run")
    profile.add_argument("--spec", required=True)
    profile.add_argument("--arm", default="plain")
    profile.add_argument("--rate", type=float, default=1e-4)
    profile.add_argument("--seed", type=int, default=1)
    profile.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    if args.what == "layer":
        report = run_layer(args.config, args.out, args.tokens, args.repeats, args.seed)
        for r in report["results"]:
            print(f"{r['tokens']} tokens, {'base' if r['dropout'] is None else 'dropout ' + format(r['dropout'], 'g')}:"
                  f" forward {r['forward_ms']:.3f} ms, backward {r['backward_ms']:.3f} ms")
    else:
        report = run_profile(args.spec, args.arm, args.rate, args.seed, args.out)
        print(json.dumps({k: report.get(k) for k in ("step_ms", "unprofiled_step_ms", "ms_per_step",
                                                     "share_outside_base_gemm_and_attention")}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
