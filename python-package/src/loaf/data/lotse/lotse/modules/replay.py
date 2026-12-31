"""M20 replay: mix rows of general reference text into the training data (continued pre-training with replay,
Ibrahim et al., arXiv 2403.08763), the plain baseline against which every forgetting module is measured."""

import json
import os

ID = "replay"


def prepare(step):
    """Writes `share` × (the training rows) rows of the `fit` part of the reference text to the work folder and adds
    them to MS-SWIFT's datasets. The evaluation measures forgetting on the `test` part, which replay never sees."""
    from .. import data
    from ..config import ConfigError
    reference = (step.plan.get("reference") or {}).get("dataset")
    if not reference:
        raise ConfigError(["replay mixes in reference text: set reference.dataset"])
    settings = step.plan["modules"][ID]
    paths = data.swift_datasets(step.arguments)
    if not paths:
        raise ConfigError(["replay needs local JSONL training datasets to size the replay share"])
    rows = sum(count_rows(path) for path in paths)
    wanted = max(1, round(settings["share"] * rows))
    texts = data.read_reference(reference, "fit", limit=wanted, seed=int(step.arguments.get("seed") or 42))
    if not texts:
        raise ConfigError(["replay found no rows in the fit part of the reference text"])
    path = os.path.join(step.work, "replay.jsonl")
    with open(path, "w", encoding="utf-8") as stream:
        for text in texts:
            stream.write(json.dumps({"text": text}, ensure_ascii=False) + "\n")
    datasets = step.arguments.get("dataset") or []
    datasets = datasets if isinstance(datasets, list) else [datasets]
    step.set("dataset", [*datasets, path])
    step.plan["replay_file"] = path
    step.log(f"lotse replay: {len(texts)} reference rows added to {rows} training rows "
             f"(share {settings['share']:g})")


def count_rows(path: str) -> int:
    """The rows that MS-SWIFT takes from one dataset argument: a `#N` suffix, else the file's non-empty lines."""
    from .. import data
    suffix = data.SAMPLE_SUFFIX.search(path)
    if suffix:
        return int(suffix.group()[1:])
    with open(path, encoding="utf-8") as stream:
        return sum(1 for line in stream if line.strip())
