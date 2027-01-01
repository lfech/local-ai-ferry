"""Print the outcome and the result checkpoint of one finished training run, read-only from its folder at /run (T8).

`{"missing", "exit_code", "checkpoints": [{name, step, resumable}], "best", "last", "lotse", "metric", "value"}`. The exit code
comes from the worker's manifest.json (None without one). `best` is the checkpoint that the trainer's state names as the best
(`best_model_checkpoint`, tracked by MS-SWIFT whenever the run evaluates), when that checkpoint still exists; `last` is
the newest one; `lotse` is the newest checkpoint that a Lotse module changed after training (a lotse.json naming at
least one module), which counts as the run's result before the best and the last one (rule 11). A checkpoint is resumable when it holds the optimizer, scheduler and trainer state. `missing` names the
models and datasets of LOAF_LUNTU_INPUTS (name: path) that no longer exist.
"""

import json
import os
import re

RUN = "/run"
CHECKPOINT = re.compile(r"checkpoint-(\d+)")
RESUME_FILES = ("optimizer.pt", "scheduler.pt", "trainer_state.json")


def read_json(path):
    try:
        with open(path, encoding="utf-8") as stream:
            value = json.load(stream)
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def changed_by_lotse(path):
    """Whether a Lotse module changed the checkpoint at `path` after training: its lotse.json names a module."""
    changes = (read_json(f"{path}/lotse.json") or {}).get("changes")
    return isinstance(changes, list) and any(isinstance(change, dict) and change.get("module") for change in changes)


def main():
    manifest = read_json(f"{RUN}/manifest.json") or {}
    code = manifest.get("exit_code")
    found = []
    for name in os.listdir(RUN) if os.path.isdir(RUN) else []:
        path = f"{RUN}/{name}"
        match = CHECKPOINT.fullmatch(name)
        if match and os.path.isdir(path) and not os.path.islink(path):
            found.append({"name": name, "step": int(match.group(1)),
                          "resumable": all(os.path.isfile(f"{path}/{item}") for item in RESUME_FILES)})
    found.sort(key=lambda item: item["step"])
    last = found[-1]["name"] if found else None
    best = metric = value = None
    changed = [item["name"] for item in found if changed_by_lotse(f"{RUN}/{item['name']}")]
    if last:
        state = read_json(f"{RUN}/{last}/trainer_state.json") or {}
        named = state.get("best_model_checkpoint")
        if isinstance(named, str) and os.path.basename(named.rstrip("/")) in {item["name"] for item in found}:
            best = os.path.basename(named.rstrip("/"))
            value = state.get("best_metric")
            metric = (read_json(f"{RUN}/{last}/args.json") or {}).get("metric_for_best_model") or "loss"
    inputs = json.loads(os.environ.get("LOAF_LUNTU_INPUTS") or "{}")
    print(json.dumps({"missing": [name for name, path in inputs.items() if not os.path.exists(path)],
                      "exit_code": code if isinstance(code, int) and not isinstance(code, bool) else None,
                      "checkpoints": found, "best": best, "last": last,
                      "lotse": changed[-1] if changed else None,
                      "metric": metric if best else None,
                      "value": value if isinstance(value, (int, float)) and not isinstance(value, bool) else None}))


if __name__ == "__main__":
    main()
