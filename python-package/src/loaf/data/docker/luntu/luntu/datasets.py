"""Validation of MS-SWIFT JSONL datasets: messages, query-response, preference, KTO and text rows."""

import hashlib
import json
import os
from pathlib import Path
import time

QUERY_KEYS = ("query", "prompt", "input", "instruction", "question", "problem")
RESPONSE_KEYS = ("response", "answer", "output", "solution", "completion")
MAX_ERRORS = 20
SAMPLE_ROWS = 5
FORMATS = {"sft": ("messages", "query-response"), "pt": ("text", "messages"), "rlhf": ("preference",)}


def message_pairs(row: dict) -> list | None:
    """The messages of a row in the `messages` or `conversations` column, or None."""
    for key in ("messages", "conversations"):
        if key in row:
            return row[key]
    return None


def classify(row) -> tuple[str | None, str | None]:
    """`(format, None)` of a valid row or `(None, reason)`."""
    if not isinstance(row, dict):
        return None, "the row is not a JSON object"
    messages = message_pairs(row)
    if messages is not None:
        if not isinstance(messages, list) or not messages:
            return None, "messages must be a non-empty list"
        roles = []
        for message in messages:
            if not isinstance(message, dict):
                return None, "every message must be an object"
            role, content = (message.get("role"), message.get("content")) if "role" in message else \
                (message.get("from"), message.get("value"))
            if not isinstance(role, str) or not isinstance(content, (str, list)):
                return None, "every message needs a role and a content (or from and value)"
            roles.append(role)
        if not any(role in ("assistant", "gpt", "bot") for role in roles):
            return None, "messages hold no assistant message"
        if "rejected_response" in row or "rejected_messages" in row:
            rejected = row.get("rejected_response", row.get("rejected_messages"))
            if isinstance(rejected, str) and not rejected.strip():
                return None, "rejected_response must not be empty"
            if isinstance(rejected, list) and (not rejected or not all(isinstance(m, dict) for m in rejected)):
                return None, "rejected_messages must be a list of messages"
            if not isinstance(rejected, (str, list)):
                return None, "rejected_response must be text or a list of messages"
            return "preference", None
        if isinstance(row.get("label"), bool):
            return "kto", None
        return "messages", None
    query = next((key for key in QUERY_KEYS if key in row), None)
    response = next((key for key in RESPONSE_KEYS if key in row), None)
    if query and response:
        if not isinstance(row[query], str) or not isinstance(row[response], (str, list)):
            return None, f"{query} and {response} must be text"
        return "query-response", None
    if "text" in row:
        if not isinstance(row["text"], str) or not row["text"].strip():
            return None, "text must be a non-empty string"
        return "text", None
    return None, "the row has no messages, no query and response, and no text"


def validate_file(path: str | Path) -> dict:
    """`{rows, format, errors[], sample[]}` of a JSONL file; `format` is None when no row is valid or formats mix."""
    rows, errors, sample, formats = 0, [], [], {}
    try:
        stream = open(path, encoding="utf-8")
    except OSError as exc:
        return {"rows": 0, "format": None, "errors": [f"cannot read the file: {exc}"], "sample": []}
    with stream:
        try:
            for number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                rows += 1
                try:
                    row = json.loads(line)
                except ValueError as exc:
                    reason, kind = f"not valid JSON ({exc})", None
                else:
                    kind, reason = classify(row)
                if reason:
                    errors.append(f"line {number}: {reason}")
                    continue
                formats.setdefault(kind, number)
                if len(sample) < SAMPLE_ROWS:
                    sample.append(row)
        except UnicodeDecodeError:
            errors.append("the file is not UTF-8 text")
    if not rows and not errors:
        errors.append("the file has no rows")
    if len(formats) > 1:
        errors.append("the rows mix formats: " + ", ".join(f"{kind} from line {line}" for kind, line in formats.items()))
    hidden = len(errors) - MAX_ERRORS
    errors = errors[:MAX_ERRORS] + ([f"... and {hidden} more"] if hidden > 0 else [])
    return {"rows": rows, "format": next(iter(formats)) if len(formats) == 1 and not errors else None,
            "errors": errors, "sample": sample}


