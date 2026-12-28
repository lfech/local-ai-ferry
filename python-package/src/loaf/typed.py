"""Checks that turn an optional value into one that is there, for values that an earlier step has set."""

from __future__ import annotations

import tarfile
from typing import IO, TypeVar

T = TypeVar("T")


def present(value: T | None) -> T:
    """The value itself. A missing one is a fault in loaf, not in the input."""
    if value is None:
        raise RuntimeError("loaf reached a step before the value that it needs was set. Please report this.")
    return value


def member_data(archive: tarfile.TarFile, member: tarfile.TarInfo) -> IO[bytes]:
    """The data of a regular member, which the caller has checked to be one."""
    data = archive.extractfile(member)
    if data is None:
        raise tarfile.TarError(f"{member.name!r} is not a plain file.")
    return data
