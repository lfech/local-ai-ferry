"""Reading and writing files that a worker could have replaced: never through a symbolic link, never a device or pipe."""

import errno
import os
import stat


def open_regular(path, flags: int = os.O_RDONLY, mode: int = 0o644):
    """The open file descriptor of a regular file; OSError for a link (ELOOP), a pipe, a device or a folder."""
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, mode)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "not a regular file", str(path))
    except BaseException:
        os.close(fd)
        raise
    return fd


def open_binary(path):
    return os.fdopen(open_regular(path), "rb")


def read_text(path, limit: int = 1 << 24) -> str:
    """The text of a regular file of up to `limit` bytes; UnicodeDecodeError and OSError as `open` raises them."""
    with open_binary(path) as stream:
        return stream.read(limit).decode("utf-8")


def create_text(path, text: str) -> bool:
    """Write a new regular file; False when the path exists already (the old one is never replaced or followed)."""
    try:
        fd = open_regular(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(text)
    return True
