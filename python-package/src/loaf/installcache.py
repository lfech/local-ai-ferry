"""The recorded SHA-256 hashes of the installer cache.

Luntu's command guard writes the cache, because it restores the installers of an export. The record is beside the cache in
the data folder, which the guard sees read-only: only loaf on the host records what it downloaded, built or imported. Setup
installs from private copies that match the record, so a package that is exchanged later is not installed.
"""

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from . import assets, locks


# Beside the cache, in dist/ of the system deployment and in the data folder of others.
RECORD = Path("dist/install-cache.json")
# What setup installs on the host. The test repository serves containers, and the build checks its Python runtimes itself.
FOLDERS = ("wheels", "deb/nvidia", "deb/docker", "deb/python", "tests")
UNRECORDED = "has no recorded hash"
ACCEPT_HINT = "Compare the hashes with those of the source, then run loaf setup --accept-cache."


# What setup reports; loaf.setup uses it under the same name.
class SetupError(ValueError):
    pass


def cache_root(project: Path) -> Path:
    return assets.data_path(project, assets.INSTALL_CACHE)


# Whether setup installs a file of the cache on the host. The name is relative to the cache.
def covered(name: str) -> bool:
    return any(name.startswith(folder + "/") for folder in FOLDERS)


# Hash a file, and copy the same bytes when a target is given. A link is refused, because its target can change.
def digest_file(path: Path, copy: Path | None = None) -> str:
    digest = sha256()
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))
    with os.fdopen(descriptor, "rb") as source, open(copy or os.devnull, "wb") as target:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
            target.write(chunk)
    return digest.hexdigest()


def load(project: Path) -> dict[str, str]:
    path = assets.data_path(project, RECORD)
    try:
        content = json.loads(path.read_bytes())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise SetupError(f"Cannot read the hashes of the installer cache in {path}: {exc}") from exc
    if not isinstance(content, dict) or not all(isinstance(value, str) for value in content.values()):
        raise SetupError(f"Cannot read the hashes of the installer cache in {path}: unexpected content.")
    return content


# Record files of the cache by the hash of their source, and forget the ones that are gone.
def record(project: Path, digests: Mapping[Path, str], *, forget: Iterable[Path] = ()) -> None:
    """Keep the hashes of files that loaf downloaded, built or imported. The keys are their paths in the cache. forget names
    files whose content was replaced by one that nobody vouches for.

    The hash comes from the source that was put into the cache, not from the cache, which may have changed since.
    In the command guard the record is read-only: what it restores stays without a hash until the host accepts it.
    """
    root = cache_root(project)
    named = {path.relative_to(root).as_posix(): digest for path, digest in digests.items()}
    gone = {path.relative_to(root).as_posix() for path in forget}
    known = {name: digest for name, digest in {**load(project), **named}.items()
             if covered(name) and name not in gone and (root / name).is_file()}
    target = assets.data_path(project, RECORD)
    try:
        with TemporaryDirectory(prefix=".loaf-hashes-", dir=target.parent) as folder:
            pending = Path(folder) / target.name
            pending.write_text(json.dumps(known, indent=0, sort_keys=True) + "\n", encoding="utf-8")
            pending.chmod(0o660 if locks.shared_directory(target.parent) else 0o644)
            pending.replace(target)
    except OSError as exc:
        if exc.errno != errno.EROFS:
            raise
        print("The installers are restored without recorded hashes, because Luntu cannot vouch for them. "
              f"{ACCEPT_HINT}", file=sys.stderr, flush=True)


# The regular files of the cache that setup can install.
def cached_files(project: Path) -> list[Path]:
    root = cache_root(project)
    return [path for folder in FOLDERS for path in sorted((root / folder).rglob("*"))
            if path.is_file() and not path.is_symlink() and not any(part.startswith(".loaf-") and part.endswith("-")
                                                                    for part in path.relative_to(root).parts[:-1])]


# Why a file does not match the record, or None when it does.
def problem(recorded: str | None, digest: str) -> str | None:
    if recorded is None:
        return UNRECORDED
    return None if recorded == digest else "differs from its recorded hash"


# The files that differ from the record or are missing in it, with the reason.
def problems(project: Path, files: Iterable[Path] | None = None) -> dict[Path, str]:
    root, known = cache_root(project), load(project)
    found = {path: problem(known.get(path.relative_to(root).as_posix()), digest_file(path))
             for path in (cached_files(project) if files is None else files)}
    return {path: reason for path, reason in found.items() if reason is not None}


def describe(found: Mapping[Path, str]) -> str:
    lines = [f"  {path} {reason}" for path, reason in sorted(found.items())[:5]]
    return "\n".join([*lines, *([f"  and {len(found) - 5} more"] if len(found) > 5 else [])])


# Private copies of the files that match the record. Hash and copy are one read, so nothing can be exchanged in between.
@contextmanager
def trusted_copies(project: Path, files: Iterable[Path], *, quiet: bool = False) -> Iterator[tuple[Path, dict[Path, str]]]:
    """Yield a private folder with a copy of each file that matches, and the files that do not with the reason.

    APT reads the copies as its own user, so the folder is readable; only this user can write it.
    """
    root, known = cache_root(project), load(project)
    with TemporaryDirectory(prefix="loaf-installers-", dir=assets.disk_temp_dir()) as name:
        folder, refused = Path(name), {}
        folder.chmod(0o755)
        for path in files:
            copy = folder / path.name
            try:
                reason = problem(known.get(path.relative_to(root).as_posix()), digest_file(path, copy))
            except OSError as exc:
                reason = f"cannot be read: {exc.strerror}"
            if reason is None:
                copy.chmod(0o644)
            else:
                refused[path] = reason
                copy.unlink(missing_ok=True)
        if refused and not quiet:
            print(f"Not used from the installer cache:\n{describe(refused)}", file=sys.stderr, flush=True)
        yield folder, refused


# The owner vouches for the current content (loaf setup --accept-cache).
def accept(project: Path) -> None:
    """Record the files without a matching hash and print them, so that the owner can compare them."""
    root = cache_root(project)
    found = problems(project)
    digests = {path: digest_file(path) for path in found}
    for path, digest in digests.items():
        print(f"{digest}  {path.relative_to(root)}  ({found[path]})")
    record(project, digests)
    print(f"Accepted {len(digests)} file(s) of {root}." if digests else f"Every installer in {root} matches its recorded hash.")
