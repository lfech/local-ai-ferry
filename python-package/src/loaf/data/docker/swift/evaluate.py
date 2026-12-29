"""Evaluate a checkpoint or research model and optionally a base research model against a dataset.

Runs in the disposable Luntu evaluation worker on research-llm. /eval holds dataset.jsonl and receives result.json.
Several datasets are one dataset.jsonl with a parts.json that names them and their numbers of rows in order; each is then
scored by itself, and the score of a model is their mean, weighted by their samples (text: by their tokens).
QA mode exports each selected model to GGUF in a temporary folder, evaluates it through the running Ollama with
EvalScope and deletes the temporary Ollama model again. Text mode computes token loss and perplexity directly with the
image's torch, transformers and peft, without Ollama.
"""

from datetime import datetime, timezone
import gc
import hashlib
import json
import math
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
MAX_LENGTH = 2048


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def normalize_request(spec) -> dict:
    """Normalize old checkpoint requests and new checkpoint/model and qa/text requests."""
    if not isinstance(spec, dict):
        raise ValueError("the evaluation request must be a JSON object")
    target_kind = spec.get("target_kind")
    if target_kind is None:
        target_kind = "checkpoint"
    if target_kind not in ("checkpoint", "model"):
        raise ValueError("target_kind must be checkpoint or model")
    mode = spec.get("mode")
    if mode is None:
        mode = "qa"
    if mode not in ("qa", "text"):
        raise ValueError("mode must be qa or text")
    target_label = "model" if target_kind == "model" else "checkpoint"
    checkpoint = spec.get("checkpoint") if target_kind == "checkpoint" else None
    model = spec.get("model") if target_kind == "model" else None
    target = model if target_kind == "model" else checkpoint
    base_model = spec.get("base_model")
    for name, value in (("checkpoint", checkpoint), ("model", model), ("base_model", base_model)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{name} must be a string or null")
    requested = spec.get("models")
    if requested is None:
        requested = [target_label]
    if (not isinstance(requested, list) or not requested
            or any(item not in (target_label, "base") for item in requested)):
        raise ValueError(f"models must list {target_label}, base or both")
    wanted = [label for label in (target_label, "base")
              if label in requested and (target if label == target_label else base_model)]
    limit = spec.get("limit")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
        limit = None
    return {
        "id": spec.get("id") or "job", "target_kind": target_kind, "target_label": target_label,
        "target": target, "checkpoint": checkpoint, "model": model, "base_model": base_model,
        "models": wanted, "mode": mode, "limit": limit, "dataset_name": spec.get("dataset_name"),
    }


def checkpoint_folder(relative: str) -> Path:
    """Return the checkpoint folder below /ui; a path that leaves /ui (also through a link) is refused."""
    if not isinstance(relative, str):
        raise ValueError(f"the checkpoint {relative!r} must be a path below ui/ without '..'")
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError(f"the checkpoint {relative!r} must be a path below ui/ without '..'")
    folder = (UI / path).resolve()
    if not folder.is_relative_to(UI.resolve()) or not folder.is_dir():
        raise ValueError(f"{UI / path} is not a checkpoint folder below ui/")
    return folder


def research_model_folder(path_text: str | None) -> Path:
    """Return a research model folder below /models, matching export.py's allowed /models [/hub] paths."""
    if not isinstance(path_text, str) or not path_text.startswith("/models/"):
        raise ValueError(f"the research model {path_text!r} must be below /models")
    relative = path_text[len("/models/"):]
    if not relative or ("/" in relative and not relative.startswith("hub/")) or ".." in relative.split("/"):
        raise ValueError(f"the research model {path_text!r} must be /models/NAME or /models/hub/NAME")
    folder = (MODELS / relative).resolve()
    if not folder.is_relative_to(MODELS.resolve()) or not folder.is_dir():
        raise ValueError(f"{MODELS / relative} is not a research model folder below /models")
    return folder


def load_text_rows(path: Path, limit) -> list[str]:
    """Read the first `limit` non-empty text rows of a PT JSONL dataset."""
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            record = None
        if not isinstance(record, dict) or not isinstance(record.get("text"), str):
            raise ValueError(f"{path.name} line {number} is not a JSON object with a text string")
        rows.append(record["text"])
        if limit is not None and len(rows) >= limit:
            break
    if not rows:
        raise ValueError(f"{path.name} holds no text rows")
    return rows


def load_parts(path: Path, dataset: Path) -> list[dict] | None:
    """`[{name, lines}]` of an evaluation on several datasets, or None for a single one."""
    if not path.is_file():
        return None
    lines = [line for line in dataset.read_text(encoding="utf-8").split("\n") if line.strip()]
    parts, start = [], 0
    for part in read_json(path):
        parts.append({"name": part["name"], "lines": lines[start:start + part["rows"]]})
        start += part["rows"]
    if start != len(lines) or not all(part["lines"] for part in parts):
        raise ValueError(f"{path.name} does not match the rows of {dataset.name}")
    return parts


def combine(parts: list[dict], weight: str) -> dict:
    """The result of a model on several datasets: the means of the metrics that all of them have, weighted by `weight`.
    Without a score on every dataset there is no overall score, for it would be one of other questions."""
    failed = [part for part in parts if not part["ok"]]
    if failed:
        return {"ok": False, "parts": parts,
                "error": f"{len(failed)} of {len(parts)} datasets failed, {failed[0]['name']}: {failed[0]['error']}"[:400]}
    total = sum(part[weight] for part in parts)

    def mean(value):
        return sum(value(part) * part[weight] for part in parts) / total
    names = [name for name in parts[0]["scores"]
             if all(isinstance(part["scores"].get(name), (int, float)) for part in parts)]
    return {"ok": True, "score": mean(lambda part: part["score"]),
            "scores": {name: mean(lambda part, name=name: part["scores"][name]) for name in names},
            "samples": sum(part["samples"] for part in parts), "parts": parts}


def run_export(kind: str, source: str, work: Path) -> Path:
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    args = ([str(source), "--quantization", "Q8_0"] if kind == "checkpoint"
            else ["--model", str(source), "--quantization", "Q8_0"])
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


def score_answers(model: str, dataset: Path, kind_type: str, limit) -> dict:
    """Score a model that Ollama serves on one dataset with EvalScope."""
    from evalscope import TaskConfig, run_task

    with tempfile.TemporaryDirectory() as folder:
        reports = run_task(TaskConfig(
            model=model, api_url=API_URL, api_key="EMPTY", eval_type="openai_api", datasets=[kind_type],
            dataset_args={kind_type: {"local_path": str(dataset)}}, limit=limit, work_dir=folder,
            no_timestamp=True, eval_batch_size=1,
            generation_config={"max_tokens": 512, "temperature": 0.0}))
        if not reports:
            raise RuntimeError("EvalScope returned no report")
        report = reports.get(kind_type) or next(iter(reports.values()))
        return {"ok": True, "score": report.score, "scores": {metric.name: metric.score for metric in report.metrics},
                "samples": report.num}


def score_parts(model: str, parts: list[dict], kind_type: str, limit) -> dict:
    """Score a served model on each of several datasets; one that fails does not stop the others."""
    results = []
    with tempfile.TemporaryDirectory() as folder:
        for number, part in enumerate(parts, 1):
            # Each dataset lies in a folder of its own, so no cache or report of EvalScope is taken for another one.
            path = Path(folder) / str(number) / "dataset.jsonl"
            path.parent.mkdir()
            path.write_text("\n".join(part["lines"]) + "\n", encoding="utf-8")
            print(f"Dataset {number} of {len(parts)}: {part['name']}", flush=True)
            try:
                results.append({"name": part["name"], **score_answers(model, path, kind_type, limit)})
            except Exception as exc:
                results.append({"name": part["name"], "ok": False, "error": str(exc)[:200] or type(exc).__name__})
    return combine(results, "samples")


def evaluate_model(kind: str, source: str, job_id: str, dataset: Path, kind_type: str, limit, parts=None) -> dict:
    # The scripts in this image are importable modules for the worker's own process.
    if str(SWIFT) not in sys.path:
        sys.path.insert(0, str(SWIFT))
    from register import Ollama

    work = Path(tempfile.mkdtemp(prefix=f"loaf-eval-{kind}-", dir="/tmp"))
    temp_name = f"loaf-eval-{job_id}-{kind}:latest"
    ollama = Ollama(OLLAMA_URL)
    try:
        gguf = run_export(kind, source, work)
        manifest = read_json(work / "export-manifest.json")
        cost = manifest["gguf"]
        if not ollama.blob_exists(cost["sha256"]):
            ollama.upload(cost["sha256"], gguf, cost["size"])
        ollama.create(temp_name, cost["sha256"])
        live = ollama.tags()
        if temp_name not in live:
            raise RuntimeError(f"Ollama does not list {temp_name} after create")
        result = (score_parts(temp_name, parts, kind_type, limit) if parts
                  else score_answers(temp_name, dataset, kind_type, limit))
        return {**result, "ollama_digest": live.get(temp_name), "gguf_sha256": cost["sha256"]}
    except Exception as exc:  # each model records its own failure; the other can still succeed
        return {"ok": False, "error": str(exc)[:400]}
    finally:
        try:
            if temp_name in ollama.tags():
                ollama.delete(temp_name)
        except Exception:
            pass
        shutil.rmtree(work, ignore_errors=True)


def load_tokenizer(folders):
    from transformers import AutoTokenizer

    error = None
    seen = set()
    for folder in folders:
        if folder is None:
            continue
        folder = Path(folder)
        if str(folder) in seen:
            continue
        seen.add(str(folder))
        try:
            return AutoTokenizer.from_pretrained(str(folder), local_files_only=True, trust_remote_code=True)
        except Exception as exc:
            error = exc
    raise error or RuntimeError("no tokenizer folder")


def token_loss(model, tokenizer, rows, device) -> tuple[float, float, int]:
    import torch

    total_loss = 0.0
    total_tokens = 0
    with torch.inference_mode():
        for text in rows:
            encoded = tokenizer(text, truncation=True, max_length=MAX_LENGTH, return_tensors="pt",
                                add_special_tokens=True)
            input_ids = encoded["input_ids"].to(device)
            if input_ids.numel() == 0:
                continue
            mask = encoded.get("attention_mask")
            valid = int(mask.sum().item()) if mask is not None else int(input_ids.numel())
            if valid <= 0:
                continue
            arguments = {"input_ids": input_ids, "labels": input_ids.clone()}
            if mask is not None:
                arguments["attention_mask"] = mask.to(device)
            loss = model(**arguments).loss
            total_loss += float(loss.detach().float().item()) * valid
            total_tokens += valid
    if total_tokens == 0:
        raise RuntimeError("the text dataset holds no tokens to evaluate")
    average = total_loss / total_tokens
    if not math.isfinite(average):
        raise RuntimeError("the text evaluation produced a non-finite loss")
    return average, math.exp(min(average, 700.0)), total_tokens


def evaluate_text_model(label: str, source: str, target_kind: str, base_model: str | None, rows,
                        parts=None) -> dict:
    model = None
    tokenizer = None
    torch = None
    try:
        import torch as torch_module

        torch = torch_module
        from transformers import AutoModelForCausalLM

        base_folder: Path | None = None
        adapter_folder = None
        tokenizer_folders: list[Path | None]
        if label == "base":
            model_folder = research_model_folder(base_model)
            tokenizer_folders = [model_folder]
        elif target_kind == "model":
            model_folder = research_model_folder(source)
            if base_model:
                try:
                    base_folder = research_model_folder(base_model)
                except ValueError:
                    base_folder = None
            tokenizer_folders = [model_folder, base_folder]
        else:
            checkpoint_dir = checkpoint_folder(source)
            arguments = None
            args_file = checkpoint_dir / "args.json"
            if args_file.is_file():
                arguments = json.loads(args_file.read_text(encoding="utf-8"))
            if (checkpoint_dir / "adapter_config.json").is_file():
                if not isinstance(arguments, dict):
                    raise RuntimeError(f"{checkpoint_dir} has adapter_config.json but no args.json with its base model")
                base_folder = research_model_folder(arguments.get("model"))
                model_folder = base_folder
                adapter_folder = checkpoint_dir
            else:
                model_folder = checkpoint_dir
                if isinstance(arguments, dict) and isinstance(arguments.get("model"), str):
                    try:
                        base_folder = research_model_folder(arguments["model"])
                    except ValueError:
                        base_folder = None
            tokenizer_folders = [checkpoint_dir, base_folder]

        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        if device.type == "cuda":
            dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        else:
            dtype = torch.float32
        model = AutoModelForCausalLM.from_pretrained(
            str(model_folder), torch_dtype=dtype, local_files_only=True, trust_remote_code=True,
            low_cpu_mem_usage=True)
        if adapter_folder is not None:
            from peft import PeftModel
            try:
                model = PeftModel.from_pretrained(model, str(adapter_folder), local_files_only=True)
            except TypeError:
                model = PeftModel.from_pretrained(model, str(adapter_folder))
        model.to(device)
        model.eval()
        tokenizer = load_tokenizer(tokenizer_folders)

        def score(texts) -> dict:
            loss, perplexity, tokens = token_loss(model, tokenizer, texts, device)
            return {"ok": True, "score": loss, "scores": {"loss": loss, "perplexity": perplexity},
                    "samples": len(texts), "tokens": tokens}
        if not parts:
            return score(rows)
        result = combine([{"name": part["name"], **score(part["texts"])} for part in parts], "tokens")
        # The perplexity of all texts is that of their mean loss, not the mean of their perplexities.
        result["scores"]["perplexity"] = math.exp(min(result["score"], 700.0))
        return result
    except Exception as exc:  # each model records its own failure; the other can still succeed
        return {"ok": False, "error": str(exc)[:400]}
    finally:
        model = None
        tokenizer = None
        gc.collect()
        if torch is not None:
            try:
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass


def main():
    try:
        spec = json.loads(os.environ.get("LOAF_EVALUATE_JOB") or "{}")
        job = normalize_request(spec)
    except (ValueError, json.JSONDecodeError) as exc:
        fail(str(exc))
    dataset = EVAL / "dataset.jsonl"
    if not dataset.is_file():
        fail(f"{dataset} is missing")
    sys.path.insert(0, str(SWIFT))
    mode = job["mode"]
    rows = None
    try:
        parts = load_parts(EVAL / "parts.json", dataset)
    except (ValueError, KeyError, TypeError) as exc:
        fail(str(exc))
    if mode == "text":
        try:
            rows = load_text_rows(dataset, job["limit"])
            for part in parts or []:
                part["texts"] = [json.loads(line)["text"] for line in part["lines"][:job["limit"]]]
        except (ValueError, KeyError, TypeError) as exc:
            fail(str(exc))
        kind_type = "text"
        for name in ("HF_HUB_OFFLINE", "HF_DATASETS_OFFLINE", "TRANSFORMERS_OFFLINE"):
            os.environ.setdefault(name, "1")
    else:
        import measure
        kind_type, _ = measure.dataset_type(dataset, None)
    if not job["models"]:
        fail("no model to evaluate")
    models = {}
    for label in job["models"]:
        source = job["target"] if label == job["target_label"] else job["base_model"]
        if mode == "text":
            models[label] = evaluate_text_model(label, source, job["target_kind"], job["base_model"], rows, parts)
        else:
            models[label] = evaluate_model(label, source, job["id"], dataset, kind_type, job["limit"], parts)
    cp, base = models.get(job["target_label"]), models.get("base")
    difference = None
    if cp and base and cp.get("ok") and base.get("ok"):
        difference = cp["score"] - base["score"]
    result = {"evaluated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "checkpoint": job["checkpoint"], "base_model": job["base_model"],
              "target_kind": job["target_kind"], "target": job["target"], "model": job["model"],
              "mode": mode, "metric": "loss" if mode == "text" else "score",
              "dataset": {"name": job.get("dataset_name") or dataset.name, "sha256": sha256(dataset),
                          "type": kind_type, "limit": job["limit"],
                          **({"parts": [{"name": part["name"], "rows": len(part["lines"])} for part in parts]}
                             if parts else {})},
              "models": models, "difference": difference}
    write_json(EVAL / "result.json", result)
    if not any(item.get("ok") for item in models.values()):
        errors = "; ".join(item.get("error", "failed") for item in models.values())
        fail(errors[:500])
    print(json.dumps({"result": "result.json", "models": {k: v.get("score") for k, v in models.items()}}))


if __name__ == "__main__":
    main()
