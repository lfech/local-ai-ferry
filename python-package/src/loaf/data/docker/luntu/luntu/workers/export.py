"""Prepare, discard and finish the pending export folder of one export job.

The input is the JSON in LOAF_LUNTU_EXPORT. The helper runs without network and without a GPU; the training volume is
mounted at /runs/exports, beside ui/ read-only (or at /exports for finish), and it never touches ui/, the models or any other
export folder than the job's own pending and final folder (RUI-17, EXP-5).
"""

import hashlib
import json
import os
from pathlib import Path
import posixpath
import shutil
import sys


def fail(message: str):
    text = " ".join(str(message).split())
    print(f"error: {text}", file=sys.stderr)
    sys.exit(1)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def plain_name(value, what: str) -> str:
    if (not isinstance(value, str) or not value or value in (".", "..") or "/" in value or "\\" in value
            or "\0" in value or any(ord(char) < 32 for char in value)):
        fail(f"{what} is not a plain folder name")
    return value


def root_folder(value) -> Path:
    if not isinstance(value, str) or "\0" in value or not value.startswith("/"):
        fail("root must be an absolute path")
    if posixpath.normpath(value) != value or value == "/" or ".." in value.split("/"):
        fail("root must be a normalized path below /")
    return Path(value)


def names(request: dict) -> tuple[Path, str, str]:
    root = root_folder(request.get("root"))
    pending = plain_name(request.get("pending"), "pending")
    folder = plain_name(request.get("folder"), "folder")
    if pending != f".pending-{folder}":
        fail("pending must be .pending-<folder>")
    return root, pending, folder


def remove_path(path: Path):
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)
    elif os.path.lexists(path):
        path.unlink()


def matches(path: Path, expected: dict) -> bool:
    size = expected.get("size")
    sha = expected.get("sha256")
    if isinstance(size, bool) or not isinstance(size, int) or not isinstance(sha, str):
        return False
    if path.is_symlink() or not path.is_file():
        return False
    try:
        return path.stat().st_size == size and sha256(path) == sha
    except OSError:
        return False


def finished(folder: Path, checkpoint: str | None, quantization: str, template, model: str | None = None) -> bool:
    """Whether folder holds a complete export manifest for this checkpoint or research model, quantization and GGUF."""
    if folder.is_symlink() or not folder.is_dir():
        return False
    try:
        manifest = json.loads((folder / "export-manifest.json").read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            return False
        if model is not None:
            source = manifest["model"]
            if not isinstance(source, dict) or source.get("path") != model:
                return False
            expected_template = template
        else:
            source = manifest["checkpoint"]
            if not isinstance(source, dict) or (checkpoint is not None and source.get("path") != checkpoint):
                return False
            arguments = source.get("args") or {}
            if not isinstance(arguments, dict):
                return False
            expected_template = template or arguments.get("template")
        if manifest.get("quantization") != quantization:
            return False
        if manifest.get("template") != expected_template:
            return False
        gguf = manifest["gguf"]
        if not isinstance(gguf, dict) or gguf.get("file") != "model.gguf":
            return False
        return matches(folder / "model.gguf", gguf)
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return False


def source_of(request: dict) -> tuple[str | None, str | None]:
    checkpoint, model = request.get("checkpoint"), request.get("model")
    if (isinstance(checkpoint, str) and checkpoint) == (isinstance(model, str) and model):
        fail("give exactly one of checkpoint or model")
    return (checkpoint, None) if isinstance(checkpoint, str) and checkpoint else (None, model)


def prepare(request: dict):
    root, pending, folder = names(request)
    checkpoint, model = source_of(request)
    quantization = request.get("quantization") or "Q8_0"
    template = request.get("template")
    if root.is_symlink() or (os.path.lexists(root) and not root.is_dir()):
        fail(f"{root} is not a folder")
    root.mkdir(parents=True, exist_ok=True)

    # Only stale pending folders are removed; finished exports, .old-* leftovers and every other entry stay.
    for entry in list(root.iterdir()):
        if entry.name.startswith(".pending-") and entry.name != pending:
            remove_path(entry)

    current = root / pending
    if finished(current, checkpoint, quantization, template, model):
        print(json.dumps({"reuse": True}))
        return
    if os.path.lexists(current):
        remove_path(current)
    current.mkdir()
    print(json.dumps({"reuse": False}))


def discard(request: dict):
    root, pending, folder = names(request)
    current = root / pending
    kept = removed = False
    if os.path.lexists(current):
        checkpoint, model = (request.get("checkpoint"), None) if request.get("checkpoint") else (None, request.get("model"))
        if finished(current, checkpoint, request.get("quantization") or "Q8_0", request.get("template"), model):
            kept = True
        else:
            remove_path(current)
            removed = True
    print(json.dumps({"discarded": removed, "kept": kept}))


def require_directory(path: Path, what: str):
    if path.is_symlink() or not path.is_dir():
        fail(f"{what} {path} is not a folder")


def finish(request: dict):
    root, pending, folder = names(request)
    require_directory(root, "root")
    pending_path, final_path, old_path = root / pending, root / folder, root / f".old-{folder}"
    has_pending, has_final, has_old = (os.path.lexists(pending_path), os.path.lexists(final_path),
                                      os.path.lexists(old_path))

    if has_pending:
        require_directory(pending_path, "pending export")
        if has_final:
            require_directory(final_path, "export")
            if has_old:
                remove_path(old_path)
            os.replace(final_path, old_path)
        os.replace(pending_path, final_path)
        if os.path.lexists(old_path):
            remove_path(old_path)
        print(json.dumps({"folder": folder, "saved": True}))
        return

    if has_final:
        require_directory(final_path, "export")
        if has_old:
            remove_path(old_path)
        print(json.dumps({"folder": folder, "already": True}))
        return

    if has_old:
        require_directory(old_path, "old export")
        os.replace(old_path, final_path)
        print(json.dumps({"folder": folder, "restored": True}))
        return

    fail(f"no pending export {pending_path} or final export {final_path}")


def main():
    try:
        raw = os.environ.get("LOAF_LUNTU_EXPORT")
        if not raw:
            fail("LOAF_LUNTU_EXPORT is missing")
        try:
            request = json.loads(raw)
        except ValueError:
            fail("LOAF_LUNTU_EXPORT is not JSON")
        if not isinstance(request, dict):
            fail("LOAF_LUNTU_EXPORT must be a JSON object")
        action = request.get("action")
        if action == "prepare":
            prepare(request)
        elif action == "discard":
            discard(request)
        elif action == "finish":
            finish(request)
        else:
            fail(f"unknown action {action!r}")
    except SystemExit:
        raise
    except Exception as exc:
        fail(str(exc))


if __name__ == "__main__":
    main()
