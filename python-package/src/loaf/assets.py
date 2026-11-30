"""Locate deployment data, describe the installation and link the Docker project."""

import importlib.metadata
import json
import os
from pathlib import Path
import re
import sys
from tempfile import gettempdir


DATA_DIR = Path(__file__).resolve().parent / "data"
CHECKOUT_DATA = Path("python-package/src/loaf/data")
CHECKOUT_STORAGE = Path("data")
INSTALL_CACHE = Path("dist/install-cache")
LEGACY_INSTALL_CACHE = Path("install-cache")
# Only the Debian package build writes this marker into its deployment data.
DEBIAN_PACKAGE_MARKER = DATA_DIR / "debian-package"
# The release wheel and the Debian package carry the standalone executable that backups include.
STANDALONE_EXECUTABLE = DATA_DIR / "standalone/loaf"
SYSTEM_PROJECT_DIR = Path("/var/lib/loaf")
SYSTEM_CONFIG_DIR = Path("/etc/loaf")
SYSTEM_LAUNCHER = Path("/usr/bin/loaf")
SYSTEM_PACKAGE_MARKER = Path("/usr/lib/python3/dist-packages/loaf/data/debian-package")
SYSTEM_TEST_SOURCE = Path("/usr/share/loaf/verification")
DISTRIBUTION = "local-ai-ferry"


def config_dir() -> Path:
    return DATA_DIR / "config"


def disk_temp_dir() -> Path:
    """Prefer disk-backed temporary storage for large staging files."""
    if configured := os.environ.get("TMPDIR"):
        return Path(configured).resolve()
    disk = Path("/var/tmp")
    return disk if os.access(disk, os.W_OK | os.X_OK) else Path(gettempdir())


def debian_package() -> bool:
    return DEBIAN_PACKAGE_MARKER.is_file()


def system_deployment_installed() -> bool:
    """Whether the Debian launcher is installed, including when running from another channel."""
    return debian_package() or (SYSTEM_LAUNCHER.is_file() and SYSTEM_PACKAGE_MARKER.is_file())


def system_directories() -> tuple[Path, Path]:
    marker = DEBIAN_PACKAGE_MARKER if DEBIAN_PACKAGE_MARKER.is_file() else SYSTEM_PACKAGE_MARKER
    if marker.is_file():
        content = marker.read_text(encoding="utf-8")
        if content.startswith("{"):
            paths = json.loads(content)
            return Path(paths["config"]), Path(paths["data"])
    # Earlier Debian packages used a text-only marker and the standard directories.
    return SYSTEM_CONFIG_DIR, SYSTEM_PROJECT_DIR


def data_path(project: Path, relative: Path, *, checkout: bool | None = None) -> Path:
    """Locate generated data in a checkout or a portable or system deployment."""
    if checkout is None:
        checkout = (project / "python-package/pyproject.toml").is_file() and project != system_directories()[1]
    return project / CHECKOUT_STORAGE / relative.relative_to("dist") if checkout else project / relative


def deployment_path(project: Path, configured: Path) -> Path:
    """Keep a configured path working after its installer cache moves."""
    path = (project / configured.expanduser()).resolve()
    if not path.exists():
        for directory in (LEGACY_INSTALL_CACHE, INSTALL_CACHE, CHECKOUT_STORAGE / LEGACY_INSTALL_CACHE):
            old = project / directory
            if path.is_relative_to(old):
                return (data_path(project, INSTALL_CACHE) / path.relative_to(old)).resolve()
    return path


def source_checkout() -> Path | None:
    """Return the checkout when this launcher runs from its source tree."""
    root = Path(__file__).resolve().parents[3]
    return root if (root / CHECKOUT_DATA).resolve() == DATA_DIR else None


def standalone_executable() -> Path | None:
    executable = os.environ.get("LOAF_RELEASE_EXECUTABLE")
    runtime = Path(sys.base_prefix).parent
    return Path(executable) if executable and (runtime / ".loaf-release").is_file() else None


def release_version() -> str:
    try:
        return importlib.metadata.version(DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError:
        checkout = source_checkout()
        metadata = checkout / "python-package/pyproject.toml" if checkout else None
        if metadata and (match := re.search(r'(?m)^version = "([^"]+)"$', metadata.read_text(encoding="utf-8"))):
            return match[1]
        return "unknown"


def installation() -> str:
    if debian_package():
        return "Debian package"
    if (executable := standalone_executable()) is not None:
        return f"standalone executable {executable}"
    if (checkout := source_checkout()) is not None:
        return f"source checkout {checkout}"
    return "Python package"


