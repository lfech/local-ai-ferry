"""Count the questions of an evaluation dataset that also occur in the training data of an export's checkpoint.

`loaf research measure` sends this file to a disposable container without network that sees the dataset, the training data and
the checkpoint read-only. It prints one JSON object. Only the standard library, because it runs outside of loaf's package.

usage: overlap.py DATASET CHECKPOINT TRAINING_DATA ACCOUNT [LIMIT]
"""

import json
from pathlib import Path, PurePosixPath
import re
import sys
import unicodedata

# A run of this many words that an evaluation question or answer shares with a training text counts as an overlap, as in
# the contamination studies of the large language models. Shorter questions count only when a training text equals them.
RUN = 13
SHOWN = 20
WORD = re.compile(r"\w+")


def words(text):
    return WORD.findall(unicodedata.normalize("NFKC", text).casefold())


def runs(found):
    return {tuple(found[start:start + RUN]) for start in range(len(found) - RUN + 1)}


# Every text of a row, also inside messages.
def texts(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from texts(item)


def question(row):
    asked = row.get("question") or row.get("query")
    if not asked and isinstance(row.get("messages"), list):
        said = [message.get("content") for message in row["messages"] if isinstance(message, dict) and message.get("role") == "user"]
        asked = said[-1] if said else ""
    return asked if isinstance(asked, str) else ""


def rows(path):
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if line.strip():
                yield number, json.loads(line)


# The files of the checkpoint's datasets, and the names of those that this check cannot read.
def training_files(names, root, account):
    files, unchecked = [], []
    for name in names:
        # MS-SWIFT takes a number of samples after '#'.
        parts = PurePosixPath(str(name).split("#")[0]).parts
        inside = parts[2:] if parts[:2] == ("/", "datasets") and ".." not in parts else ()
        if inside[:1] == ("accounts",):
            inside = ("accounts", account, *inside[1:])
        path = root.joinpath(*inside)
        found = [path] if path.is_file() else sorted(path.rglob("*.jsonl")) if inside and path.is_dir() else []
        if not found or any(file.suffix != ".jsonl" for file in found):
            unchecked.append(str(name))
        else:
            files += found
    return files, unchecked


def compare(dataset, files, limit=None):
    exact, owners = {}, {}
    count = 0
    for number, row in rows(dataset):
        if limit is not None and count == limit:
            break
        count += 1
        asked = words(question(row))
        if asked:
            exact.setdefault(tuple(asked), set()).add(number)
        for text in (question(row), row.get("answer") or row.get("response") or ""):
            for run in runs(words(text)) if isinstance(text, str) else ():
                owners.setdefault(run, set()).add(number)
    # A run that several questions share is an instruction around them, not their content.
    shared = {run: numbers for run, numbers in owners.items() if len(numbers) == 1}
    found = set()
    for path in files:
        for _, row in rows(path):
            for text in texts(row):
                seen = words(text)
                found |= exact.get(tuple(seen), set())
                if shared:
                    for start in range(len(seen) - RUN + 1):
                        found |= shared.get(tuple(seen[start:start + RUN]), set())
    return {"samples": count, "found": len(found), "lines": sorted(found)[:SHOWN]}


def main(arguments):
    dataset, checkpoint, root, account, *limit = arguments
    names = json.loads((Path(checkpoint) / "args.json").read_text(encoding="utf-8")).get("dataset") or []
    files, unchecked = training_files([names] if isinstance(names, str) else names, Path(root), account)
    result = compare(Path(dataset), files, int(limit[0]) if limit else None)
    print(json.dumps({**result, "files": len(files), "unchecked": unchecked}))


if __name__ == "__main__":
    main(sys.argv[1:])
