# tests/__init__.py - Package marker for standard-library unittest discovery.
# Test groups and opt-in environment flags are documented in docs/specification/testing.md.
"""Unit and explicitly enabled Docker integration tests."""

import atexit
from contextlib import contextmanager
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from loaf import assets

# Keep a host's /etc/loaf out of the fixtures. Layering tests set their own directory.
os.environ["LOAF_SYSTEM_CONFIG_DIR"] = ""
# An activated virtualenv shortens follow-up commands to loaf; the tests of that form set it themselves.
os.environ.pop("VIRTUAL_ENV", None)

# What a failed test keeps for the developer stays after the run.
KEPT = assets.disk_temp_dir()
# Exports and imports stage in a folder of this run, so that no test clears the leftovers of the host's own transfers.
if "TMPDIR" not in os.environ:
    _scratch = TemporaryDirectory(prefix="loaf-tests-", dir=assets.disk_temp_dir(), ignore_cleanup_errors=True)
    atexit.register(_scratch.cleanup)
    os.environ["TMPDIR"] = _scratch.name

# --- Fixture paths belong to the checkout, independently of the CLI's cwd ---
TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent.parent
DATA = assets.DATA_DIR
# What end-to-end tests keep between runs, such as the power-loss machine's image record and the browser test's models;
# loaf clean removes it.
CACHE = assets.data_path(ROOT, Path("dist/tests/cache"))


# Hermetic Git environment for tests that create temporary repositories.
def git_fixture_environment() -> dict[str, str]:
    """Run temporary repositories with their own Git configuration."""
    environment = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    for name in ("GIT_CONFIG", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS", "GIT_TEMPLATE_DIR",
                 "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE"):
        environment.pop(name, None)
    return environment


@contextmanager
def stock_defaults():
    """Keep deployment fixtures independent of the checkout's package defaults."""
    data_dir = assets.DATA_DIR

    def default_config():
        return TESTS_DIR / "fixtures/defaults" if assets.DATA_DIR == data_dir else assets.DATA_DIR / "config"

    with (patch.object(assets, "config_dir", side_effect=default_config),
          patch.object(assets, "debian_package", return_value=False),
          patch.object(assets, "system_deployment_installed", return_value=False)):
        yield


class StockDefaultsTestCase(unittest.TestCase):
    """Keep deployment fixtures independent of the checkout's package defaults."""

    # Redirect packaged assets to the test fixtures for the whole test run.
    def run(self, result=None):
        with stock_defaults():
            return super().run(result)
