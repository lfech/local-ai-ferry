"""Live check: config and installer restore destinations for every deployment type.

Builds one real backup from this checkout and restores it into a source
checkout, a standalone deployment and a system (Debian) deployment. It asserts
where settings, wheels and test requirements land and that each restored
installer cache resolves the test requirements offline.

Run from the checkout: .venv/bin/python python-package/tests/restore_destinations_check.py
"""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python-package"))

from loaf import transfer  # noqa: E402

WHEELS = ("aiohttp-3.11.16", "httpx-0.28.1", "open_terminal-0.17.20")


# Verify every restore destination and that its cached wheels resolve offline.
def assert_restored(label, project, config_dir, install_cache):
    checks = {
        "settings": config_dir / "config.ini",
        "test requirements": install_cache / "tests/requirements.txt",
        "wheel record": install_cache / "wheels/.loaf-test-wheel-cache.json",
    }
    for description, path in checks.items():
        if not path.exists():
            raise SystemExit(f"{label}: missing {description} at {path}")
    wheels = install_cache / "wheels"
    for name in WHEELS:
        if not any(wheels.glob(f"{name}-*.whl")):
            raise SystemExit(f"{label}: missing wheel {name} in {wheels}")
    # Every restored cache must satisfy the pinned requirements without network.
    result = subprocess.run([
        sys.executable, "-m", "pip", "install", "--dry-run", "--no-index", "--find-links", str(wheels),
        "--requirement", str(install_cache / "tests/requirements.txt"),
    ], capture_output=True, text=True)
    if result.returncode:
        raise SystemExit(f"{label}: offline resolve failed\n{result.stderr[-1000:]}")
    print(f"OK {label}")
    print(f"   settings    -> {config_dir / 'config.ini'}")
    print(f"   installers  -> {wheels} (+ tests/requirements.txt), offline-resolvable")


# Build one backup, then restore it into each supported deployment layout.
def main():
    with TemporaryDirectory(prefix="loaf-destinations-") as folder:
        root = Path(folder)
        archive = root / "backup.tar.gz"
        with patch("loaf.transfer.toolkit_files", return_value=[]), \
                patch("loaf.transfer.prepare_python_wheels", return_value=[]):
            transfer.backup(ROOT, archive, lambda: None, types=("config", "installers"),
                            config_dir=ROOT / "config")
        saved = transfer.open_archive(archive)

        checkout = root / "checkout"
        (checkout / "python-package").mkdir(parents=True)
        (checkout / "python-package/pyproject.toml").write_text("", encoding="utf-8")
        transfer.restore(checkout, saved, types=("config", "installers"))
        assert_restored("source checkout", checkout, checkout / "config", checkout / "data/install-cache")

        standalone = root / "standalone"
        transfer.restore(standalone, saved, types=("config", "installers"))
        assert_restored("standalone", standalone, standalone / "config", standalone / "dist/install-cache")

        system_project = root / "system-var"
        system_config = root / "system-etc"
        system_config.mkdir()
        transfer.restore(system_project, saved, types=("config", "installers"), system=True,
                         configuration=((), system_config, "loaf"))
        assert_restored("system/Debian", system_project, system_config, system_project / "dist/install-cache")


# Standalone entry point for the restore destination check.
if __name__ == "__main__":
    main()
