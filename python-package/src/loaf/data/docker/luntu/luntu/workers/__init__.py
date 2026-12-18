"""Scripts that run inside the MS-SWIFT worker image.

The runner reads their text and starts them with `python3 -I -c SOURCE`, because the worker image does not contain the
luntu package. They use the standard library and, where noted, the worker image's own packages; their inputs come from
one JSON environment variable, never from a shell.
"""

from pathlib import Path

FOLDER = Path(__file__).parent


def source(name: str) -> str:
    return (FOLDER / f"{name}.py").read_text(encoding="utf-8")
