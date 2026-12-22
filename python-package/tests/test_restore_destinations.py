"""Offline check that config and installer restores land in the right place for every deployment type."""

from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from loaf import luntu, transfer
from tests import TESTS_DIR

WHEELS = ("aiohttp-3.11.16", "httpx-0.28.1", "open_terminal-0.17.20")
WHEEL_CACHE_CHECK = os.environ.get("RUN_OFFLINE_WHEEL_CHECK") == "1"


# RST-3, RST-5
class RestoreDestinationTests(unittest.TestCase):
    # Build one small backup of a fake checkout holding settings, placeholder wheels and the pinned requirements.
    @classmethod
    def setUpClass(cls):
        stored = patch.object(luntu, "stored_settings", return_value=None)
        stored.start()
        cls.addClassCleanup(stored.stop)
        cls.addClassCleanup(luntu.clear_settings_cache)
        cls.folder = TemporaryDirectory(prefix="loaf-destinations-")
        cls.addClassCleanup(cls.folder.cleanup)
        cls.root = Path(cls.folder.name)
        source = cls.root / "source"
        (source / "python-package/tests").mkdir(parents=True)
        (source / "python-package/pyproject.toml").write_text("", encoding="utf-8")
        (source / "python-package/tests/requirements.txt").write_text("aiohttp==3.11.16\n", encoding="utf-8")
        (source / "config/models").mkdir(parents=True)
        (source / "config/secrets").mkdir(parents=True)
        (source / "config/luntu.ini").write_text(
            "[ollama]\n[luntu]\naccounts_file = config/accounts.model\n", encoding="utf-8")
        (source / "config/models/blue.model").write_text("FROM model\n", encoding="utf-8")
        (source / "config/secrets/accounts.model").write_text("alice:hash\n", encoding="utf-8")
        (source / "config/secrets/accounts.model.passwords").write_text("alice:plain\n", encoding="utf-8")
        wheels = source / "data/install-cache/wheels"
        wheels.mkdir(parents=True)
        for name in WHEELS:
            (wheels / f"{name}-py3-none-any.whl").write_bytes(b"wheel")
        (wheels / ".loaf-test-wheel-cache.json").write_text("{}", encoding="utf-8")
        archive = cls.root / "backup.tar.gz"
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), \
                patch("loaf.transfer.toolkit_files", return_value=[]), patch("loaf.transfer.prepare_python_wheels", return_value=[]):
            transfer.backup(source, archive, lambda: None, types=("config", "installers"), config_dir=source / "config")
        cls.saved = transfer.open_archive(archive)

    # Restore quietly, as the progress output is not under test.
    def restore(self, *args, **options):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            transfer.restore(*args, self.saved, **options)

    # Assert where settings, wheels, the wheel record and the test requirements landed, without the accounts secret.
    def assert_restored(self, config_dir, install_cache):
        for path in (config_dir / "luntu.ini", config_dir / "models/blue.model",
                     install_cache / "tests/requirements.txt", install_cache / "wheels/.loaf-test-wheel-cache.json"):
            self.assertTrue(path.is_file(), path)
        for name in WHEELS:
            self.assertTrue(any((install_cache / "wheels").glob(f"{name}-*.whl")), name)
        self.assertFalse((config_dir / "secrets").exists())

    def test_source_checkout(self):
        checkout = self.root / "checkout"
        (checkout / "python-package").mkdir(parents=True)
        (checkout / "python-package/pyproject.toml").write_text("", encoding="utf-8")
        self.restore(checkout, types=("config", "installers"))
        self.assert_restored(checkout / "config", checkout / "data/install-cache")
        self.assertFalse((checkout / "dist").exists())

    def test_standalone(self):
        standalone = self.root / "standalone"
        self.restore(standalone, types=("config", "installers"))
        self.assert_restored(standalone / "config", standalone / "dist/install-cache")

    def test_system_debian(self):
        project, config = self.root / "system-var", self.root / "system-etc"
        config.mkdir()
        self.restore(project, types=("config", "installers"), system=True,
                         configuration=((), config, "loaf"))
        self.assert_restored(config, project / "dist/install-cache")
        self.assertFalse((project / "config").exists())


# The old live restore check's offline resolution against the checkout's real wheel cache (RST-3, RST-5).
@unittest.skipUnless(WHEEL_CACHE_CHECK, "Set RUN_OFFLINE_WHEEL_CHECK=1 to resolve the restored real wheel cache offline.")
class OfflineWheelRestoreTests(unittest.TestCase):
    # Resolve one restored test requirements file from its restored wheels with no index or network.
    def resolve(self, install_cache):
        wheels = install_cache / "wheels"
        result = subprocess.run([
            sys.executable, "-m", "pip", "install", "--dry-run", "--no-index", "--find-links", str(wheels),
            "--requirement", str(install_cache / "tests/requirements.txt"),
        ], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr[-1000:])

    def test_restored_real_wheel_cache_resolves_offline(self):
        with TemporaryDirectory(prefix="loaf-real-destinations-") as folder, \
                patch.object(luntu, "stored_settings", return_value=None):
            root = Path(folder)
            archive = root / "backup.tar.gz"
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), \
                    patch("loaf.transfer.toolkit_files", return_value=[]), \
                    patch("loaf.transfer.prepare_python_wheels", return_value=[]):
                transfer.backup(TESTS_DIR, archive, lambda: None, types=("config", "installers"),
                                config_dir=TESTS_DIR / "fixtures/defaults")
            saved = transfer.open_archive(archive)
            for label, layout in (("source", "checkout"), ("standalone", "standalone"), ("debian", "system")):
                with self.subTest(label=label):
                    project = root / layout
                    options = {}
                    if layout == "checkout":
                        (project / "python-package").mkdir(parents=True)
                        (project / "python-package/pyproject.toml").write_text("", encoding="utf-8")
                        config_dir, cache = project / "config", project / "data/install-cache"
                    elif layout == "standalone":
                        config_dir, cache = project / "config", project / "dist/install-cache"
                    else:
                        config_dir = root / "system-etc"
                        config_dir.mkdir(exist_ok=True)
                        options = {"system": True, "configuration": ((), config_dir, "loaf")}
                        cache = project / "dist/install-cache"
                    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                        transfer.restore(project, saved, types=("config", "installers"), **options)
                    self.assertTrue((config_dir / "luntu.ini").is_file())
                    self.assertTrue((cache / "tests/requirements.txt").is_file())
                    self.resolve(cache)


if __name__ == "__main__":
    unittest.main()
