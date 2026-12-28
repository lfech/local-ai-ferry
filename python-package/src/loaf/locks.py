"""Coordinate project changes and shared runtime cleanup."""

from contextlib import contextmanager, suppress
import errno
import os
from pathlib import Path
import shutil
import stat
from tempfile import TemporaryDirectory
from typing import Any, Iterator

from . import assets


PROJECT_LOCK = ".run.lock"
RUNTIME_LOCK = ".loaf-runtime.lock"
# Every loaf user needs Docker access, so this group shares the system deployment and the project locks.
SHARED_GROUP = "docker"


class AlreadyRunningError(RuntimeError):
    """Another process holds a lock needed by the command."""


# Resolve XDG_DATA_HOME, falling back to the user's standard data directory.
def data_home() -> Path:
    configured = Path(os.environ.get("XDG_DATA_HOME") or ".")

    return configured if configured.is_absolute() else Path.home() / ".local/share"


def shared_directory(path: Path) -> bool:
    """A setgid directory, such as the system deployment's, shares its files with the directory's group."""
    return os.name != "nt" and path.is_dir() and bool(path.stat().st_mode & stat.S_ISGID)


# Open and exclusively lock a regular file; refuse symlinks and special files (LCH-1).
@contextmanager
def lock_file(path: Path, message: str) -> Iterator[int]:
    # Do not follow symlinks or open special files when taking a lock.
    if path.is_symlink():
        raise OSError(f"Lock file must be a regular file: {path}")

    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    shared = shared_directory(path.parent)

    read_only = False
    try:
        try:
            descriptor = os.open(path, flags | getattr(os, "O_BINARY", 0), 0o660 if shared else 0o600)
        except OSError as exc:
            # A lock needs only an existing file that this user can read. The command guard sees the project read-only
            # (RUI-10), and with fs.protected_regular=2, Debian's default, Linux refuses O_CREAT for another user's file in
            # a shared sticky directory, such as the system deployment's, whatever the file's mode is.
            if exc.errno not in (errno.EROFS, errno.EACCES) or os.name == "nt":
                raise
            read_only = True
            try:
                descriptor = os.open(path, flags & ~(os.O_RDWR | os.O_CREAT) | os.O_RDONLY)
            except FileNotFoundError:
                if exc.errno == errno.EACCES:
                    raise exc from None
                raise OSError(f"The lock file {path} is missing. Create it on the host with: loaf run luntu") from None
    except PermissionError as exc:
        if not path.is_file():
            raise
        raise PermissionError(f"Cannot open the lock file {path}, which belongs to UID {path.stat().st_uid}. Run loaf "
                              f"as that user, or give the file to your user: sudo chown {os.getuid()} {path}") from exc
    try:
        info = os.fstat(descriptor)

        # Reject anything but a regular file with a single link, to avoid shared or special files.
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise OSError(f"Lock file must be a regular file: {path}")
        if info.st_uid == os.geteuid() and not read_only:
            share_with_group(descriptor, info, shared)

        # Windows locks one byte through msvcrt; POSIX systems use flock.
        if os.name == "nt":
            import msvcrt
            locking: Any = msvcrt  # Its members exist on Windows only.

            if info.st_size == 0:
                os.write(descriptor, b"0")
            os.lseek(descriptor, 0, os.SEEK_SET)
            try:
                locking.locking(descriptor, locking.LK_NBLCK, 1)
            except OSError as exc:
                raise AlreadyRunningError(message) from exc
        else:
            exclusive_lock(descriptor, message)

        yield descriptor
    finally:
        os.close(descriptor)

    # Closing releases ownership. Keep the file so waiters share its inode.


def share_with_group(descriptor: int, info: os.stat_result, shared: bool) -> None:
    """Let the other members of the shared group, and the owner after a root run, take the lock too.

    A user outside the group keeps a private lock. A shared directory already gives new files its group.
    """
    if os.name == "nt":
        return

    import grp

    try:
        group = grp.getgrnam(SHARED_GROUP).gr_gid
    except KeyError:
        group = None

    if group is not None and info.st_gid != group and not shared:
        try:
            os.fchown(descriptor, -1, group)
        except PermissionError:
            return
    elif group is None and not shared:
        return

    if stat.S_IMODE(info.st_mode) != 0o660:
        os.fchmod(descriptor, 0o660)


# Lock a project's run file so only one launcher edits the deployment at a time.
def project_lock(project: Path):
    return lock_file(assets.prepare_storage(project) / PROJECT_LOCK, "Another launcher is running for this project. Wait for it to finish.")


# Take a non-blocking exclusive flock, mapping contention to AlreadyRunningError.
def exclusive_lock(descriptor: int, message: str) -> None:
    import fcntl

    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise AlreadyRunningError(message) from exc


# Serialize runtime cleanup, reusing an inherited lock descriptor when possible.
@contextmanager
def runtime_cleanup_lock(home: Path) -> Iterator[None]:
    path = home / RUNTIME_LOCK
    message = "Another loaf command is using the runtime. Wait for it to finish."
    inherited = os.environ.get("LOAF_RUNTIME_LOCK_FD", "")

    if inherited.isdecimal():
        descriptor = int(inherited)

        try:
            info = path.lstat()
            same_file = (
                stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and os.path.samestat(info, os.fstat(descriptor))
            )
        except OSError:
            same_file = False
        if same_file:
            # The standalone launcher already holds a shared lock on this descriptor.
            exclusive_lock(descriptor, message)
            yield
            return

    with lock_file(path, message):
        yield


# --- Unpacked exports in the temporary folder ---
STAGE_LOCK = ".loaf-stage"


@contextmanager
def disk_stage(prefix: str) -> Iterator[Path]:
    """A private folder for the parts of an export, on the disk for large temporary files.

    A kill or a power failure leaves the folder behind, which can be as large as the export. Its process holds a lock on a
    file in it, so the next stage of the same user removes the folders whose process is gone.
    """
    import fcntl

    parent = assets.disk_temp_dir()
    drop_stale_stages(parent, prefix)
    with TemporaryDirectory(prefix=prefix, dir=parent) as folder:
        pending = Path(folder) / f"{STAGE_LOCK}.new"
        descriptor = os.open(pending, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_CLOEXEC, 0o600)
        try:
            # The file gets its name only with the lock, so nobody takes a new folder for a stale one.
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            os.fsync(descriptor)
            pending.rename(pending.with_name(STAGE_LOCK))
            stage = Path(folder) / "stage"
            stage.mkdir()
            yield stage
        finally:
            os.close(descriptor)


def drop_stale_stages(parent: Path, prefix: str) -> None:
    import fcntl

    for folder in parent.glob(f"{prefix}*"):
        with suppress(OSError):
            if folder.is_symlink() or folder.stat().st_uid != os.geteuid():
                continue
            descriptor = os.open(folder / STAGE_LOCK, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                shutil.rmtree(folder)
            finally:
                os.close(descriptor)
