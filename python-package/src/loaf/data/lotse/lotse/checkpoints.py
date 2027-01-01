"""Checkpoint folders of an MS-SWIFT run: which one is final, how Lotse keeps the raw weights and records changes.

A module that changes a finished checkpoint (averaging, pull-back) writes into that checkpoint, so Luntu's export and
evaluation see the result without new rules. The raw files move to `lotse-raw/` the first time, and
`lotse.json` lists every change in order.
"""

import json
import os
import re
import shutil
import time

CHECKPOINT = re.compile(r"checkpoint-(\d+)")
RAW = "lotse-raw"
RECORD = "lotse.json"
WEIGHTS = (".safetensors", ".bin")


def final(output_dir: str) -> str | None:
    """The checkpoint folder with the highest step, or None."""
    if not output_dir or not os.path.isdir(output_dir):
        return None
    found = [(int(m.group(1)), name) for name in os.listdir(output_dir)
             if (m := CHECKPOINT.fullmatch(name)) and os.path.isdir(os.path.join(output_dir, name))]
    return os.path.join(output_dir, max(found)[1]) if found else None


def weight_files(folder: str) -> list[str]:
    return sorted(n for n in os.listdir(folder) if n.endswith(WEIGHTS) and os.path.isfile(os.path.join(folder, n)))


def keep_raw(folder: str):
    """Copy the weight files and configs into `lotse-raw/` once; later changes keep that first copy."""
    raw = os.path.join(folder, RAW)
    if os.path.isdir(raw):
        return
    os.makedirs(raw)
    for name in weight_files(folder) + [n for n in os.listdir(folder) if n.endswith("config.json")]:
        shutil.copy2(os.path.join(folder, name), os.path.join(raw, name))


def raw_folder(folder: str) -> str:
    """Where the weights as trained are: `lotse-raw/` when Lotse changed the checkpoint, else the folder."""
    raw = os.path.join(folder, RAW)
    return raw if os.path.isdir(raw) else folder


def record(folder: str, module: str, settings: dict, **facts):
    path = os.path.join(folder, RECORD)
    document = {"format": 1, "changes": []}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as stream:
            document = json.load(stream)
    document["changes"].append({"module": module, "settings": settings,
                                "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **facts})
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as stream:
        json.dump(document, stream, indent=2, sort_keys=True)
        stream.write("\n")
    os.replace(tmp, path)


def is_adapter(folder: str) -> bool:
    return os.path.isfile(os.path.join(folder, "adapter_config.json"))
