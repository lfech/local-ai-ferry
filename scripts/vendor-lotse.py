#!/usr/bin/env python3
"""Vendor one Lotse release into loaf's package data and pin it (LTS-2).

Usage: scripts/vendor-lotse.py SOURCE

SOURCE is the `lotse` package folder of a Lotse checkout (python-package/src/lotse). The script reads it only: it
copies its Python files into python-package/src/loaf/data/lotse/lotse/, replacing what was there, and writes
python-package/src/loaf/data/lotse/release.json with the version (`__version__` of lotse/__init__.py), the MS-SWIFT
version that the release is tested with (`SWIFT` of lotse/manifest.py), the number of files and their SHA-256
(`loaf.lotse.tree_digest`). Both values are read with `ast`, never by running the source. The same SOURCE gives the
same files and the same pin; `source` records the checkout's commit and whether it had uncommitted changes, which the
digest does not depend on.
"""

import argparse
import ast
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python-package" / "src"))

from loaf import lotse  # noqa: E402


def literal(path: Path, name: str) -> str:
    """The string literal assigned to `name` at the top level of a Python file."""
    for node in ast.parse(path.read_text(encoding="utf-8"), filename=str(path)).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            value = ast.literal_eval(node.value)
            if isinstance(value, str):
                return value
    raise SystemExit(f"{path} assigns no string {name}")


def git(source: Path, *arguments: str) -> str | None:
    result = subprocess.run(["git", "-C", str(source), *arguments], capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path, help="the lotse package folder of a Lotse checkout")
    source = parser.parse_args().source.resolve()
    if not (source / "__init__.py").is_file() or not (source / "manifest.py").is_file():
        raise SystemExit(f"{source} is no lotse package folder: it needs __init__.py and manifest.py")
    files = lotse.package_files(source)
    target = lotse.PACKAGE_DIR
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".lotse-", dir=target.parent))
    try:
        for name in files:
            (staging / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, staging / name)
        if target.exists():
            shutil.rmtree(target)
        staging.rename(target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    status = git(source, "status", "--porcelain", "--", ".")
    pin = {"format": 1, "name": "lotse", "version": literal(source / "__init__.py", "__version__"),
           "swift": literal(source / "manifest.py", "SWIFT"), "sha256": lotse.tree_digest(target), "files": len(files),
           "source": {"commit": git(source, "rev-parse", "HEAD"), "modified": bool(status) if status is not None else None}}
    lotse.PIN_FILE.write_text(json.dumps(pin, indent=2) + "\n", encoding="utf-8")
    print(f"Lotse {pin['version']} for MS-SWIFT {pin['swift']}: {pin['files']} files, SHA-256 {pin['sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
