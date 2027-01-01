"""Hash locks of the released packages that images build from (GEN-6): MCPO, Docling, Data-Juicer and gitleaks.

The shipped release of each builds offline from the lock that ships with loaf. Another release is locked once, online, in
a disposable build and kept in the settings folder, where offline builds and the config export find it again."""

from collections.abc import Sequence
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from . import assets, basepull, config, store


class LockError(RuntimeError):
    """A release without a usable lock."""


@dataclass(frozen=True)
class Lock:
    id: str
    label: str
    # The field of Settings with the release, the folder with its Dockerfile, and the Dockerfile's re-lock target.
    field: str
    folder: str
    target: str
    arg: str
    # The lock that ships, the name in the settings folder, and the line that fixes a release: group 1 is the release.
    shipped: str
    stored: str
    pin: re.Pattern
    # The command that re-locks, for messages, and the file that the re-lock stage produces.
    command: str
    produced: str
    header: str

    @property
    def shipped_version(self) -> str:
        return getattr(config.Settings(), self.field)

    @property
    def directory(self) -> Path:
        return assets.DATA_DIR / "docker" / self.folder


def _pip_pin(package: str) -> re.Pattern:
    return re.compile(rf"^{re.escape(package)}==([0-9][0-9.]*) \\$", re.MULTILINE)


_COMPILE = "uv pip compile - --python-version 3.13 --python-platform x86_64-manylinux_2_35 --generate-hashes"
LOCKS = {lock.id: lock for lock in (
    Lock("mcpo", "MCPO", "mcpo_version", "mcpo", "relock", "MCPO_VERSION", "requirements.txt", "mcpo.lock",
         _pip_pin("mcpo"), "loaf upgrade mcpo", "requirements.txt",
         "# MCPO {version} with every dependency by version and hash, locked by loaf with:\n"
         "# echo mcpo==VERSION | uv pip compile - --universal --python-version 3.15 --generate-hashes --no-header "
         "--no-annotate\n"),
    Lock("docling", "Docling", "docling_version", "dataprep", "relock-docling", "DOCLING_VERSION",
         "requirements-docling.txt", "docling.lock", _pip_pin("docling"), "loaf upgrade dataprep", "lock.txt",
         "# Docling {version} with every dependency by version and hash, locked by loaf with:\n"
         f"# (echo docling==VERSION; the other lines of docling.in) | {_COMPILE} --no-header --no-annotate\n"),
    Lock("datajuicer", "Data-Juicer", "datajuicer_version", "dataprep", "relock-datajuicer", "DATAJUICER_VERSION",
         "requirements-datajuicer.txt", "datajuicer.lock", _pip_pin("py-data-juicer"), "loaf upgrade dataprep",
         "lock.txt",
         "# Data-Juicer {version} with every dependency by version and hash, locked by loaf with:\n"
         f"# (echo py-data-juicer==VERSION; the other lines of datajuicer.in) | {_COMPILE} --no-header --no-annotate\n"),
    # The checksum of the release comes from its published checksums file.
    Lock("gitleaks", "gitleaks", "gitleaks_version", "dataprep", "relock-gitleaks", "GITLEAKS_VERSION", "gitleaks.lock",
         "gitleaks.lock", re.compile(r"^gitleaks ([0-9][0-9.]*) sha256:[0-9a-f]{64}$", re.MULTILINE),
         "loaf upgrade dataprep", "lock.txt",
         "# gitleaks {version}: the SHA-256 of its linux_x64 archive from the checksums file of the release.\n"),
)}
STORED = tuple(lock.stored for lock in LOCKS.values())


# The release that a lock file fixes, or None for a file that is no lock.
def locked_version(lock: Lock, path: Path) -> str | None:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    found = lock.pin.search(text)
    return found[1] if found and "sha256:" in text else None


# The SHA-256 of the gitleaks release that a lock names.
def gitleaks_sha256(path: Path) -> str:
    found = re.search(r"sha256:([0-9a-f]{64})$", path.read_text(encoding="utf-8"), re.MULTILINE)
    if found is None:
        raise ValueError(f"{path} names no SHA-256 for gitleaks")
    return found[1]


# The lock file of a release: the shipped one, or the settings folder's. Returns (folder, file name) or None.
def lock_for(lock: Lock, version: str, layer_dirs: Sequence[Path]) -> tuple[Path, str] | None:
    if version == lock.shipped_version:
        return lock.directory, lock.shipped
    stored = config.select_file(layer_dirs, lock.stored)
    return (stored.parent, stored.name) if locked_version(lock, stored) == version else None


# Resolve a release with hashes in a disposable build of the pinned Python and uv images; it needs the internet and
# writes nothing but the lock, atomically, so a failure leaves the settings folder unchanged.
def relock(lock: Lock, version: str, config_dir: Path, base: str | None = None) -> Path:
    destination = config_dir / lock.stored
    if store.ENVIRONMENT in os.environ:  # in Luntu's command guard, which has no route to a registry
        references = basepull.bases((lock.directory / "Dockerfile").read_text(encoding="utf-8"), lock.target,
                                    {"PYTHON_IMAGE": base} if base else {})
        try:
            basepull.pull(references, lambda command: subprocess.run(command, check=True, capture_output=True), basepull.present)
        except (OSError, subprocess.CalledProcessError) as exc:
            raise LockError(f"The base images to lock {lock.label} {version} could not be pulled: {exc}") from None
    with TemporaryDirectory(prefix=f"loaf-{lock.id}-lock-") as scratch:
        command = ["docker", "build", "--target", lock.target, "--build-arg", f"{lock.arg}={version}",
                   *(("--build-arg", f"PYTHON_IMAGE={base}") if base else ()), "--output", f"type=local,dest={scratch}",
                   "--quiet", str(lock.directory)]
        try:
            result = subprocess.run(command, capture_output=True, text=True, check=False,
                                    env={**os.environ, "DOCKER_BUILDKIT": "1"})
        except OSError as exc:
            raise LockError(f"Docker is not available to lock {lock.label} {version}: {exc}") from None
        produced = Path(scratch) / lock.produced
        if result.returncode or locked_version(lock, produced) != version:
            tail = (result.stderr or result.stdout).strip().splitlines()[-3:]
            raise LockError(f"{lock.label} {version} could not be locked (is it a published version, and is the "
                            f"internet reachable?): {' '.join(tail)}")
        config_dir.mkdir(parents=True, exist_ok=True)
        partial = destination.with_name(destination.name + ".partial")
        partial.write_text(lock.header.format(version=version) + produced.read_text(encoding="utf-8"), encoding="utf-8")
        os.replace(partial, destination)
    return destination


# The lock for a release: found, made online, or a refusal that names the command.
def ensure_lock(lock: Lock, version: str, layer_dirs: Sequence[Path], config_dir: Path, *, online: bool,
                base: str | None = None) -> tuple[Path, str]:
    found = lock_for(lock, version, layer_dirs)
    if found is not None:
        return found
    if not online:
        raise LockError(f"{lock.label} {version} has no hash lock in {config_dir / lock.stored}, and locking needs the "
                        f"internet. Run 'loaf run online', then '{lock.command}', or set [images] {lock.field} = "
                        f"{lock.shipped_version}, the shipped version.")
    return relock(lock, version, config_dir, base).parent, lock.stored