# One token covers at least about this many characters of a JSON row, which also counts quotes and escapes.
CHARS_PER_TOKEN = 3
TEMPLATE_TOKENS = 32


def row_tokens(path: str | Path) -> int | None:
    """An upper bound of the tokens of the longest row: its characters over three plus the chat template; None when
    the file cannot be read. The tokenizer is not run, so the bound is deliberately generous (RUI-11)."""
    try:
        with open(path, encoding="utf-8") as stream:
            longest = max((len(line.strip()) for line in stream), default=0)
    except (OSError, ValueError):
        return None
    return -(-longest // CHARS_PER_TOKEN) + TEMPLATE_TOKENS if longest else None


def first_rows(path: str | Path, count: int = 20) -> list:
    rows = []
    try:
        with open(path, encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                rows.append(row)
                if len(rows) >= count:
                    break
    except (OSError, UnicodeDecodeError):
        pass
    return rows


def accepted_formats(command: str, rlhf_type: str | None = None) -> tuple[str, ...]:
    """The dataset formats that a recipe command accepts; KTO uses unpaired rows with a boolean label."""
    if command == "rlhf" and rlhf_type == "kto":
        return ("kto",)
    return FORMATS[command]


def command_accepts(command: str, kind: str | None, rlhf_type: str | None = None) -> str | None:
    """None when `swift COMMAND` trains on the dataset format, else the reason."""
    allowed = accepted_formats(command, rlhf_type)
    if kind in allowed:
        return None
    return f"{command} training needs {' or '.join(allowed)} rows, this dataset has {kind or 'no valid format'}"


DATA_FILE = "data.jsonl"
RECORD_FILE = "dataset.json"


def copy_with_digest(source: str | Path, target: str | Path) -> tuple[str, int]:
    """Copy a file and return its SHA-256 and size; the copy is complete or absent."""
    digest, size = hashlib.sha256(), 0
    temporary = f"{target}.part"
    try:
        with open(source, "rb") as reader, open(temporary, "wb") as writer:
            for block in iter(lambda: reader.read(1 << 20), b""):
                digest.update(block)
                size += len(block)
                writer.write(block)
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return digest.hexdigest(), size


def write_record(folder: str | Path, *, identifier: str, name: str, account: str, check: dict, sha256: str, size: int,
                 origin: dict) -> dict:
    """Write dataset.json beside the data: what a restored volume needs to know about the dataset."""
    record = {"layout": 1, "id": identifier, "name": name, "account": account, "format": check["format"],
              "rows": check["rows"], "files": {DATA_FILE: {"sha256": sha256, "size": size}}, "source": origin,
              "errors": check["errors"], "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    temporary = Path(folder) / f".{RECORD_FILE}.part"
    temporary.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, Path(folder) / RECORD_FILE)
    return record


def file_digest(path: str | Path) -> tuple[str, int]:
    """The SHA-256 and size of a file."""
    digest, size = hashlib.sha256(), 0
    with open(path, "rb") as reader:
        for block in iter(lambda: reader.read(1 << 20), b""):
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


def concat_with_digest(sources, target: str | Path) -> tuple[str, int]:
    """Concatenate JSONL files in the given order, each ending with a newline, and return the SHA-256 and size of the
    result; the target is complete or absent."""
    digest, size = hashlib.sha256(), 0
    temporary = f"{target}.part"
    try:
        with open(temporary, "wb") as writer:
            for source in sources:
                last = b"\n"
                with open(source, "rb") as reader:
                    for block in iter(lambda: reader.read(1 << 20), b""):
                        digest.update(block)
                        size += len(block)
                        writer.write(block)
                        last = block[-1:]
                if last != b"\n":
                    digest.update(b"\n")
                    size += 1
                    writer.write(b"\n")
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return digest.hexdigest(), size
