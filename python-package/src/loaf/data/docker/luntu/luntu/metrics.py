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
    """`{step, max_steps, progress, epoch, loss, lr, eval{}}` of one log line, or None when it logs no metrics."""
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
    metric = {"step": int(step)}
    if maximum.isdigit() and int(maximum):
        metric["max_steps"] = int(maximum)
        metric["progress"] = min(1.0, int(step) / int(maximum))
    for key, name in (("epoch", "epoch"), ("loss", "loss"), ("learning_rate", "lr")):
        if (value := number(raw.get(key))) is not None:
            metric[name] = value
    # The highest memory that PyTorch has reserved so far in GiB; only logged on a GPU.
    if (memory := number(raw.get("memory(GiB)"))) is not None:
        metric["memory_gib"] = memory
    evaluation = evaluation_of(raw)
    if evaluation:
        metric["eval"] = evaluation
    return metric


def checkpoint_summary(trainer_state: str) -> dict:
    """`{step, train_loss, eval}` from the text of a checkpoint's trainer_state.json; `eval` is the newest evaluation."""
    state = json.loads(trainer_state)
    history = state.get("log_history", [])
    train = [entry["loss"] for entry in history if isinstance(entry.get("loss"), (int, float))]
    evaluated = [entry for entry in history if evaluation_of(entry)]
    last = evaluated[-1].get("step") if evaluated else None
    # The validation loss and EvalScope's scores of one evaluation are logged as separate entries of the same step.
    evaluation = {}
    for entry in evaluated:
        if entry.get("step") == last:
            evaluation.update(evaluation_of(entry))
    return {"step": int(state.get("global_step", 0)), "train_loss": train[-1] if train else None,
            "eval": evaluation}
