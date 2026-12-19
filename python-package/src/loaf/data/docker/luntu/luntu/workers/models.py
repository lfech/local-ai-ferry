"""Rename one research model folder below /models and keep its loaf-model.json name in step."""

import json
import os
from pathlib import Path
import sys

ROOT = Path("/models")


def fail(message):
    print(f"error: {message}", flush=True)
    sys.exit(1)


def checked(relative):
    if not isinstance(relative, str) or not relative or relative.startswith("/"):
        fail("the model path must be relative to /models")
    parts = Path(relative).parts
    if any(part in ("", ".", "..") or part.startswith(".") for part in parts):
        fail(f"unsafe model path {relative!r}")
    return ROOT.joinpath(*parts)


def main():
    request = json.loads(os.environ.get("LOAF_LUNTU_MODELS") or "{}")
    old, new = checked(request.get("old")), checked(request.get("new"))
    if old == new:
        print(json.dumps({"renamed": request["old"], "to": request["new"]}), flush=True)
        return
    if old.is_symlink() or not old.is_dir():
        fail(f"no such research model {request.get('old')!r}")
    if os.path.lexists(new):
        fail(f"a research model named {request.get('new')!r} already exists")
    new.parent.mkdir(parents=True, exist_ok=True)
    old.rename(new)
    record = new / "loaf-model.json"
    if record.is_file():
        try:
            data = json.loads(record.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "name" in data:
                data["name"] = request["new"]
                temporary = new / ".loaf-model.json.part"
                temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                os.replace(temporary, record)
        except (OSError, ValueError):
            pass
    print(json.dumps({"renamed": request["old"], "to": request["new"]}), flush=True)


if __name__ == "__main__":
    main()
