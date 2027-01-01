"""Text of JSONL datasets as Lotse reads it: rows, plain text per row, token chunks.

MS-SWIFT reads the same files through its templates; Lotse only needs the text to measure statistics, so it joins
the parts of a row without a chat template. A path may end in MS-SWIFT's `#N` sample suffix, which is ignored here.
"""

import hashlib
import json
import random
import re

SAMPLE_SUFFIX = re.compile(r"#\d+$")
TEXT_KEYS = ("text", "content")
QUESTION_KEYS = ("query", "prompt", "input", "instruction", "question", "problem", "system")
ANSWER_KEYS = ("response", "answer", "output", "solution", "completion", "chosen")


def row_text(row: dict) -> str:
    """The plain text of one row: the text field, the turns of a conversation, or question and answer."""
    for key in TEXT_KEYS:
        if isinstance(row.get(key), str):
            return row[key]
    messages = row.get("messages") or row.get("conversations")
    if isinstance(messages, list):
        parts = [m.get("content") or m.get("value") for m in messages if isinstance(m, dict)]
        return "\n".join(p for p in parts if isinstance(p, str))
    parts = [row[k] for k in QUESTION_KEYS + ANSWER_KEYS if isinstance(row.get(k), str)]
    return "\n".join(parts)


def read_rows(paths, limit: int | None = None, seed: int = 0) -> list[str]:
    """The non-empty texts of the rows of the files, shuffled with `seed` when `limit` cuts them."""
    texts = []
    for path in paths:
        with open(SAMPLE_SUFFIX.sub("", path), encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    text = row_text(json.loads(line))
                    if text.strip():
                        texts.append(text)
    if limit is not None and len(texts) > limit:
        random.Random(seed).shuffle(texts)
        texts = texts[:limit]
    return texts


# One row in TEST_SHARE of a reference text is kept for measuring forgetting; the rest is for fitting.
TEST_SHARE = 10


def reference_part(text: str) -> str:
    """`test` for about one row in ten of a reference text, chosen by a stable hash of the row's text, else `fit`."""
    digest = hashlib.blake2b(text.encode("utf-8"), digest_size=8).digest()
    return "test" if int.from_bytes(digest, "big") % TEST_SHARE == 0 else "fit"


def read_reference(path: str, part: str, limit: int | None = None, seed: int = 0) -> list[str]:
    """The rows of one part of a reference text: `fit` for the statistics and every module that learns from the
    text, `test` for every measurement of forgetting, so that no measured row was seen by a module. Shuffled with
    `seed` when `limit` cuts them."""
    if part not in ("fit", "test"):
        raise ValueError(f"a reference part is fit or test, not {part}")
    texts = [t for t in read_rows([path]) if reference_part(t) == part]
    if limit is not None and len(texts) > limit:
        random.Random(seed).shuffle(texts)
        texts = texts[:limit]
    return texts


def chunks(tokenizer, texts, length: int, budget: int) -> list[list[int]]:
    """Token chunks of `length` from the texts joined by the end-of-text token, `budget` tokens in all at most.

    The last chunk may be shorter. Deterministic for the same texts.
    """
    separator = [tokenizer.eos_token_id] if tokenizer.eos_token_id is not None else []
    out, current, total = [], [], 0
    for text in texts:
        current.extend(tokenizer(text, add_special_tokens=False)["input_ids"] + separator)
        while len(current) >= length and total < budget:
            take = min(length, budget - total)
            out.append(current[:take])
            current = current[take:]
            total += take
        if total >= budget:
            break
    if current and total < budget and len(current) > 1:
        out.append(current[:budget - total])
    return out


def swift_datasets(arguments: dict) -> list[str]:
    """The local dataset files that the MS-SWIFT arguments name (`dataset`), without hub names."""
    values = arguments.get("dataset") or []
    values = values if isinstance(values, list) else [values]
    return [v for v in values if isinstance(v, str) and SAMPLE_SUFFIX.sub("", v).endswith((".jsonl", ".json"))]
