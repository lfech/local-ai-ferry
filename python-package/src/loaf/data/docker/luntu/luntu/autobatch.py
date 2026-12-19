"""Automatic batch size, gradient accumulation and process count for training (RUI-11); pure, no I/O except the model files.

The estimate is deliberately simple and conservative: weights, gradients and optimizer states, plus the activations of
one sample times the per-device batch, plus a fixed overhead. It keeps the recipe's global batch size
(`nproc * per_device_batch * grad_accum`) and picks the largest per-device batch that fits the GPU with the least free
memory among the chosen ones. Values the user set win. After an out-of-memory error, `after_oom` halves the batch.
"""

import re
from dataclasses import dataclass
import json
from pathlib import Path

MIB = 1 << 20
DTYPE_BYTES = {"float32": 4, "float16": 2, "bfloat16": 2}
BUDGET = 0.9
OVERHEAD_MIB = 1024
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


def lora_params(info: ModelInfo, rank: int) -> int:
    """Trainable parameters of a LoRA on all linear layers: rank times the in and out width of each projection."""
    per_layer = rank * (4 * 2 * info.hidden_size + 3 * (info.hidden_size + info.intermediate_size))
    return per_layer * info.layers


def static_mib(info: ModelInfo, method: str, dtype: str, lora_rank: int = 8) -> float:
    """Weights, gradients and optimizer states of one process, in MiB."""
    weights = info.params * DTYPE_BYTES[dtype]
    if method == "full":
        return (weights + info.params * DTYPE_BYTES[dtype] + info.params * 8) / MIB
    trainable = lora_params(info, lora_rank)
    return (weights + trainable * 16) / MIB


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
                 lora_rank: int = 8) -> int:
    static = static_mib(info, method, dtype, lora_rank)
    return int(static * 1.1 + OVERHEAD_MIB + batch * activation_mib(info, max_length, dtype, checkpointing))


def divisors_descending(number: int) -> list[int]:
    return [d for d in range(number, 0, -1) if number % d == 0]


def plan(info: ModelInfo, *, method: str, dtype: str, max_length: int, checkpointing: bool, global_batch: int,
         gpus: list[dict], lora_rank: int = 8, overrides: dict | None = None, row_tokens: int | None = None) -> dict:
    """The batch plan: `{nproc, per_device_batch, grad_accum, global_batch, reason, estimate_mib, gpus, fits}` (RUI-11).

    `gpus` are the assigned GPUs as `{index, free_mib, ...}`; an empty list is the CPU mode. `overrides` may set
    `nproc`, `per_device_batch` and `grad_accum`, which then win over the computed values. `row_tokens` is an upper
    bound of the longest row of the dataset; the estimate then uses the shorter of it and `max_length` per sample.
    """
    overrides = overrides or {}
    max_length = min(max_length, row_tokens) if row_tokens else max_length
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
        fitting = [b for b in divisors_descending(per_process)
                   if estimate_mib(info, method, dtype, max_length, checkpointing, b, lora_rank) <= budget]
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
        if budget is None or estimate_mib(info, method, dtype, max_length, checkpointing, value, lora_rank) <= budget:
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
    result_global = batch * accum * count
    notes.insert(0, f"{count} x {batch} x {accum} = {result_global} samples per step" +
                 ("" if result_global == global_batch else f" (recipe asks for {global_batch})"))
    return {"nproc": count, "per_device_batch": batch, "grad_accum": accum, "global_batch": result_global,
            "reason": "; ".join(notes), "gpus": [gpu["index"] for gpu in chosen], "fits": fits,
            "estimate_mib": estimate_mib(info, method, dtype, max_length, checkpointing, batch, lora_rank)}


OOM_LINE = re.compile(r"\s*(?:[\w.]*OutOfMemoryError\b|RuntimeError: CUDA out of memory)")
OOM_TAIL_LINES = 40


def is_oom(log_text: str) -> bool:
    """True when the worker ended with an out-of-memory exception: an exception line among the last lines of its log.

    Training data that the log echoes, or an earlier message, never counts."""
    tail = [line for line in log_text.splitlines() if line.strip()][-OOM_TAIL_LINES:]
    return any(OOM_LINE.match(line) for line in tail)


def after_oom(batch: dict) -> dict | None:
    """The plan for the next attempt after an out-of-memory error, or None when the batch cannot shrink."""
    if batch["per_device_batch"] <= 1:
        return None
    smaller = batch["per_device_batch"] // 2
    accum = -(-batch["per_device_batch"] * batch["grad_accum"] // smaller)
    reason = (f"out of memory: per-device batch {batch['per_device_batch']} -> {smaller}, "
              f"accumulation {batch['grad_accum']} -> {accum}")
    return {**batch, "per_device_batch": smaller, "grad_accum": accum, "reason": reason,
            "global_batch": smaller * accum * batch["nproc"]}
