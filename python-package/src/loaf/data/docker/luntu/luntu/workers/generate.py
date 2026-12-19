"""Generate a messages JSONL dataset from a text JSONL dataset with a teacher model.

Input: the JSON in LOAF_GENERATE_JOB (`id`, `engine`, `source`, `model`, `out`, `backend`). The source dataset is
mounted read-only; /out receives data.jsonl and, after it is complete, report.json. Both engines create one user and
one assistant message per source row; rows without enough content are skipped.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request

PROMPT_SYSTEM = (
    "Create one question and answer pair from the source text. Reply with a single JSON object only: "
    '{"question": "...", "answer": "..."}. The question must be answerable from the text and the answer must be '
    "grounded only in the text. If the text has no useful facts for a question, reply {\"skip\": true}."
)
MAX_CHARS = 12000
MAX_TOKENS = 512
OUT = Path("/out")


def fail(message):
    print(f"error: {message}", file=sys.stderr, flush=True)
    sys.exit(1)


def read_text_rows(path):
    texts = []
    try:
        stream = open(path, encoding="utf-8")
    except OSError as exc:
        fail(f"cannot read the source dataset: {exc}")
    with stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError as exc:
                fail(f"source line {number} is not JSON: {exc}")
            if not isinstance(row, dict) or not isinstance(row.get("text"), str) or not row["text"].strip():
                fail(f"source line {number} has no non-empty text")
            texts.append(row["text"].strip())
    if not texts:
        fail("the source dataset has no text rows")
    return texts


def user_prompt(text):
    return f"{PROMPT_SYSTEM}\n\nSource text:\n{text[:MAX_CHARS]}"


def parse_json_object(content):
    if not isinstance(content, str):
        return None
    text = content.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except ValueError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        try:
            value = json.loads(text[start:end + 1])
            if isinstance(value, dict):
                return value
        except ValueError:
            pass
    return None


def row_from_response(content):
    """Return `(messages_row, None)` or `(None, reason)`."""
    value = parse_json_object(content)
    if value is None:
        return None, "the model did not return a JSON object"
    if value.get("skip") is True:
        return None, "skipped"
    question = value.get("question")
    answer = value.get("answer")
    if not isinstance(question, str) or not question.strip() or not isinstance(answer, str) or not answer.strip():
        return None, "the model returned no question and answer"
    return {"messages": [{"role": "user", "content": question.strip()},
                         {"role": "assistant", "content": answer.strip()}]}, None


def ollama_chat(url, model, prompt):
    request = urllib.request.Request(
        f"{url.rstrip('/')}/v1/chat/completions",
        data=json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False,
                         "temperature": 0, "max_tokens": MAX_TOKENS,
                         "response_format": {"type": "json_object"}}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            answer = json.load(response)
    except Exception as exc:
        raise RuntimeError(f"Ollama request failed: {exc}") from exc
    choices = answer.get("choices") if isinstance(answer, dict) else None
    content = ((choices[0].get("message") or {}).get("content") if isinstance(choices, list) and choices
               and isinstance(choices[0], dict) else None)
    if not isinstance(content, str):
        raise RuntimeError("Ollama returned no message content")
    return content


def swift_responses(model, backend, prompts, work):
    prompt_file = work / "prompt.jsonl"
    result_file = work / "result.jsonl"
    with prompt_file.open("w", encoding="utf-8") as stream:
        for prompt in prompts:
            stream.write(json.dumps({"messages": [{"role": "user", "content": prompt}]}, ensure_ascii=False) + "\n")
    command = ["swift", "infer", "--model", model, "--infer_backend", backend,
               "--val_dataset", str(prompt_file), "--result_path", str(result_file),
               "--max_new_tokens", str(MAX_TOKENS), "--temperature", "0.0", "--top_p", "0.9", "--seed", "42",
               "--write_batch_size", "1000"]
    env = dict(os.environ)
    env["HOME"] = "/tmp"
    env["HF_HUB_OFFLINE"] = "1"
    env["HF_DATASETS_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    done = subprocess.run(command, env=env, capture_output=True, text=True)
    if done.returncode:
        tail = "\n".join((done.stdout + done.stderr).splitlines()[-12:])
        raise RuntimeError(tail or f"swift infer exited with {done.returncode}")
    responses = []
    try:
        lines = result_file.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise RuntimeError(f"swift infer wrote no result file: {exc}") from exc
    for line in lines:
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        response = item.get("response") if isinstance(item, dict) else None
        if isinstance(response, str):
            responses.append(response)
    if len(responses) != len(prompts):
        raise RuntimeError(f"swift infer returned {len(responses)} responses for {len(prompts)} prompts")
    return responses


def write_output(target, rows, report):
    target.mkdir(parents=True, exist_ok=True)
    data = target / "data.jsonl"
    part = target / ".data.jsonl.part"
    with part.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(part, data)
    report_path = target / "report.json"
    report_part = target / ".report.json.part"
    report_part.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(report_part, report_path)


def main():
    request = json.loads(os.environ.get("LOAF_GENERATE_JOB") or "{}")
    engine = request.get("engine")
    model = request.get("model")
    source = Path(request.get("source") or "")
    target = OUT
    if engine not in ("ollama", "swift") or not isinstance(model, str) or not model:
        fail("LOAF_GENERATE_JOB needs engine and model")
    texts = read_text_rows(source)
    total = len(texts)
    prompts = [user_prompt(text) for text in texts]
    print(json.dumps({"generate_progress": {"done": 0, "total": total}}), flush=True)
    rows, skipped = [], []
    try:
        if engine == "ollama":
            url = os.environ.get("LOAF_OLLAMA_URL", "http://ollama-offline:11434")
            for number, (text, prompt) in enumerate(zip(texts, prompts), 1):
                try:
                    content = ollama_chat(url, model, prompt)
                except Exception as exc:
                    skipped.append({"line": number, "reason": str(exc)[:200]})
                    continue
                row, reason = row_from_response(content)
                if row is not None:
                    rows.append(row)
                else:
                    skipped.append({"line": number, "reason": reason})
                print(json.dumps({"generate_progress": {"done": number, "total": total}}), flush=True)
        else:
            backend = request.get("backend") or "vllm"
            work = Path(tempfile.mkdtemp(prefix="loaf-generate-", dir="/tmp"))
            try:
                responses = swift_responses(model, backend, prompts, work)
            finally:
                shutil.rmtree(work, ignore_errors=True)
            for number, content in enumerate(responses, 1):
                row, reason = row_from_response(content)
                if row is not None:
                    rows.append(row)
                else:
                    skipped.append({"line": number, "reason": reason})
                if number == total or number % max(1, total // 20) == 0 or number == 1:
                    print(json.dumps({"generate_progress": {"done": number, "total": total}}), flush=True)
    except Exception as exc:
        fail(str(exc)[:500])
    if not rows:
        fail("the model produced no valid messages; details: " + "; ".join(f"line {s['line']}: {s['reason']}" for s in skipped[:5]))
    report = {"format": 1, "mode": "generate", "engine": engine, "model": model, "source": str(source),
              "rows": len(rows), "skipped": len(skipped), "errors": skipped[:20]}
    write_output(target, rows, report)
    print(json.dumps({"generate_progress": {"done": total, "total": total}}), flush=True)
    print(json.dumps({"generated": len(rows), "skipped": len(skipped)}), flush=True)


if __name__ == "__main__":
    main()
