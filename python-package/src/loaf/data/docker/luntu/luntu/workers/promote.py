"""Create, discard and finish the hidden staging folder of a research model promotion.

The helper runs without a network and without a GPU; the models volume is mounted at /models. It only creates its own
hidden staging folder, and on success renames it to the new model folder, refusing an existing model. The worker
writes only the staging folder (G4).
"""

import json
import os
from pathlib import Path
import posixpath
import re
import shutil
import sys
from typing import NoReturn

NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
STAGING = re.compile(r"\.promote-[a-z0-9][a-z0-9._-]{0,63}")


def fail(message: str) -> NoReturn:
    print(f"error: {' '.join(str(message).split())}", file=sys.stderr)
    sys.exit(1)


def folder(value, what: str) -> Path:
    if not isinstance(value, str) or "\0" in value or not value.startswith("/"):
        fail(f"{what} must be an absolute path")
    if posixpath.normpath(value) != value or value == "/" or ".." in value.split("/"):
        fail(f"{what} must be a normalized path below /")
    return Path(value)


def names(request: dict) -> tuple[Path, str, str]:
    root, staging, name = (folder(request.get("root"), "root"), request.get("staging"), request.get("name"))
    if not isinstance(staging, str) or not STAGING.fullmatch(staging):
        fail("staging must be a .promote-NAME folder")
    if not isinstance(name, str) or not NAME.fullmatch(name) or name == "hub":
        fail("name must be a new research model name")
    if root.is_symlink() or not root.is_dir():
        fail(f"{root} is not a folder")
    return root, staging, name


def remove(path: Path):
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)
    elif os.path.lexists(path):
        path.unlink()


def prepare(request: dict):
    root, staging, name = names(request)
    final, current = root / name, root / staging
    if os.path.lexists(final):
        fail(f"research model {name!r} already exists")
    if os.path.lexists(current):
        remove(current)
    current.mkdir()
    # The worker runs as user 1000 and may write only this staging folder.
    os.chmod(current, 0o777)
    print(json.dumps({"staging": staging, "ready": True}))


def discard(request: dict):
    root, staging, _ = names(request)
    current = root / staging
    found = os.path.lexists(current)
    if found:
        remove(current)
    print(json.dumps({"discarded": found}))


def finish(request: dict):
    root, staging, name = names(request)
    current, final = root / staging, root / name
    if current.is_symlink() or not current.is_dir() or not any(current.iterdir()):
        fail(f"staging folder {current} is empty or missing")
    if os.path.lexists(final):
        fail(f"research model {name!r} already exists")
    os.chmod(current, 0o755)
    os.replace(current, final)
    print(json.dumps({"name": name, "model": f"/models/{name}"}))


def main():
    try:
        raw = os.environ.get("LOAF_LUNTU_PROMOTE")
        if not raw:
            fail("LOAF_LUNTU_PROMOTE is missing")
        try:
            request = json.loads(raw)
        except ValueError:
            fail("LOAF_LUNTU_PROMOTE is not JSON")
        if not isinstance(request, dict):
            fail("LOAF_LUNTU_PROMOTE must be a JSON object")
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
