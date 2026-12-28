"""Locate deployment data, describe the installation and link the Docker project."""

import importlib.metadata
import json
import os
from pathlib import Path
import re
import stat
import sys
from tempfile import gettempdir


DATA_DIR = Path(__file__).resolve().parent / "data"
CHECKOUT_DATA = Path("python-package/src/loaf/data")
DATA_FOLDER = Path("data")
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


def is_checkout(project: Path) -> bool:
    return (project / "python-package/pyproject.toml").is_file() and project != system_directories()[1]


def storage_dir(project: Path) -> Path:
    """The data folder, which takes everything that loaf generates (CFG-9): data/ of a checkout or portable project. The
    directory of the Debian system deployment is its own data folder."""
    return project if project == system_directories()[1] else project / DATA_FOLDER


def prepare_storage(project: Path) -> Path:
    """Create the data folder of an existing project for the project's owner, and for its group in a shared project."""
    folder = storage_dir(project)
    if not folder.is_dir():
        folder.mkdir(exist_ok=True)
        info = project.stat()
        if os.name != "nt":
            if os.geteuid() == 0:
                os.chown(folder, info.st_uid, info.st_gid)
            if info.st_mode & stat.S_ISGID:
                folder.chmod(stat.S_IMODE(info.st_mode))
    return folder


def staging_dir(project: Path) -> Path:
    """Where to prepare files that a rename then puts into the project: the data folder, unless it is another disk."""
    folder = prepare_storage(project)
    return folder if folder.stat().st_dev == project.stat().st_dev else project


# Folders of the data directory: the note of a running import, and the models that Luntu exports as files.
STATE_FOLDER, MODEL_EXPORTS = "state", "model-exports"


def data_path(project: Path, relative: Path) -> Path:
    """Locate generated data. The system deployment keeps the folder dist/, which the data folder of others replaces."""
    folder = storage_dir(project)
    return project / relative if folder == project else folder / relative.relative_to("dist")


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


