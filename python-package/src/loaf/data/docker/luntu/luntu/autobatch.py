"""Automatic batch size, gradient accumulation and process count for training (RUI-11); pure, no I/O except the model files.

The estimate is deliberately simple and conservative: weights, gradients and optimizer states, plus the activations of
one sample times the per-device batch, plus a fixed overhead. It keeps the recipe's global batch size
(`nproc * per_device_batch * grad_accum`) and picks the largest per-device batch that fits the GPU with the least free
memory among the chosen ones. Values the user set win. After an out-of-memory error, `after_oom` halves the batch.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
import json
from pathlib import Path

MIB = 1 << 20
DTYPE_BYTES = {"float32": 4, "float16": 2, "bfloat16": 2}
BUDGET = 0.9
OVERHEAD_MIB = 1024
# bitsandbytes stores each weight in the quantized width plus one absmax/quant map per block; the embeddings stay in the
# model dtype. The overhead is deliberately generous so the estimate never falls below the real allocation.
QUANT_BITS = (4, 8)
QUANT_OVERHEAD = 1.15
MAX_OOM_RETRIES = 3
# Gated MLP with an intermediate size of four times the hidden size is assumed when config.json names none.
DEFAULT_INTERMEDIATE_FACTOR = 4


@dataclass(frozen=True)
class ModelInfo:
    """What the estimate needs from a model: parameter count, shape and the dtype of its weights."""
    params: int
    hidden_size: int
    layers: int
    vocab_size: int
    intermediate_size: int
    dtype: str

    def to_dict(self) -> dict:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, data: dict) -> "ModelInfo":
        return cls(**{name: data[name] for name in cls.__dataclass_fields__})


def read_model_info(folder: str | Path) -> ModelInfo:
    """ModelInfo from config.json and the size of the safetensors files; ValueError for an unreadable model."""
    folder = Path(folder)
    try:
        config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read config.json: {exc}") from exc
    text = config.get("text_config") if isinstance(config.get("text_config"), dict) else config
    hidden, layers = text.get("hidden_size"), text.get("num_hidden_layers")
    vocab = text.get("vocab_size") or config.get("vocab_size")
    if not all(isinstance(value, int) and value > 0 for value in (hidden, layers, vocab)):
        raise ValueError("config.json has no hidden_size, num_hidden_layers and vocab_size")
    intermediate = text.get("intermediate_size")
    intermediate = intermediate if isinstance(intermediate, int) and intermediate > 0 else hidden * DEFAULT_INTERMEDIATE_FACTOR
    dtype = str(config.get("torch_dtype") or config.get("dtype") or text.get("torch_dtype") or "bfloat16")
    dtype = dtype if dtype in DTYPE_BYTES else "bfloat16"
    weight_bytes = sum(path.stat().st_size for path in folder.glob("*.safetensors") if path.is_file())
    if weight_bytes:
        params = weight_bytes // DTYPE_BYTES[dtype]
    else:
        per_layer = 4 * hidden * hidden + 3 * hidden * intermediate
        params = layers * per_layer + vocab * hidden * (1 if text.get("tie_word_embeddings", True) else 2)
    return ModelInfo(params, hidden, layers, vocab, intermediate, dtype)


def context_limit(folder: str | Path) -> int | None:
    """The longest sequence that the model's configuration allows (max_position_embeddings), or None."""
    try:
        config = json.loads((Path(folder) / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(config, dict):
        return None
    nested = config.get("text_config")
    text = nested if isinstance(nested, dict) else config
    limit = text.get("max_position_embeddings")
    return limit if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0 else None


def quantization_bits(arguments: Mapping[str, object]) -> int | None:
    """The quantized frozen base width for bitsandbytes settings, or None when the base stays in the model dtype."""
    method = str(arguments.get("quant_method") or "").lower()
    if method not in ("bnb", "bitsandbytes"):
        return None
    try:
        bits = int(arguments.get("quant_bits"))  # type: ignore[call-overload]  # anything else is no number
    except (TypeError, ValueError):
        return None
    return bits if bits in QUANT_BITS else None


def lora_params(info: ModelInfo, rank: int) -> int:
    """Trainable parameters of a LoRA on all linear layers: rank times the in and out width of each projection."""
    per_layer = rank * (4 * 2 * info.hidden_size + 3 * (info.hidden_size + info.intermediate_size))
    return per_layer * info.layers


def profile(command: str | None, arguments: Mapping[str, object]) -> dict:
    """How a training method uses memory beyond plain SFT (bug 7): preference methods run two sequences per sample
    (chosen and rejected; KTO its completion and a KL completion), and full DPO and KTO hold a frozen copy of the start
    model as the reference. LoRA DPO and KTO use the start model with the adapter switched off (or a second small
    adapter) as the reference, which needs no copy. KTO needs a global batch of at least two samples."""
    if command != "rlhf":
        return {"pairs": False, "reference": None, "min_global": 1}
    kind = str(arguments.get("rlhf_type") or "dpo")
    full = arguments.get("tuner_type") == "full"
    reference = None
    if kind in ("dpo", "kto"):
        reference = "copy" if full else ("adapter" if arguments.get("ref_adapters") else "base")
    return {"pairs": True, "reference": reference, "min_global": 2 if kind == "kto" else 1}


def static_mib(info: ModelInfo, method: str, dtype: str, lora_rank: int = 8, *,
               quant_bits: int | None = None, reference: str | None = None) -> float:
    """Weights, gradients and optimizer states of one process, in MiB.

    `quant_bits` (4 or 8) describes a bitsandbytes-quantized frozen base model with LoRA; the base weights shrink to
    the packed width plus quantization metadata while the embeddings and the trainable adapter stay in the model dtype.
    """
    size = DTYPE_BYTES[dtype]
    weights: float = info.params * size
    if method == "lora" and quant_bits in QUANT_BITS:
        embeddings = info.vocab_size * info.hidden_size
        quantized = max(0, info.params - embeddings) * (quant_bits / 8) * QUANT_OVERHEAD
        weights = quantized + embeddings * size
    if method == "full":
        # A full-parameter reference model is a frozen copy of the weights: no gradients, no optimizer states.
        copy = info.params * size if reference == "copy" else 0
        return (weights + info.params * size + info.params * 8 + copy) / MIB
    trainable = lora_params(info, lora_rank)
    # A reference adapter is a second, frozen LoRA of the same size.
    extra = trainable * size if reference == "adapter" else 0
    return (weights + trainable * 16 + extra) / MIB


def activation_mib(info: ModelInfo, max_length: int, dtype: str, checkpointing: bool) -> float:
    """Activation memory of one sample, in MiB: all layers, or only their inputs and one layer with checkpointing."""
    size = DTYPE_BYTES[dtype]
    per_layer = 34 * max_length * info.hidden_size * size / 2
    layers = info.layers * max_length * info.hidden_size * size + per_layer if checkpointing else info.layers * per_layer
    # Logits and their gradient in the model's dtype, plus the float32 upcast, log-softmax and its gradient of the loss.
    # Measured on 2026-12-18 with Qwen2.5-0.5B on an RTX 4070 Ti SUPER: 3.9 GiB (LoRA) and 4.8 GiB (full) per
    # 2048-token sample, which the former 10 bytes per logit (2.9 GiB) underestimated.
    logits = max_length * info.vocab_size * (2 * size + 12)
    return (layers + logits) / MIB


def estimate_mib(info: ModelInfo, method: str, dtype: str, max_length: int, checkpointing: bool, batch: int,
                 lora_rank: int = 8, *, quant_bits: int | None = None, pairs: bool = False,
                 reference: str | None = None) -> int:
    """Peak memory of one process in MiB; `pairs` doubles the sequences per sample (preference methods), `reference`
    adds a frozen reference copy ("copy") or adapter ("adapter")."""
    static = static_mib(info, method, dtype, lora_rank, quant_bits=quant_bits, reference=reference)
    sequences = 2 if pairs else 1
    return int(static * 1.1 + OVERHEAD_MIB + batch * sequences * activation_mib(info, max_length, dtype, checkpointing))


def divisors_descending(number: int) -> list[int]:
    return [d for d in range(number, 0, -1) if number % d == 0]


def plan(info: ModelInfo, *, method: str, dtype: str, max_length: int, checkpointing: bool, global_batch: int,
         gpus: list[dict], lora_rank: int = 8, overrides: dict | None = None, row_tokens: int | None = None,
         quant_bits: int | None = None, packing: bool = False, pairs: bool = False, reference: str | None = None,
         min_global: int = 1) -> dict:
    """The batch plan: `{nproc, per_device_batch, grad_accum, global_batch, reason, estimate_mib, gpus, fits}` (RUI-11).

    `gpus` are the assigned GPUs as `{index, free_mib, ...}`; an empty list is the CPU mode. `overrides` may set
    `nproc`, `per_device_batch` and `grad_accum`, which then win over the computed values. `row_tokens` is an upper
    bound of the longest row of the dataset; the estimate then uses the shorter of it and `max_length` per sample,
    except with `packing`, where samples fill `max_length`. `quant_bits` accounts for a quantized frozen base model.
    `pairs` and `reference` describe a preference method (see `profile`); `min_global` is the smallest global batch the
    method trains with (KTO: 2).
    """
    overrides = overrides or {}
    if quant_bits not in QUANT_BITS:
        quant_bits = None
    sample_tokens = max_length if packing or not row_tokens else min(max_length, row_tokens)

    def estimate(value: int) -> int:
        return estimate_mib(info, method, dtype, sample_tokens, checkpointing, value, lora_rank, quant_bits=quant_bits,
                            pairs=pairs, reference=reference)
    dtype = dtype if dtype in DTYPE_BYTES else info.dtype
    if method not in ("lora", "full"):
        raise ValueError(f"unknown method {method!r}")
    ranked = sorted(gpus, key=lambda gpu: -gpu["free_mib"])
    wanted = overrides.get("nproc")
    count = max(1, min(wanted if wanted else len(ranked) or 1, len(ranked) or 1, global_batch))
    if not wanted:
        while global_batch % count:
            count -= 1
    chosen = ranked[:count]
    per_process = max(1, global_batch // count)
    notes = []
    fits = True
    budget = None
    if chosen:
        budget = min(gpu["free_mib"] for gpu in chosen) * BUDGET
        fitting = [b for b in divisors_descending(per_process) if estimate(b) <= budget]
        batch = fitting[0] if fitting else 1
        fits = bool(fitting)
        notes.append(f"{count} GPU{'s' if count > 1 else ''} with at least {int(budget / BUDGET)} MiB free")
        if not fits:
            notes.append("the model does not fit even with batch 1; training will probably run out of memory")
    else:
        batch = 1
        notes.append("CPU mode: batch 1")
    accum = max(1, -(-per_process // batch))

    def manual_fits(value: int) -> bool:
        """Whether a batch of yours is within the budget; a note says so when it may not be."""
        if budget is None or estimate(value) <= budget:
            return True
        notes.append("may not fit")
        return False

    if "per_device_batch" in overrides:
        batch = overrides["per_device_batch"]
        accum = overrides.get("grad_accum") or max(1, -(-global_batch // (batch * count)))
        notes.append("batch set by you")
        fits = manual_fits(batch)
    elif "grad_accum" in overrides:
        accum = overrides["grad_accum"]
        batch = max(1, global_batch // (accum * count))
        notes.append("accumulation set by you")
        fits = manual_fits(batch)
    if wanted:
        notes.append("process count set by you")
    if quant_bits:
        notes.append(f"{quant_bits}-bit quantized base")
    if packing:
        notes.append("packed samples")
    if pairs:
        notes.append("two sequences per sample (preference pairs)")
    if reference == "copy":
        notes.append("a frozen copy of the model as reference")
    elif reference == "adapter":
        notes.append("reference adapter")
    result_global = batch * accum * count
    if result_global < min_global:
        fits = False
        notes.append(f"this method needs a global batch of at least {min_global}")
    notes.insert(0, f"{count} x {batch} x {accum} = {result_global} samples per step" +
                 ("" if result_global == global_batch else f" (recipe asks for {global_batch})"))
    return {"nproc": count, "per_device_batch": batch, "grad_accum": accum, "global_batch": result_global,
            "reason": "; ".join(notes), "gpus": [gpu["index"] for gpu in chosen], "fits": fits,
            "estimate_mib": estimate(batch), "min_global": min_global}


def memory_limits(gpus: list[dict], chosen: list[int], *, budget: float = BUDGET) -> list[float]:
    """Per-device memory fractions for `torch.cuda.set_per_process_memory_fraction` in local device order.

    Each fraction caps one worker process below the free memory that the plan used, so a too-large allocation raises a
    CUDA out-of-memory error instead of letting the driver spill into system RAM. Empty lists (CPU mode) return [].
    """
    by_index = {gpu.get("index"): gpu for gpu in gpus}
    limits = []
    for index in sorted(chosen):
        gpu = by_index.get(index)
        if not isinstance(gpu, dict):
            limits.append(0.05)
            continue
        total, free = gpu.get("total_mib"), gpu.get("free_mib")
        if not isinstance(total, (int, float)) or total <= 0:
            limits.append(0.05)
            continue
        if not isinstance(free, (int, float)) or free <= 0:
            limits.append(0.05)
            continue
        fraction = min(free, total) * budget / total
        limits.append(round(min(0.98, max(0.05, fraction)), 4))
    return limits


OOM_LINE = re.compile(r"\s*(?:[\w.]*OutOfMemoryError\b|RuntimeError: CUDA out of memory)")
OOM_TAIL_LINES = 40


def is_oom(log_text: str) -> bool:
    """True when the worker ended with an out-of-memory exception: an exception line among the last lines of its log.

    Training data that the log echoes, or an earlier message, never counts."""
    tail = [line for line in log_text.splitlines() if line.strip()][-OOM_TAIL_LINES:]
    return any(OOM_LINE.match(line) for line in tail)


def after_oom(batch: dict, *, cause: str = "out of memory") -> dict | None:
    """The plan for the next attempt after an out-of-memory error, or None when the batch cannot shrink."""
    if batch["per_device_batch"] <= 1:
        return None
    smaller = batch["per_device_batch"] // 2
    accum = -(-batch["per_device_batch"] * batch["grad_accum"] // smaller)
    reason = (f"{cause}: per-device batch {batch['per_device_batch']} -> {smaller}, "
              f"accumulation {batch['grad_accum']} -> {accum}")
    return {**batch, "per_device_batch": smaller, "grad_accum": accum, "reason": reason,
            "global_batch": smaller * accum * batch["nproc"]}
