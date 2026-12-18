"""Metrics in MS-SWIFT's training log: the dicts that its logger prints, one per logging step and evaluation."""

import ast
import json
import re

# MS-SWIFT prints `{'loss': '11.93', ..., 'global_step/max_steps': '1/8', ...}`, with every value as a string, and a
# progress bar may precede it on the same line.
METRIC_DICT = re.compile(r"\{[^{}]*'global_step/max_steps'[^{}]*\}")


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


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
    evaluation = {key[5:]: value for key, raw_value in raw.items()
                  if key.startswith("eval_") and (value := number(raw_value)) is not None}
    if evaluation:
        metric["eval"] = evaluation
    return metric


def checkpoint_summary(trainer_state: str) -> dict:
    """`{step, train_loss, eval}` from the text of a checkpoint's trainer_state.json."""
    state = json.loads(trainer_state)
    history = state.get("log_history", [])
    train = [entry["loss"] for entry in history if isinstance(entry.get("loss"), (int, float))]
    evaluations = [{key[5:]: value for key, value in entry.items() if key.startswith("eval_")
                    and isinstance(value, (int, float))} for entry in history if "eval_loss" in entry]
    return {"step": int(state.get("global_step", 0)), "train_loss": train[-1] if train else None,
            "eval": evaluations[-1] if evaluations else None}
