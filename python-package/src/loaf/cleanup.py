"""Remove regenerable loaf state from the project and the user runtime cache."""

from contextlib import ExitStack
import os
import re
from typing import Callable
from pathlib import Path
import shutil
import subprocess
import tarfile
import zlib

from . import assets, config, locks, setup, transfer


STAGING_PREFIXES = (".loaf-backup-", ".loaf-restore-", ".loaf-toolkit-", ".loaf-badges-", ".loaf-bootstrap-",
                    ".loaf-terminal-key-", ".loaf-wheels-", ".loaf-docker-", ".loaf-binary-", ".loaf-link-", ".loaf-docs-",
                    ".loaf-repository-", ".loaf-download-")
FULL_PATHS = ("dist", setup.INSTALL_CACHE,
              "python-package/build", "python-package/dist")
# Full paths that an offline host cannot download again; clean asks before removing them.
OFFLINE_ONLY_PATHS = (setup.INSTALL_CACHE,)
PROTECTED_NAMES = {".git", "exports", transfer.CHECKSUMS, ".env"}
# Staged archive members inside backup and restore directories.
STAGED_MEMBERS = {Path(name).name for name in transfer.MEMBER_NAMES}
ARCHIVE_SUFFIXES = (".tar.gz", ".tgz", ".tar")
# What the end-to-end tests keep between runs: the browser workflow's models and, in NAME.image, the Docker images of the
# power-loss machine, of the browser and the test images of the worker images that Luntu can enable (the MS-SWIFT worker
# in its CPU and CUDA variants, the document preparation), which clean removes with the folder.
TEST_CACHE = Path("dist/tests/cache")
TEST_IMAGE = re.compile(r"loaf-(power-loss|workflow-browser|test-swift-cpu|test-swift-cuda|test-dataprep):[0-9a-f]{12}")


# A directory that is its own real path, not a symlink through it.
def local_directory(path: Path) -> bool:
    return path.is_dir() and path.resolve() == path


# Collect the regenerable paths of a project, honoring --full.
def project_targets(project: Path, full: bool, *, system: bool = False) -> set[Path]:
    package = project / setup.PYTHON_PACKAGE_DIR
    source = local_directory(package) and (package / "src/loaf/__init__.py").is_file()
    config_dir = project / "config"
    settings = any((config_dir / name).is_file()
                   for name in (config.LUNTU_CONFIG_NAME, config.CLI_CONFIG_NAME, "models.ini"))
    if not (system or source or settings or transfer.is_bundle(project)):
        return set()

    targets = {project / ".test-artifacts", project / "__pycache__", setup.data_path(project, TEST_CACHE)}

    # Also remove staging directories left in each known location.
    checkout_cache = setup.data_path(project, setup.INSTALL_CACHE)
    release = project / setup.RELEASE_DIR if assets.is_checkout(project) else project / "dist"
    for directory in (
        project, assets.storage_dir(project), project / "exports", assets.storage_dir(project) / "exports", project / "config", project / "dist", release,
        project / setup.INSTALL_CACHE, project / setup.PYTHON_WHEEL_DIR, project / setup.DOCKER_DEB_DIR,
        project / setup.PYTHON_RUNTIME_DIR, checkout_cache,
        setup.data_path(project, setup.PYTHON_WHEEL_DIR), setup.data_path(project, setup.DOCKER_DEB_DIR),
        setup.data_path(project, setup.PYTHON_RUNTIME_DIR),
    ):
        if local_directory(directory):
            targets.update(path for path in directory.iterdir() if path.name.startswith(STAGING_PREFIXES))

    # Walk source trees for bytecode caches, pruning protected directories.
    for directory in (project / "python-package", project / "scripts", project / setup.VENV_DIR):
        if not local_directory(directory):
            continue
        for root, folders, files in os.walk(directory):
            parent = Path(root)
            if PROTECTED_NAMES.intersection(folders + files) or transfer.is_bundle(parent):
                folders.clear()
                continue
            if "__pycache__" in folders:
                folders.remove("__pycache__")
                targets.add(parent / "__pycache__")
            targets.update(parent / name for name in files if name.endswith((".pyc", ".pyo")))

    # Remove abandoned model download temp files.
    if local_directory(project / "config"):
        for path in (project / "config").rglob("*.model.tmp.*"):
            if path.is_file() and local_directory(path.parent):
                targets.add(path)

    # --full also adds build outputs and the runtime cache.
    if full:
        targets.update(project / name for name in FULL_PATHS)
        targets.update((release, checkout_cache))
        if assets.is_checkout(project):
            targets.add(project / setup.VENV_DIR)
        dist, cache = project / "dist", project / setup.INSTALL_CACHE

        # Clean each child of dist while keeping the install cache that lives there.
        if local_directory(dist) and (cache.exists() or cache.is_symlink()):
            targets.discard(dist)
            children = list(dist.iterdir())
            if not (dist.is_mount() or transfer.is_bundle(dist)
                    or PROTECTED_NAMES.intersection(child.name for child in children)):
                targets.update(child for child in children if child != cache)
        if local_directory(package):
            targets.update(package.glob("*.egg-info"))
            if local_directory(package / "src"):
                targets.update((package / "src").glob("*.egg-info"))

    return {path for path in targets if local_directory(path.parent) and (path.exists() or path.is_symlink())}


