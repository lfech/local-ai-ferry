"""Validation of MS-SWIFT JSONL datasets: messages, query-response, preference, KTO, text and labelled text rows."""

import hashlib
import json
import math
import os
from pathlib import Path
import re
import time

QUERY_KEYS = ("query", "prompt", "input", "instruction", "question", "problem")
RESPONSE_KEYS = ("response", "answer", "output", "solution", "completion")
MAX_ERRORS = 20
SAMPLE_ROWS = 5
FORMATS = {"sft": ("messages", "query-response"), "pt": ("text", "text-label", "messages"), "rlhf": ("preference",)}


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
        # A question in `text` with its answer in `label`, as small benchmarks have it. It trains like any text, and an
        # evaluation asks the question.
        label = row.get("label")
        return ("text-label" if isinstance(label, str) and label.strip() else "text"), None
    return None, "the row has no messages, no query and response, and no text"


def validate_file(path: str | Path) -> dict:
    """`{rows, format, errors[], sample[]}` of a JSONL file; `format` is None when no row is valid or formats mix."""
    rows = 0
    errors: list[str] = []
    sample: list = []
    formats: dict = {}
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
                kind: str | None
                reason: str | None
                try:
                    row = json.loads(line)
                except ValueError as exc:
                    kind, reason = None, f"not valid JSON ({exc})"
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
    if set(formats) == {"text", "text-label"}:  # only some rows are labelled: plain text
        formats = {"text": 1}
    if len(formats) > 1:
        errors.append("the rows mix formats: " + ", ".join(f"{kind} from line {line}" for kind, line in formats.items()))
    hidden = len(errors) - MAX_ERRORS
    errors = errors[:MAX_ERRORS] + ([f"... and {hidden} more"] if hidden > 0 else [])
    return {"rows": rows, "format": next(iter(formats)) if len(formats) == 1 and not errors else None,
            "errors": errors, "sample": sample}


# Without a tokenizer, a token counts as about this many ASCII characters; every other character (umlauts, Chinese,
# Japanese, Korean, emoji) counts as a token of its own. English text has about four characters per token.
CHARS_PER_TOKEN = 3
TEMPLATE_TOKENS = 32


def text_tokens(text: str) -> float:
    """The estimated tokens of a text; generous for most languages, but no strict bound for every tokenizer."""
    plain = len(text.encode("ascii", "ignore"))
    return plain / CHARS_PER_TOKEN + (len(text) - plain)


def row_tokens(path: str | Path) -> int | None:
    """The estimated tokens of the longest row, its JSON text plus the chat template; None when the file cannot be read.
    The tokenizer is not run, so the estimate is deliberately generous (RUI-11)."""
    try:
        with open(path, encoding="utf-8") as stream:
            longest = max((text_tokens(line.strip()) for line in stream), default=0)
    except (OSError, ValueError):
        return None
    return math.ceil(longest) + TEMPLATE_TOKENS if longest else None


MESSAGE_TOKENS = 4


def content_tokens(value) -> float:
    """The estimated tokens of a message content: text, or the text parts of a list of parts."""
    if isinstance(value, str):
        return text_tokens(value)
    if isinstance(value, list):
        return sum(content_tokens(part.get("text")) if isinstance(part, dict) else content_tokens(part) for part in value)
    return 0


def sequence_tokens(row) -> list[int] | None:
    """The estimated tokens of every sequence that MS-SWIFT builds from one row, without a tokenizer: the contents, the
    chat template and a few tokens per message. A preference row is two sequences, the prompt with the chosen and with
    the rejected answer; every other row is one."""
    if not isinstance(row, dict):
        return None
    messages = message_pairs(row)
    if isinstance(messages, list):
        contents = [content_tokens(m.get("content", m.get("value"))) if isinstance(m, dict) else 0 for m in messages]
        totals, count = [sum(contents)], len(contents)
        rejected = row.get("rejected_response", row.get("rejected_messages"))
        if isinstance(rejected, str):
            totals.append(totals[0] - (contents[-1] if contents else 0) + text_tokens(rejected))
        elif isinstance(rejected, list):
            totals.append(sum(content_tokens(m.get("content", m.get("value"))) for m in rejected if isinstance(m, dict)))
    else:
        query = next((key for key in QUERY_KEYS if key in row), None)
        response = next((key for key in RESPONSE_KEYS if key in row), None)
        if query and response:
            totals, count = [content_tokens(row[query]) + content_tokens(row[response])], 2
        elif "text" in row:
            totals, count = [content_tokens(row["text"])], 0
        else:
            return None
    return [math.ceil(total) + TEMPLATE_TOKENS + MESSAGE_TOKENS * count for total in totals]


