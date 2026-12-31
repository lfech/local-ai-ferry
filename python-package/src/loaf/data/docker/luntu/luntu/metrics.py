"""Metrics in MS-SWIFT's training log: the dicts that its logger prints, one per logging step and evaluation."""

import ast
import json
import re

# MS-SWIFT prints `{'loss': '11.93', ..., 'global_step/max_steps': '1/8', ...}`, with every value as a string, and a
# progress bar may precede it on the same line.
METRIC_DICT = re.compile(r"\{[^{}]*'global_step/max_steps'[^{}]*\}")


# `eval_*` come from the validation loss, `test_*` from EvalScope on custom datasets (--eval_use_evalscope).
EVAL_PREFIXES = ("eval_", "test_")
# Timing counters that the trainer logs with the same prefixes; they are no scores.
NOT_SCORES = ("runtime", "samples_per_second", "steps_per_second")


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def evaluation_of(entry: dict) -> dict:
    """The evaluation numbers of a log entry by name: `eval_loss` is `loss`; EvalScope's `test_NAME` score is `NAME`."""
    return {key.split("_", 1)[1]: value for key, raw_value in entry.items()
            if key.startswith(EVAL_PREFIXES) and key.split("_", 1)[1] not in NOT_SCORES
            and (value := number(raw_value)) is not None}


def parse_metric(line: str) -> dict | None:
    """`{step, max_steps, progress, epoch, loss, lr, grad_norm, token_acc, speed, memory_gib, eval{}}` of one log line, or None when it logs no metrics."""
    found = METRIC_DICT.search(line)
    if not found:
        return None
    try:
        raw = ast.literal_eval(found.group(0))
    except (ValueError, SyntaxError):
        return None
    step, _, maximum = str(raw["global_step/max_steps"]).partition("/")
    if not step.isdigit():
        return None
    metric: dict = {"step": int(step)}
    if maximum.isdigit() and int(maximum):
        metric["max_steps"] = int(maximum)
        metric["progress"] = min(1.0, int(step) / int(maximum))
    for key, name in (("epoch", "epoch"), ("loss", "loss"), ("learning_rate", "lr"), ("grad_norm", "grad_norm"),
                      ("token_acc", "token_acc")):
        if (value := number(raw.get(key))) is not None:
            metric[name] = value
    # The highest memory that PyTorch has reserved so far in GiB; only logged on a GPU.
    if (memory := number(raw.get("memory(GiB)"))) is not None:
        metric["memory_gib"] = memory
    # MS-SWIFT 4.6.2 logs the seconds per iteration (`train_speed(s/it)`, the average since the start; 0 at the first
    # step); the chart shows iterations per second.
    if (seconds := number(raw.get("train_speed(s/it)"))) and seconds > 0:
        metric["speed"] = round(1 / seconds, 4)
    evaluation = evaluation_of(raw)
    if evaluation:
        metric["eval"] = evaluation
    # Lotse's own metrics (lotse_kl, lotse_predicted_kl and every other lotse_* key), unchanged (LTS-8).
    for key, value in raw.items():
        if isinstance(key, str) and key.startswith("lotse_") and (value := number(value)) is not None:
            metric[key] = value
    return metric


# The phases of a training with Lotse modules: the reference statistics first, then the training (LTS-8).
LOTSE_STATISTICS_PHASE = "Lotse: measuring the reference statistics"
LOTSE_TRAINING_PHASE = "training"


def lotse_phase(lines) -> str | None:
    """What a training with Lotse modules does now, from its log lines; None before Lotse said anything."""
    phase = None
    for line in lines:
        if parse_metric(line):
            return LOTSE_TRAINING_PHASE
        if "lotse statistics:" in line:
            phase = LOTSE_STATISTICS_PHASE
    return phase


def lotse_statistics(text: str) -> str | None:
    """'cache' when a run read the reference statistics from the cache, 'measured' when it measured them, else None."""
    if "lotse statistics: cached" in text:
        return "cache"
    return "measured" if "lotse statistics:" in text else None


# Seconds left from the newest training metric that reports the iteration duration and the step total.
def eta_from_log(text: str) -> float | None:
    for line in reversed(text.splitlines()):
        metric = parse_metric(line)
        if not metric or metric.get("speed", 0) <= 0 or not isinstance(metric.get("max_steps"), int):
            continue
        if metric["step"] >= metric["max_steps"]:
            return 0.0
        return round((metric["max_steps"] - metric["step"]) / metric["speed"], 1)
    return None


