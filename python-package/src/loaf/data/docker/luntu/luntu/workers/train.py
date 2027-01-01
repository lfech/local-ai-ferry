"""Run `swift pt|sft|rlhf` for one Luntu job: copy its output to /out/train.log and write /out/manifest.json afterwards.

A job with Lotse modules runs `python -m lotse train COMMAND --config FILE -- ARGUMENTS` instead, with the same MS-SWIFT
arguments (LTS-1); Lotse comes from the training volume's copy, which the worker mounts read-only at /opt/lotse.

Input: the JSON in LOAF_LUNTU_JOB. The arguments are a vector for Popen, never a shell command.
"""

import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from importlib.metadata import PackageNotFoundError, version

OUT = "/out"
EVAL_FOLDER = "/tmp/loaf-eval"
GUARD_FOLDER = "/tmp/loaf-guard"
SITE_GUARD = """import json, os
raw = os.environ.get("LOAF_GPU_MEMORY_LIMITS")
if raw:
    try:
        limits = json.loads(raw)
        if isinstance(limits, list) and limits:
            import torch
            if torch.cuda.is_available():
                rank = os.environ.get("LOCAL_RANK")
                index = int(rank) if rank is not None else 0
                if 0 <= index < len(limits):
                    torch.cuda.set_device(index)
                    fraction = limits[index]
                    if isinstance(fraction, (int, float)) and 0 < fraction <= 1:
                        torch.cuda.set_per_process_memory_fraction(float(fraction), index)
    except Exception:
        pass
"""
SAMPLE_SUFFIX = re.compile(r"#\d+$")
METRIC_DICT = re.compile(r"\{[^{}]*'global_step/max_steps'[^{}]*\}")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def clean(segment):
    """The line without progress-bar noise: a metric dict alone, nothing for a bare progress bar."""
    found = METRIC_DICT.search(segment)
    if found:
        return found.group(0)
    if re.search(r"\d+%\|[^|]*\|", segment):
        return None
    return segment.rstrip()


def digest_of(path):
    try:
        return sha256(path)
    except OSError:
        return None


def eval_row(row):
    """`{query, response}` of a validation row (messages or query and response), or None when it has no answer."""
    messages = row.get("messages") or row.get("conversations")
    if messages:
        pairs = [(m.get("role") or m.get("from"), m.get("content") or m.get("value")) for m in messages]
        answers = [text for role, text in pairs if role in ("assistant", "gpt", "bot") and isinstance(text, str)]
        questions = [text for role, text in pairs if role in ("user", "human") and isinstance(text, str)]
        return {"query": questions[-1], "response": answers[-1]} if answers and questions else None
    query = next((row[key] for key in ("query", "prompt", "input", "instruction", "question", "problem") if key in row), None)
    response = next((row[key] for key in ("response", "answer", "output", "solution", "completion") if key in row), None)
    return {"query": query, "response": response} if isinstance(query, str) and isinstance(response, str) else None


def prepare_evaluation(job):
    """Write the job's validation files as the query and response rows that EvalScope's custom QA dataset reads."""
    if not job["evaluation"]:
        return
    os.makedirs(EVAL_FOLDER, exist_ok=True)
    count = 0
    with open(f"{EVAL_FOLDER}/val.jsonl", "w", encoding="utf-8") as target:
        for path in job["evaluation"]:
            with open(SAMPLE_SUFFIX.sub("", path), encoding="utf-8") as source:
                for line in source:
                    row = eval_row(json.loads(line)) if line.strip() else None
                    if row:
                        target.write(json.dumps(row, ensure_ascii=False) + "\n")
                        count += 1
    if not count:
        sys.exit("error: the validation file has no rows with a question and an answer for the evaluation")