def length_stats(paths, max_length: int) -> dict | None:
    """`{rows, over, longest, tokens, kept_tokens, cut_tokens, samples_split}` of the rows of the files: how many exceed
    `max_length` (with either sequence of a preference pair), the longest sequence, and the estimated tokens of all
    sequences, of the rows that fit, and of all sequences cut to `max_length`; `samples_split` counts the samples that
    `truncation_strategy split` makes. None when a file cannot be read."""
    rows = over = longest = tokens = kept = cut = split = 0
    try:
        for path in paths:
            with open(path, encoding="utf-8") as stream:
                for line in stream:
                    if not line.strip():
                        continue
                    try:
                        counts = sequence_tokens(json.loads(line))
                    except ValueError:
                        continue
                    if counts is None:
                        continue
                    rows += 1
                    tokens += sum(counts)
                    longest = max(longest, *counts)
                    cut += sum(min(count, max_length) for count in counts)
                    if max(counts) > max_length:
                        over += 1
                    else:
                        kept += sum(counts)
                    split += max(1, -(-counts[0] // max_length)) if max_length > 0 else 1
    except (OSError, UnicodeDecodeError):
        return None
    return {"rows": rows, "over": over, "longest": longest, "tokens": tokens, "kept_tokens": kept, "cut_tokens": cut,
            "samples_split": split}


PROFILE_ROWS = 20000
PROFILE_CHARS = 64 << 20


def length_profile(path: str | Path, rows: int = PROFILE_ROWS, chars: int = PROFILE_CHARS) -> dict | None:
    """`{rows, sampled, p50, p90, p95, longest}`: the estimated tokens of the longest sequence of each row, read from at
    most the first `rows` rows and `chars` characters of the file (`sampled` when it stopped early). None when the file
    cannot be read or holds no row."""
    lengths: list[int] = []
    read, sampled = 0, False
    try:
        with open(path, encoding="utf-8") as stream:
            for line in stream:
                read += len(line)
                if read > chars or len(lengths) >= rows:
                    sampled = True
                    break
                if not line.strip():
                    continue
                try:
                    counts = sequence_tokens(json.loads(line))
                except ValueError:
                    continue
                if counts:
                    lengths.append(max(counts))
    except (OSError, UnicodeDecodeError):
        return None
    if not lengths:
        return None
    lengths.sort()

    def share(fraction: float) -> int:
        return lengths[min(len(lengths) - 1, max(0, math.ceil(fraction * len(lengths)) - 1))]
    return {"rows": len(lengths), "sampled": sampled, "p50": share(0.5), "p90": share(0.9), "p95": share(0.95),
            "longest": lengths[-1]}


def set_record(folder: str | Path, **fields) -> None:
    """Change fields of dataset.json, which a restore reads; a folder without a usable record stays as it is."""
    record = Path(folder) / RECORD_FILE
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
        data.update(fields)
        temporary = Path(folder) / f".{RECORD_FILE}.part"
        temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, record)
    except (OSError, ValueError, AttributeError):
        pass


def download_name(folder: str) -> str:
    """The repository of a folder in hub/: `owner--name` or, for a second revision, `owner--name--COMMIT`."""
    revision = re.fullmatch(r"(.+?)--([0-9a-f]{12})", folder)
    name, commit = revision.groups() if revision else (folder, "")
    return name.replace("--", "/", 1) + (f" ({commit[:7]})" if commit else "")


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
    named = [name for name in allowed if name != "text-label"]  # a kind of text
    return f"{command} training needs {' or '.join(named)} rows, this dataset has {kind or 'no valid format'}"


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