def checkpoint_summary(trainer_state: str) -> dict:
    """`{step, train_loss, epoch, lr, grad_norm, token_acc, eval, eval_step, eval_runtime, ...}` from a
    checkpoint's trainer_state.json; `eval` is the newest evaluation, and its timing is kept beside the scores."""
    state = json.loads(trainer_state)
    history = state.get("log_history", [])
    train_entries = [entry for entry in history if isinstance(entry.get("loss"), (int, float))]
    last_train = train_entries[-1] if train_entries else {}
    evaluated = [entry for entry in history if evaluation_of(entry)]
    last = evaluated[-1].get("step") if evaluated else None
    # The validation loss, EvalScope's scores and timing of one evaluation are logged as separate entries of the same step.
    evaluation, timing = {}, {}
    for entry in evaluated:
        if entry.get("step") == last:
            evaluation.update(evaluation_of(entry))
            for key in ("eval_runtime", "eval_samples_per_second", "eval_steps_per_second"):
                if (value := number(entry.get(key))) is not None:
                    timing[key] = value
    summary = {
        "step": int(state.get("global_step", 0)),
        "train_loss": last_train.get("loss") if last_train else None,
        "epoch": number(last_train.get("epoch")),
        "lr": number(last_train.get("learning_rate")),
        "grad_norm": number(last_train.get("grad_norm")),
        "token_acc": number(last_train.get("token_acc")),
        "eval": evaluation,
        "eval_step": int(last) if isinstance(last, (int, float)) and not isinstance(last, bool) else None,
        "eval_runtime": timing.get("eval_runtime"),
        "eval_samples_per_second": timing.get("eval_samples_per_second"),
        "eval_steps_per_second": timing.get("eval_steps_per_second"),
    }
    # Lotse's measured KL to the start model on the reference text, as last logged up to this checkpoint.
    measured = [value for entry in history if (value := number(entry.get("lotse_kl"))) is not None]
    if measured:
        summary["lotse_kl"] = measured[-1]
    if summary["epoch"] is None and (epoch := number(state.get("epoch"))) is not None:
        summary["epoch"] = epoch
    # T9: the trainer names its best checkpoint so far (MS-SWIFT tracks the eval loss by default) and its metric value.
    best = state.get("best_model_checkpoint")
    if isinstance(best, str) and best.rstrip("/"):
        summary["best_checkpoint"] = best.rstrip("/").rsplit("/", 1)[-1]
        summary["best_metric"] = number(state.get("best_metric"))
    return summary


def metric_label(name) -> str:
    """The readable name of the metric that chooses the best checkpoint: MS-SWIFT's `loss` is the eval loss."""
    name = name if isinstance(name, str) and name else "loss"
    return "eval " + name.removeprefix("eval_").replace("_", " ")


def seconds_per_step(text: str) -> float | None:
    """The newest average seconds per optimizer step that the training log reports, or None."""
    for line in reversed(text.splitlines()):
        metric = parse_metric(line)
        if metric and metric.get("speed", 0) > 0:
            return round(1 / metric["speed"], 4)
    return None


# The prepare job (dataprep/prepare.py) prints `{"prepare_progress": {"phase": "convert", "done": 3, "total": 9}}` per
# step. Every phase fills a share of the bar; the conversion of documents takes the longest.
PREPARE_PHASES = (("inventory", 0.0, 0.02, "Collecting files"), ("secrets", 0.02, 0.10, "Scanning for secrets"),
                  ("convert", 0.10, 0.85, "Converting documents"), ("clean", 0.85, 0.95, "Cleaning"),
                  ("write", 0.95, 1.0, "Writing the corpus"))


def parse_prepare_progress(line: str) -> dict | None:
    """`{progress, phase, label}` of one prepare progress line (progress 0..1), or None for any other line."""
    if not line.startswith('{"prepare_progress"'):
        return None
    try:
        raw = json.loads(line)["prepare_progress"]
        name, done, total = raw["phase"], number(raw.get("done")), number(raw.get("total"))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    failed = number(raw.get("failed")) or 0
    failed_percent = number(raw.get("failed_percent"))
    if failed_percent is None:
        failed_percent = round(100 * failed / done, 1) if done else 0.0
    failed_total = number(raw.get("failed_total_percent"))
    if failed_total is None:
        failed_total = round(100 * failed / total, 1) if total else 0.0
    for phase, start, end, label in PREPARE_PHASES:
        if phase == name:
            share = 1.0 if not total or total <= 0 or done is None else min(1.0, max(0.0, done / total))
            return {"progress": round(start + (end - start) * share, 4), "phase": phase, "label": label,
                    "failed": int(failed), "failed_percent": failed_percent, "failed_total_percent": failed_total}
    return None


# The download worker prints `{"download_progress": {"done": bytes, "total": bytes, "progress": 0..1}}` per update.
def parse_download_progress(line: str) -> dict | None:
    if not line.startswith('{"download_progress"'):
        return None
    try:
        raw = json.loads(line)["download_progress"]
        progress = number(raw.get("progress"))
        done, total = number(raw.get("done")), number(raw.get("total"))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if progress is None and done is not None and total:
        progress = done / total
    if progress is None:
        return None
    return {"progress": round(min(1.0, max(0.0, progress)), 4), "label": "Downloading", "done": done, "total": total}


# The generate worker prints `{"generate_progress": {"done": n, "total": total}}` while it asks the teacher model.
def parse_generate_progress(line: str) -> dict | None:
    if not line.startswith('{"generate_progress"'):
        return None
    try:
        raw = json.loads(line)["generate_progress"]
        done, total = number(raw.get("done")), number(raw.get("total"))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if done is None or not total or total <= 0:
        return None
    return {"progress": round(min(1.0, max(0.0, done / total)), 4), "phase": "generate",
            "label": "Generating messages", "done": done, "total": total}


def generate_state(lines) -> dict | None:
    for line in reversed(lines):
        if (state := parse_generate_progress(line)):
            return state
    return None


def download_state(lines) -> dict | None:
    for line in reversed(lines):
        if (state := parse_download_progress(line)):
            return state
    return None


def prepare_state(lines) -> dict | None:
    """The newest prepare progress in the log lines, or None when the job has printed none yet."""
    for line in reversed(lines):
        if (state := parse_prepare_progress(line)):
            return state
    return None
