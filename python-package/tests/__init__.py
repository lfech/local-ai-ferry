# tests/__init__.py - Package marker for standard-library unittest discovery.
# Test groups and opt-in environment flags are documented in docs/specification/testing.md.
"""Unit and explicitly enabled Docker integration tests."""

import os
from pathlib import Path
import unittest
from unittest.mock import patch

from loaf import assets

# Keep a host's /etc/loaf out of the fixtures. Layering tests set their own directory.
os.environ["LOAF_SYSTEM_CONFIG_DIR"] = ""
# An activated virtualenv shortens follow-up commands to loaf; the tests of that form set it themselves.
os.environ.pop("VIRTUAL_ENV", None)

# --- Fixture paths belong to the checkout, independently of the CLI's cwd ---
TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent.parent
DATA = ROOT / "python-package/src/loaf/data"


class StockDefaultsTestCase(unittest.TestCase):
    """Keep deployment fixtures independent of the checkout's package defaults."""

    def run(self, result=None):
        data_dir = assets.DATA_DIR

        def default_config():
            return TESTS_DIR / "fixtures/defaults" if assets.DATA_DIR == data_dir else assets.DATA_DIR / "config"

        with (patch.object(assets, "config_dir", side_effect=default_config),
              patch.object(assets, "system_deployment_installed", return_value=False)):
            return super().run(result)
