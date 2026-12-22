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


# Directory holding the packaged default configuration; tests may point subprocesses at isolated defaults.
def config_dir() -> Path:
    if configured := os.environ.get("LOAF_PACKAGE_CONFIG_DIR"):
        return Path(configured)

    return DATA_DIR / "config"


def disk_temp_dir() -> Path:
    """Prefer disk-backed temporary storage for large staging files."""
    if configured := os.environ.get("TMPDIR"):
        return Path(configured).resolve()

    disk = Path("/var/tmp")
    return disk if os.access(disk, os.W_OK | os.X_OK) else Path(gettempdir())


# True when running from the Debian package's deployment data.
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
    """Resolve a configured path inside the project."""
    return (project / configured.expanduser()).resolve()


def source_checkout() -> Path | None:
    """Return the checkout when this launcher runs from its source tree."""
    root = Path(__file__).resolve().parents[3]
    return root if (root / CHECKOUT_DATA).resolve() == DATA_DIR else None


def standalone_executable() -> Path | None:
    # Only trust the variable when the runtime carries the release marker.
    executable = os.environ.get("LOAF_RELEASE_EXECUTABLE")
    runtime = Path(sys.base_prefix).parent
    return Path(executable) if executable and (runtime / ".loaf-release").is_file() else None


def release_version() -> str:
    """The checkout's pyproject.toml version, which a pull changes before setup reinstalls, else the package metadata."""
    checkout = source_checkout()
    metadata = checkout / "python-package/pyproject.toml" if checkout else None
    if metadata and metadata.is_file() and (
            match := re.search(r'(?m)^version = "([^"]+)"$', metadata.read_text(encoding="utf-8"))):
        return match[1]

    try:
        return importlib.metadata.version(DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError:
        # The Luntu image carries only the package tree, not its metadata: the build writes this version file.
        version_file = DATA_DIR / "version"
        if version_file.is_file():
            version = version_file.read_text(encoding="utf-8").strip()
            if version:
                return version
        return "unknown"


# GEN-3
def installation() -> str:
    # Name the channel that provides this launcher, most specific first.
    if debian_package():
        return "Debian package"

    if (executable := standalone_executable()) is not None:
        return f"standalone executable {executable}"

    if (checkout := source_checkout()) is not None:
        return f"source checkout {checkout}"

    return "Python package"


