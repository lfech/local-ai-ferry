# tests/__init__.py - Package marker for standard-library unittest discovery.
# Test groups and opt-in environment flags are documented in docs/specification/testing.md.
"""Unit and explicitly enabled Docker integration tests."""

import os
from pathlib import Path

# Keep a host's /etc/loaf out of the fixtures. Layering tests set their own directory.
os.environ["LOAF_SYSTEM_CONFIG_DIR"] = ""
# An activated virtualenv shortens follow-up commands to loaf; the tests of that form set it themselves.
os.environ.pop("VIRTUAL_ENV", None)

# --- Fixture paths belong to the checkout, independently of the CLI's cwd ---
TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent.parent
DATA = ROOT / "python-package/src/loaf/data"
# Large temporary files of the Docker tests stay on disk; loaf clean removes the directory.
ARTIFACTS = ROOT / ".test-artifacts"