def read_json(path):
    try:
        with open(path, encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return None


def command_line(job):
    """The program of the job: MS-SWIFT itself, or Lotse around it with the unchanged MS-SWIFT arguments, with
    `--backend` for any other training backend than MS-SWIFT."""
    lotse = job.get("lotse")
    if lotse:
        backend = lotse.get("backend") or "swift"
        return [sys.executable, "-m", "lotse", "train", job["command"], "--config", lotse["config_path"],
                *(["--backend", backend] if backend != "swift" else []), "--", *job["argv"]]
    return ["swift", job["command"], *job["argv"]]


def write_lotse_config(job):
    lotse = job.get("lotse")
    if lotse:
        with open(lotse["config_path"], "w", encoding="utf-8") as stream:
            json.dump(lotse["config"], stream, indent=2, sort_keys=True)


# LTS-4
def lotse_record(job):
    """What the run manifest records of the job's Lotse modules: the block, the release by version and SHA-256, the
    reference text by id, name and SHA-256, the SHA-256 of every plugin file that the run used (from Lotse's plan), and
    the training backend always by name, with the engine build's SHA-256 for the Lotse engine."""
    lotse = job.get("lotse")
    if not lotse:
        return None
    release = read_json(lotse["release_file"]) or {}
    plan = read_json(f"{OUT}/lotse/plan.json") or {}
    path = lotse.get("reference_path")
    plugins = plan.get("plugins") if isinstance(plan.get("plugins"), dict) else {}
    return {"modules": lotse["modules"], "version": release.get("version"), "sha256": release.get("sha256"),
            "swift": release.get("swift"),
            "reference": {"id": lotse.get("reference"), "name": lotse.get("reference_name"), "path": path,
                          "sha256": digest_of(SAMPLE_SUFFIX.sub("", path)) if path else None} if path else None,
            "plugins": {name: entry.get("sha256") for name, entry in plugins.items() if isinstance(entry, dict)},
            "added": plan.get("added") if isinstance(plan.get("added"), list) else [],
            "backend": lotse.get("backend") or "swift", "backend_version": plan.get("backend_version"),
            "engine_sha256": digest_of(lotse["engine_file"]) if lotse.get("backend") == "lotse" and lotse.get("engine_file") else None}


# RUI-14
def manifest(job, exit_code, started):
    datasets = []
    for path in job["inputs"]:
        path = SAMPLE_SUFFIX.sub("", path)
        record = os.path.join(os.path.dirname(path), "dataset.json")
        datasets.append({"path": path, "sha256": digest_of(path),
                         "record_sha256": digest_of(record) if os.path.isfile(record) else None})
    # The model digest is the SHA-256 of the model's record file (loaf-model.json from `loaf model`, or loaf-download.json
    # of a download), which lists the SHA-256 of every weight file; hashing the weights again would cost minutes per run.
    folder = job["model"]
    model_record = next((digest_of(f"{folder}/{name}") for name in ("loaf-model.json", "loaf-download.json")
                         if os.path.isfile(f"{folder}/{name}")), None)
    try:
        swift_version = version("ms-swift")
    except PackageNotFoundError:
        swift_version = None
    attempt = {"attempt": job["attempt"], "per_device_batch": job["batch"]["per_device_batch"],
               "grad_accum": job["batch"]["grad_accum"], "exit_code": exit_code}
    return {"format": 1, "job": job["id"], "account": job["account"], "project": job["project"], "type": job["type"],
            "recipe": job.get("recipe"), "recipe_version": job.get("recipe_version"),
            "arguments": job["arguments"], "image_id": job["image_id"], "ms_swift_version": swift_version,
            "seed": job["arguments"].get("seed"), "nproc": job["batch"]["nproc"], "datasets": datasets,
            "model": {"path": folder, "record_sha256": model_record},
            "attempts": [*job["attempts"], attempt], "started": started, "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "exit_code": exit_code, "lotse": lotse_record(job)}


def guard_environment():
    """Environment for swift and its torchrun ranks that caps each process's CUDA allocator at its GPU memory limit."""
    raw = os.environ.get("LOAF_GPU_MEMORY_LIMITS")
    if not raw:
        return None
    try:
        limits = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(limits, list) or not limits:
        return None
    try:
        os.makedirs(GUARD_FOLDER, exist_ok=True)
        with open(f"{GUARD_FOLDER}/sitecustomize.py", "w", encoding="utf-8") as stream:
            stream.write(SITE_GUARD)
    except OSError:
        return None
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = GUARD_FOLDER + (os.pathsep + existing if existing else "")
    return env


def main():
    job = json.loads(os.environ["LOAF_LUNTU_JOB"])
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    log = open(f"{OUT}/train.log", "a", encoding="utf-8", buffering=1)
    print(f"--- attempt {job['attempt']}: per-device batch {job['batch']['per_device_batch']}, accumulation "
          f"{job['batch']['grad_accum']}, {job['batch']['nproc']} process(es)", file=log)
    prepare_evaluation(job)
    write_lotse_config(job)
    # swift starts torchrun and its ranks as children and does not forward a signal: its own process group lets
    # `docker stop` reach all of them at once instead of waiting for the kill after the grace period.
    child = subprocess.Popen(command_line(job), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             start_new_session=True, env=guard_environment())

    def stop_group(*_):
        try:
            os.killpg(child.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass

    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, stop_group)
    pending = b""
    for block in iter(lambda: child.stdout.read1(65536), b""):
        parts = re.split(rb"[\r\n]", pending + block)
        pending = parts.pop()
        for part in parts:
            line = clean(part.decode("utf-8", "replace"))
            if line:
                print(line, file=log)
                print(line, flush=True)
    if pending:
        line = clean(pending.decode("utf-8", "replace"))
        if line:
            print(line, file=log)
            print(line, flush=True)
    code = child.wait()
    child.stdout.close()
    log.close()
    tmp = f"{OUT}/.manifest.json.tmp"
    with open(tmp, "w", encoding="utf-8") as stream:
        json.dump(manifest(job, code, started), stream, indent=2, sort_keys=True)
        stream.write("\n")
    os.replace(tmp, f"{OUT}/manifest.json")
    sys.exit(code if code >= 0 else 128 - code)


if __name__ == "__main__":
    main()
