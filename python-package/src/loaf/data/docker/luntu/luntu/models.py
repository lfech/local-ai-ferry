"""The research models below /models: folders of the model commands and downloaded snapshots below /models/hub."""

import json
import os
from pathlib import Path

HUB = "hub"


def folder_size(folder: Path) -> int:
    total = 0
    for root, _, files in os.walk(folder):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def is_download(folder: Path) -> bool:
    """A model folder of the hub folder: one that Luntu's downloader wrote (its loaf-download.json) or that holds a
    config.json. A Hugging Face cache layout (blobs, refs, datasets--*, snapshots) is no model and stays hidden."""
    if folder.name.startswith(".") or folder.is_symlink() or not folder.is_dir():
        return False
    return (folder / "config.json").is_file() or (folder / "loaf-download.json").is_file()


def model_folders(root: Path) -> list[Path]:
    """Every model folder: the direct subfolders of the root, and the subfolders of its hub folder."""
    if not root.is_dir():
        return []
    folders = []
    for entry in sorted(root.iterdir()):
        if entry.name.startswith(".") or not entry.is_dir():
            continue
        folders.extend(sorted(p for p in entry.iterdir() if is_download(p)) if entry.name == HUB else [entry])
    return folders


def describe(folder: Path, root: Path) -> dict:
    """`{name, path, model_type, size_bytes, readable, error}`; the type is config.json's until MS-SWIFT detects it (RUI-9)."""
    entry = {"name": folder.relative_to(root).as_posix(), "path": f"/models/{folder.relative_to(root).as_posix()}",
             "model_type": None, "size_bytes": folder_size(folder), "readable": True, "error": None}
    try:
        config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
        entry["model_type"] = config.get("model_type")
        if not any(folder.glob("*.safetensors")):
            raise ValueError("no safetensors weights")
    except (OSError, ValueError) as exc:
        entry.update(readable=False, error=str(exc))
    return entry


def fingerprint(folder: Path) -> tuple:
    """Changes with the files that decide a model's type and chat template."""
    changed: list[int | None] = []
    for name in ("config.json", "tokenizer_config.json", "chat_template.jinja"):
        try:
            changed.append((folder / name).stat().st_mtime_ns)
        except OSError:
            changed.append(None)
    return (folder.as_posix(), *changed)
