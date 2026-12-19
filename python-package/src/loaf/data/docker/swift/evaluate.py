"""Evaluate a checkpoint and its base research model against a dataset through the running Ollama with EvalScope.

Runs in the disposable Luntu evaluation worker on research-llm. /eval holds dataset.jsonl and receives result.json;
the conversion workers write their GGUF into /eval/work-* and the temporary Ollama models are deleted again.
"""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from swift_common import MODELS, UI, fail, read_json

API_URL = "http://ollama-offline:11434/v1"
OLLAMA_URL = os.environ.get("LOAF_OLLAMA_URL") or "http://ollama-offline:11434"
EVAL = Path("/eval")
SWIFT = Path("/opt/loaf-swift")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def run_export(kind: str, checkpoint: str | None, base_model: str | None, work: Path) -> Path:
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    args = ([str(checkpoint), "--quantization", "Q8_0"] if kind == "checkpoint"
            else ["--model", str(base_model), "--quantization", "Q8_0"])
    env = dict(os.environ)
    env["LOAF_EXPORTS_DIR"] = str(work)
    done = subprocess.run([sys.executable, str(SWIFT / "export.py"), *args], env=env, capture_output=True, text=True)
    if done.returncode:
        tail = "\n".join((done.stdout + done.stderr).splitlines()[-6:])
        raise RuntimeError(tail or f"the {kind} export failed")
    manifest = read_json(work / "export-manifest.json")
    gguf = work / manifest["gguf"]["file"]
    if not gguf.is_file() or gguf.stat().st_size != manifest["gguf"].get("size") or sha256(gguf) != manifest["gguf"].get("sha256"):
        raise RuntimeError(f"the {kind} export wrote no matching GGUF")
    return gguf


def evaluate_model(kind: str, checkpoint: str | None, base_model: str | None, job_id: str, dataset: Path,
                   kind_type: str, limit) -> dict:
    # The scripts in this image are importable modules for the worker's own process.
    if str(SWIFT) not in sys.path:
        sys.path.insert(0, str(SWIFT))
    from register import Ollama
    from evalscope import TaskConfig, run_task

    work = EVAL / f"work-{kind}"
    temp_name = f"loaf-eval-{job_id}-{kind}:latest"
    ollama = Ollama(OLLAMA_URL)
    try:
        gguf = run_export(kind, checkpoint, base_model, work)
        manifest = read_json(work / "export-manifest.json")
        cost = manifest["gguf"]
        if not ollama.blob_exists(cost["sha256"]):
            ollama.upload(cost["sha256"], gguf, cost["size"])
        ollama.create(temp_name, cost["sha256"])
        live = ollama.tags()
        if temp_name not in live:
            raise RuntimeError(f"Ollama does not list {temp_name} after create")
        with tempfile.TemporaryDirectory() as folder:
            reports = run_task(TaskConfig(
                model=temp_name, api_url=API_URL, api_key="EMPTY", eval_type="openai_api", datasets=[kind_type],
                dataset_args={kind_type: {"local_path": str(dataset)}}, limit=limit, work_dir=folder,
                no_timestamp=True, eval_batch_size=1,
                generation_config={"max_tokens": 512, "temperature": 0.0}))
            if not reports:
                raise RuntimeError("EvalScope returned no report")
            report = reports.get(kind_type) or next(iter(reports.values()))
            return {"ok": True, "score": report.score,
                    "scores": {metric.name: metric.score for metric in report.metrics},
                    "samples": report.num, "ollama_digest": live.get(temp_name), "gguf_sha256": cost["sha256"]}
    except Exception as exc:  # each model records its own failure; the other can still succeed
        return {"ok": False, "error": str(exc)[:400]}
    finally:
        try:
            if temp_name in ollama.tags():
                ollama.delete(temp_name)
        except Exception:
            pass
        shutil.rmtree(work, ignore_errors=True)


def main():
    spec = json.loads(os.environ.get("LOAF_EVALUATE_JOB") or "{}")
    dataset = EVAL / "dataset.jsonl"
    if not dataset.is_file():
        fail(f"{dataset} is missing")
    sys.path.insert(0, str(SWIFT))
    import measure
    kind_type = measure.dataset_type(dataset, None)
    limit = spec.get("limit") if isinstance(spec.get("limit"), int) and spec.get("limit", 0) > 0 else None
    checkpoint, base_model = spec.get("checkpoint"), spec.get("base_model")
    wanted = [kind for kind in ("checkpoint", "base") if kind in (spec.get("models") or ["checkpoint"])
              and (kind == "checkpoint" and checkpoint or kind == "base" and base_model)]
    if not wanted:
        fail("no model to evaluate")
    models = {}
    for kind in wanted:
        models[kind] = evaluate_model(kind, checkpoint, base_model, spec.get("id", "job"), dataset, kind_type, limit)
    cp, base = models.get("checkpoint"), models.get("base")
    difference = None
    if cp and base and cp.get("ok") and base.get("ok"):
        difference = cp["score"] - base["score"]
    result = {"evaluated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "checkpoint": checkpoint, "base_model": base_model,
              "dataset": {"name": spec.get("dataset_name") or dataset.name, "sha256": sha256(dataset),
                          "type": kind_type, "limit": limit},
              "models": models, "difference": difference}
    write_json(EVAL / "result.json", result)
    if not any(item.get("ok") for item in models.values()):
        errors = "; ".join(item.get("error", "failed") for item in models.values())
        fail(errors[:500])
    print(json.dumps({"result": "result.json", "models": {k: v.get("score") for k, v in models.items()}}))


if __name__ == "__main__":
    main()
