# __init__.py - Package namespace for the loaf launcher.
# Command registration and version metadata live in python-package/pyproject.toml.

"""Ollama/WebUI offline preparation and inference launcher."""

import sys

# --- Ctrl+C --- (OUT-4)
# Here and not in cli.py, because loading the modules takes a moment in which Ctrl+C would show a traceback as well.
def _uncaught(kind, exc, trace) -> None:
    problem = exc
    while problem is not None and not isinstance(problem, KeyboardInterrupt):
        problem = problem.__context__
    if problem is None:
        sys.__excepthook__(kind, exc, trace)
    else:
        print("\nInterrupted.", file=sys.stderr)


sys.excepthook = _uncaught
