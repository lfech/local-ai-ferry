"""The prepare job of Luntu's runner (RUI-15): turn a folder of arbitrary files into a pt corpus. Runs in loaf/dataprep.

Reads the source folder (default /source, read-only), writes `data.jsonl`, `inventory.jsonl` and `report.json` to the
output folder (default /out) and prints a short log. Steps: collect and route the files, scan for secrets with
gitleaks (a file with a finding is dropped), convert documents with Docling, read code and text as they are, merge,
clean with Data-Juicer. Nothing leaves the container: no step needs a network, and the tools run offline.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import corpus
import route

HERE = Path(__file__).parent
GITLEAKS = os.environ.get("LOAF_DATAPREP_GITLEAKS", "/usr/local/bin/gitleaks")
GITLEAKS_CONFIG = os.environ.get("LOAF_DATAPREP_GITLEAKS_CONFIG", "/opt/loaf-dataprep/gitleaks.toml")
DOCLING_PYTHON = os.environ.get("LOAF_DATAPREP_DOCLING_PYTHON", "/opt/docling/bin/python")
DATAJUICER_PYTHON = os.environ.get("LOAF_DATAPREP_DATAJUICER_PYTHON", "/opt/datajuicer/bin/python")
DOCLING_RESTARTS = 5
USED_ROUTES = ("docling", "text", "jsonl")


def say(message: str) -> None:
    print(message, flush=True)


def progress(phase: str, done: int, total: int, failed: int = 0) -> None:
    """A machine-readable line that Luntu turns into a progress bar; failed counts skipped files of the phase."""
    say(json.dumps({"prepare_progress": {
        "phase": phase, "done": done, "total": total, "failed": failed,
        "failed_percent": round(100 * failed / done, 1) if done else 0.0,
        "failed_total_percent": round(100 * failed / total, 1) if total else 0.0}}))


def fail(message: str) -> None:
    say(f"error: {message}")
    sys.exit(1)


def scan_secrets(source: str, scratch: Path) -> list[dict]:
    """The gitleaks findings of the folder and of its git history as `{path, rule, scope}`; never a secret value.

    The scan uses loaf's pinned default rules, not a `.gitleaks.toml` of the folder, and no ignore file. A scan that
    cannot run stops the job: an unchecked folder must not become training data."""
    findings = []
    empty = scratch / "no-ignore"
    empty.mkdir()
    environment = {**os.environ, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.directory", "GIT_CONFIG_VALUE_0": "*"}
    progress("secrets", 0, 1)
    modes = ["dir"] + (["git"] if os.path.exists(os.path.join(source, ".git")) else [])
    for mode in modes:
        report = scratch / f"gitleaks-{mode}.json"
        command = [GITLEAKS, mode, source, "--config", GITLEAKS_CONFIG, "--report-format", "json", "--report-path",
                   str(report), "--redact", "--no-banner", "--exit-code", "0", "--log-level", "error",
                   "--gitleaks-ignore-path", str(empty), "--max-target-megabytes", "50"]
        done = subprocess.run(command, capture_output=True, text=True, env=environment)
        if done.returncode:
            fail(f"gitleaks {mode} failed with exit code {done.returncode}: {done.stderr.strip()[-200:]}")
        try:
            found = json.loads(report.read_text(encoding="utf-8") or "[]")
        except (OSError, ValueError):
            fail(f"gitleaks {mode} wrote no readable report")
        for item in found:
            file = str(item.get("File", ""))
            path = os.path.relpath(file, source).replace(os.sep, "/") if file.startswith("/") else file
            findings.append({"path": path, "rule": str(item.get("RuleID", "unknown")), "scope": mode})
    return findings


def convert_documents(entries: list[dict], source: str, scratch: Path) -> tuple[dict[int, str], dict[int, str]]:
    """`(texts, failures)` by entry index: the Markdown of every converted document and the reason of every failure.

    A converter that dies (memory, a crash in a native library) is restarted after the file it died on, so one
    document cannot take the whole batch down."""
    pending = [{"index": index, "path": os.path.join(source, entry["path"]), "name": entry["path"]}
               for index, entry in enumerate(entries) if entry["route"] == "docling"]
    texts, failures = {}, {}
    output = scratch / "markdown"
    output.mkdir()
    restarts = 0
    total = len(pending)
    progress("convert", 0, total)
    while pending:
        jobs = scratch / "docling-jobs.json"
        jobs.write_text(json.dumps(pending), encoding="utf-8")
        done = set()
        with subprocess.Popen([DOCLING_PYTHON, str(HERE / "convert_docling.py"), str(jobs), str(output)],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as process:
            for line in process.stdout or ():
                try:
                    result = json.loads(line)
                except ValueError:
                    continue
                index = result["index"]
                done.add(index)
                name = entries[index]["path"]
                if result["ok"]:
                    texts[index] = (output / f"{index}.md").read_text(encoding="utf-8")
                    say(f"docling: {name}: {result['chars']} characters")
                else:
                    failures[index] = result["reason"]
                    say(f"docling: {name}: failed ({result['reason']})")
                progress("convert", len(texts) + len(failures), total, len(failures))
        code = process.returncode
        pending = [job for job in pending if job["index"] not in done]
        if code and pending:
            crashed = pending.pop(0)
            failures[crashed["index"]] = f"the converter stopped with exit code {code}"
            progress("convert", len(texts) + len(failures), total, len(failures))
            say(f"docling: {crashed['name']}: the converter stopped with exit code {code}")
            restarts += 1
            if restarts > DOCLING_RESTARTS:
                for job in pending:
                    failures[job["index"]] = "the converter stopped repeatedly"
                break
        elif code:
            fail(f"the Docling converter exited with code {code}")
    return texts, failures


def build_rows(entries: list[dict], source: str, name: str, texts: dict[int, str], failures: dict[int, str]) -> list[dict]:
    """The corpus rows of the files that are used; a file that yields nothing gets the route `failed`, or `unsupported`
    for binary content, with its reason."""
    rows = []
    for index, entry in enumerate(entries):
        if entry["route"] not in USED_ROUTES:
            continue
        try:
            kind, full = route.suffix(entry["path"]), os.path.join(source, entry["path"])
            if entry["route"] == "docling":
                found, reason = ([corpus.row(entry["path"], texts[index], entry["sha256"], kind, name)], "") if index in texts \
                    else ([], failures.get(index, "not converted"))
            elif entry["route"] == "text":
                text, reason = corpus.notebook_text(full) if kind == "ipynb" else corpus.read_text(full)
                found = [corpus.row(entry["path"], text.strip(), entry["sha256"], kind, name)] if text else []
            else:
                found, reason = corpus.jsonl_rows(full, entry["path"], entry["sha256"], name)
        except Exception as exc:
            # One unreadable file is skipped and listed in the report; the rest of the dataset still prepares.
            found, reason = [], f"could not be read: {exc}"
        rows += found
        if not found:
            entry["route"] = "unsupported" if reason in ("binary content", "not UTF-8 text") else "failed"
            entry["reason"] = reason
    return rows


def clean(rows: list[dict], scratch: Path) -> tuple[list[dict], list[dict]]:
    """The rows after the Data-Juicer recipe and its steps (rows before and after each operator)."""
    progress("clean", 0, 1)
    corpus.write_jsonl(str(scratch / "corpus.jsonl"), rows)
    steps = scratch / "steps.json"
    done = subprocess.run([DATAJUICER_PYTHON, str(HERE / "clean_datajuicer.py"), str(HERE / "recipe.yaml"),
                           str(scratch / "corpus.jsonl"), str(scratch / "clean.jsonl"), str(steps)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if done.returncode:
        fail(f"Data-Juicer exited with code {done.returncode}: {done.stdout.strip()[-400:]}")
    return corpus.read_jsonl(str(scratch / "clean.jsonl")), json.loads(steps.read_text(encoding="utf-8"))


def main() -> None:
    source = os.environ.get("LOAF_DATAPREP_SOURCE", "/source")
    output = os.environ.get("LOAF_DATAPREP_OUT", "/out")
    name = os.environ.get("LOAF_DATAPREP_NAME") or os.path.basename(source.rstrip("/"))
    device = os.environ.get("LOAF_DATAPREP_DEVICE", "cpu")
    if not os.path.isdir(source) or not os.path.isdir(output):
        fail("the source and output folders are missing")
    with tempfile.TemporaryDirectory(prefix="prepare-") as temporary:
        scratch = Path(temporary)
        entries = route.collect(source)
        say(f"collected {len(entries)} entries of {name}")
        progress("inventory", 1, 1)
        findings = scan_secrets(source, scratch)
        rules = {item["path"]: item["rule"] for item in findings}
        dropped = {entry["path"] for entry in entries if entry["path"] in rules and entry["route"] in USED_ROUTES}
        corpus.mark_unused(entries, {path: f"secret found ({rules[path]})" for path in dropped})
        for item in findings:
            item["dropped"] = item["path"] in dropped
        progress("secrets", 1, 1)
        say(f"gitleaks: {len(findings)} finding(s), {len(dropped)} file(s) dropped")
        texts, failures = convert_documents(entries, source, scratch)
        rows = build_rows(entries, source, name, texts, failures)
        say(f"merged {len(rows)} rows")
        if not rows:
            fail("no file of the folder holds usable text")
        cleaned, steps = clean(rows, scratch)
        for step in steps:
            say(f"data-juicer {step['op']}: {step['before']} -> {step['after']} rows")
        if not cleaned:
            fail("the cleaning removed every row")
        code_files = {entry["path"] for entry in entries if entry["route"] == "text"}
        for item in cleaned:
            if item["path"] in code_files:
                item["text"] = corpus.with_path_line(item["path"], item["text"])
        remaining: dict = {}
        for item in cleaned:
            remaining[item["path"]] = remaining.get(item["path"], 0) + 1
        for entry in entries:
            if entry["route"] in USED_ROUTES and entry["path"] not in remaining:
                entry["reason"] = "removed by the cleaning (too short, mostly symbols or a duplicate)"
            entry["rows"] = remaining.get(entry["path"], 0)
        tools = {tool: os.environ.get(variable, "") for tool, variable in
                 (("docling", "LOAF_DATAPREP_DOCLING"), ("data-juicer", "LOAF_DATAPREP_DATAJUICER"),
                  ("gitleaks", "LOAF_DATAPREP_GITLEAKS_VERSION"))}
        report = corpus.build_report(name, entries, secrets=findings, steps=steps, rows_out=len(cleaned),
                                     characters=sum(len(item["text"]) for item in cleaned), tools=tools, device=device)
        progress("write", 0, 1)
        corpus.write_jsonl(os.path.join(output, "data.jsonl"), cleaned)
        corpus.write_jsonl(os.path.join(output, "inventory.jsonl"), entries)
        Path(output, "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        for line in corpus.summary_lines(report):
            say(line)
        progress("write", 1, 1)
        say("done")


if __name__ == "__main__":
    main()