# List the files a Git checkout tracks or would keep, used to protect them from cleanup.
def checkout_files(project: Path) -> set[Path]:
    # Walk up to the Git root; a mount or a missing root means nothing to protect.
    for folder in (project, *project.parents):
        marker = folder / ".git"
        if marker.is_file() or (marker / "HEAD").is_file() or (folder == project and marker.exists()):
            break
        if folder.is_mount():
            return set()
    else:
        return set()

    git = ["git", "-c", "core.fsmonitor=false"]
    listing = [*git, "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    entries = subprocess.check_output(listing, cwd=project)
    # git rm --cached can leave a working copy under a Git-ignored directory.
    entries += subprocess.check_output([
        *git, "diff", "--cached", "--relative", "--no-ext-diff", "--name-only", "--diff-filter=D", "-z",
    ], cwd=project)

    return {project / os.fsdecode(entry) for entry in entries.split(b"\0") if entry}


# All paths cleanup must keep: checked-out files and the settings folder.
def protected_files(project: Path, system_config: Path | None = None) -> set[Path]:
    return {*checkout_files(project), system_config or project / "config"}


# Return the first member of a gzip tar without reading the whole archive.
def first_gzipped_tar_member(path: Path) -> tarfile.TarInfo | None:
    if path.is_symlink():
        return None

    try:
        with tarfile.open(path, "r|gz") as archive:
            return archive.next()
    except (OSError, EOFError, tarfile.TarError, zlib.error):
        return None


# Recognize a loaf source archive by its name and single top-level directory.
def release_source_archive(path: Path) -> bool:
    if not (path.name.startswith("loaf-v") and path.name.endswith("-source.tar.gz")):
        return False

    first = first_gzipped_tar_member(path)
    return first is not None and first.isdir() and first.name == path.name.removesuffix("-source.tar.gz")


# Whether a path is a tar archive, by suffix or by sniffing the gzip magic.
def possible_archive(path: Path) -> bool:
    if path.name.endswith(ARCHIVE_SUFFIXES):
        return True

    if path.is_symlink() or not path.is_file():
        return False

    # An explicit --archive path can have any extension. Both backup types use gzip.
    with path.open("rb") as payload:
        gzip_magic = payload.read(2) == b"\x1f\x8b"

    return gzip_magic and first_gzipped_tar_member(path) is not None


def contains_saved_data(path: Path, runtime: Path, downloads: Path | None = None) -> bool:
    """Whether a cleanup target holds Git work, backups, credentials or a mount.

    downloads is the directory of checked runtime downloads, whose archives are not backups.
    """
    if path.name in PROTECTED_NAMES or possible_archive(path):
        return True
    if path.is_symlink() or not path.is_dir():
        return False

    def raise_walk_error(error: OSError) -> None:
        raise error

    for root, directories, filenames in os.walk(path, onerror=raise_walk_error):
        current = Path(root)
        if current.is_mount() or PROTECTED_NAMES.intersection(directories + filenames) or transfer.is_bundle(current):
            return True
        for name in filenames:
            if name in STAGED_MEMBERS and any(
                part.startswith((".loaf-backup-", ".loaf-restore-")) for part in current.parts
            ):
                continue
            # These are the pinned runtime inputs inside a private build stage, and their cached downloads.
            if current.parent == runtime and current.name.startswith(".build-") and name in (
                "python.tar.gz", "licenses.tar.gz", "payload.tar.gz",
            ):
                continue
            if current == downloads and name.endswith(".tar.gz"):
                continue
            if possible_archive(current / name) and not release_source_archive(current / name):
                return True

    return False


# The Docker images that the test cache names; a missing Docker or image leaves nothing to do.
def remove_test_images(cache: Path, *, dry_run: bool) -> None:
    for record in sorted(cache.glob("*.image")):
        try:
            image = record.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            continue
        if not TEST_IMAGE.fullmatch(image):
            continue
        if dry_run:
            print(f"Would remove the Docker image {image}")
            continue
        try:
            removed = subprocess.run(["docker", "image", "rm", image], capture_output=True).returncode == 0
        except OSError:
            removed = False
        if removed:
            print(f"Removed the Docker image {image}")


# Remove regenerable state after confirming the target is a real project (CLN-1).
def clean(project: Path, *, full: bool, dry_run: bool, confirm: Callable[[Path], bool] = lambda path: False,
          system_config: Path | None = None) -> None:
    """Remove regenerable state. confirm decides about paths an offline host cannot download again."""
    home = locks.data_home().resolve()
    runtime = home / "loaf"
    if project.is_relative_to(runtime) or runtime.is_symlink():
        raise OSError(f"Choose a local loaf runtime cache outside the selected project: {runtime}")

    if runtime.exists() and (
        not runtime.is_dir() or (hasattr(os, "geteuid") and runtime.stat().st_uid != os.geteuid())
    ):
        raise OSError(f"The loaf runtime cache must be a directory owned by this user: {runtime}")

    if not project.is_dir():
        raise FileNotFoundError(f"Project directory does not exist: {project}")

    home_exists = home.is_dir()

    # Take the locks before planning so the target set cannot change underneath.
    with ExitStack() as stack:
        if not dry_run and home_exists:
            stack.enter_context(locks.runtime_cleanup_lock(home))

        targets = project_targets(project, full, system=system_config is not None)
        if targets and not dry_run:
            stack.enter_context(locks.project_lock(project))
            targets = project_targets(project, full, system=system_config is not None)

        if home_exists and runtime.exists():
            targets.add(runtime)

        protected = protected_files(project, system_config) if targets else set()
        planned: list[Path] = []
        caches = {project / name for name in OFFLINE_ONLY_PATHS} | {setup.data_path(project, setup.INSTALL_CACHE)}
        runtime_downloads = setup.PYTHON_RUNTIME_DIR.relative_to(setup.INSTALL_CACHE)

        # Plan parents before children, skipping nested targets and anything protected.
        for path in sorted(targets, key=lambda path: (path == runtime, len(path.parts), path)):
            if not (path.exists() or path.is_symlink()) or any(path.is_relative_to(item) for item in planned):
                continue
            downloads = path / runtime_downloads if path in caches else setup.data_path(project, setup.PYTHON_RUNTIME_DIR)
            if any(item.is_relative_to(path) for item in protected) or contains_saved_data(path, runtime, downloads):
                print(f"Keep {path} (protected Git work, export, credentials or mount).")
                continue
            if path in caches:
                if dry_run:
                    print(f"Would ask before removing {path}, whose installers an offline host cannot download again")
                    continue
                if not confirm(path):
                    continue
            planned.append(path)

        for path in planned:
            if path == setup.data_path(project, TEST_CACHE):
                remove_test_images(path, dry_run=dry_run)
            # Only report on a dry run; otherwise unlink files and symlinks, remove directories.
            if dry_run:
                print(f"Would remove {path}")
            elif path.is_symlink() or not path.is_dir():
                path.unlink()
            else:
                shutil.rmtree(path)

        if full and assets.is_checkout(project) and (project / ".venv").is_dir():
            print(f"Keep {project / '.venv'}: a virtualenv of an earlier release. Remove it yourself if nothing uses it.")
        if not planned:
            print("Nothing to clean.")
        elif not dry_run:
            print(f"Removed {len(planned)} generated paths.")
