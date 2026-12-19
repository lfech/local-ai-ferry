"""Measure an exported chat model through the running Ollama with EvalScope, offline, on one custom dataset.

Runs in the disposable worker container of `loaf research measure`: the dataset is mounted read-only, the export's own
folder at /exports is the only writable mount, and the network is the internal research-llm network on which Ollama
answers as ollama-offline. The result is written as /exports/measure-<UTC time>/measurement.json next to EvalScope's
own report; a failed run leaves nothing behind.

usage: measure.py DATASET [--type general_qa|general_mcq] [--limit N]
"""

import argparse
from datetime import datetime, timezone
from importlib.metadata import version
import json
from pathlib import Path
import shutil
import sys
import tempfile

from swift_common import EXPORTS, fail, read_json, sha256, write_json

API_URL = "http://ollama-offline:11434/v1"
# EvalScope's names of the two custom dataset formats; each keeps its default metrics (BLEU and Rouge, or accuracy).
TYPES = ("general_qa", "general_mcq")


# The fields a record of a format needs, as groups of which one name must be present. EvalScope's general_qa reads
# the prompt from question, query or messages and the expected answer from answer or response. Chat messages that
# hold the answer only inside messages give an empty target, which always scores 0, so a target is required.
REQUIRED = {"general_qa": (("question", "query", "messages"), ("answer", "response")),
            "general_mcq": (("question",), ("A",), ("B",), ("answer",))}


def dataset_type(path, requested):
    """general_mcq for records with the choices A and B and an answer, else general_qa; --type overrides.

    Every record must carry the fields of that format; the first one that does not is named.
    """
    records = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                record = None
            if not isinstance(record, dict):
                fail(f"{path.name} line {number} is not a JSON object")
            records.append((number, record))
    if not records:
        fail(f"{path.name} holds no JSON lines of records")
    kind = requested or ("general_mcq" if {"A", "B", "answer"} <= records[0][1].keys() else "general_qa")
    for number, record in records:
        missing = [" or ".join(names) for names in REQUIRED[kind] if not any(name in record for name in names)]
        if missing:
            fail(f"{path.name} line {number} lacks {', '.join(missing)} of the {kind} format "
                 f"(chat messages without a separate answer or response are training data, not a measurement "
                 f"dataset)")
    return kind


# EXP-7, EXP-8
def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--type", choices=TYPES)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        fail("--limit must be a positive number")
    if not args.dataset.is_file() or args.dataset.suffix != ".jsonl":
        fail(f"{args.dataset} is not a .jsonl dataset file")
    manifest = read_json(EXPORTS / "export-manifest.json")
    record = read_json(EXPORTS / "chat-import.json")
    if record["gguf_sha256"] != manifest["gguf"]["sha256"]:
        fail("chat-import.json and export-manifest.json name different GGUF files")
    kind = dataset_type(args.dataset, args.type)

    from evalscope import TaskConfig, run_task

    now = datetime.now(timezone.utc)
    folder = f"measure-{now:%Y%m%dT%H%M%SZ}"
    with tempfile.TemporaryDirectory() as work:
        reports = run_task(TaskConfig(
            model=record["chat"], api_url=API_URL, api_key="EMPTY", eval_type="openai_api", datasets=[kind],
            dataset_args={kind: {"local_path": str(args.dataset)}}, limit=args.limit, work_dir=work, no_timestamp=True,
            eval_batch_size=1, generation_config={"max_tokens": 512, "temperature": 0.0}))
        if not reports:
            fail("EvalScope returned no report; see its log above")
        report = reports.get(kind) or next(iter(reports.values()))
        measurement = {
            "measured": now.isoformat(timespec="seconds"), "chat": record["chat"], "gguf_sha256": record["gguf_sha256"],
            "dataset": {"name": args.dataset.name, "sha256": sha256(args.dataset), "type": kind},
            "limit": args.limit, "samples": report.num, "score": report.score,
            "scores": {metric.name: metric.score for metric in report.metrics},
            "evalscope": version("evalscope"), "ms-swift": version("ms-swift")}
        write_json(Path(work) / "measurement.json", measurement)
        shutil.copytree(work, EXPORTS / folder)
    print(json.dumps({"folder": folder, "score": measurement["score"]}))


if __name__ == "__main__":
    sys.exit(main())
