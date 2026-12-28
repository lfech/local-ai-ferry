"""Copies of the settings and, separately, of Luntu's accounts and their permissions: one plain file each, without a
secret, a password or a password hash. loaf writes them beside the exports whenever they changed, and before an import."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
import json
import os
from pathlib import Path
import sys

from . import activity, backups, config, luntu, transfer

# Beside the export folders in [transfer] backup_dir.
FOLDER = "settings-and-accounts"
SETTINGS, ACCOUNTS = "settings.ini", "accounts.json"
# The copies of each kind that stay per deployment.
KEPT = 50
FORMAT = "loaf-accounts"
MAX_FILE = 1024 * 1024


class SnapshotError(ValueError):
    """A copy cannot be written or read; the message is for the person who asked."""


def accounts_text(namespace: str, entries: Sequence[Mapping]) -> str:
    """Luntu's accounts with their IDs, which own the research data, names and permissions."""
    return json.dumps({"format": FORMAT, "deployment": namespace,
                       "accounts": [{key: entry[key] for key in ("id", "name", "permissions")} for entry in entries]},
                      indent=2) + "\n"


def read_accounts(path: Path) -> list:
    try:
        if path.stat().st_size > MAX_FILE:
            raise SnapshotError(f"{path} is too large for a list of accounts.")
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        if isinstance(exc, SnapshotError):
            raise
        raise SnapshotError(f"{path} cannot be read as a list of accounts: {exc}") from None
    if not isinstance(content, dict) or content.get("format") != FORMAT or not isinstance(content.get("accounts"), list):
        raise SnapshotError(f"{path} is no accounts file of loaf. 'loaf config export accounts.json' writes one.")
    return content["accounts"]


def write(path: Path, text: str) -> None:
    """Write the file as a whole or not at all, readable like the exports."""
    pending = path.with_name(f".{path.name}.{os.getpid()}.new")
    try:
        pending.write_text(text, encoding="utf-8")
        pending.chmod(transfer.file_modes(path.parent)[0])
        transfer.flush_to_disk(pending)
        pending.replace(path)
        transfer.flush_to_disk(path.parent)
    finally:
        pending.unlink(missing_ok=True)


def texts(scope) -> dict[str, str]:
    """The content of both files now; empty while the deployment has no settings database."""
    luntu.clear_settings_cache(scope.project_dir, scope.namespace)
    stored = luntu.stored_settings(scope.project_dir, scope.namespace)
    if stored is None:
        return {}
    target = luntu.open_store(scope.project_dir, scope.namespace)
    try:
        people = target.accounts()
    finally:
        close = getattr(target, "close", None)
        if callable(close):
            close()
    known = {name: value for name, value in stored.items() if config.is_known(name)}
    return {SETTINGS: luntu.settings_text(scope.namespace, known), ACCOUNTS: accounts_text(scope.namespace, people)}


def take(scope) -> list[Path]:
    """Copy the settings and the accounts, each only when it differs from its newest copy. Returns the new files."""
    written = []
    folder = backups.backup_dir(scope) / FOLDER
    for kind, text in texts(scope).items():
        folder.mkdir(parents=True, exist_ok=True)
        # The namespace is part of the name, because deployments can share an export folder.
        known = sorted(folder.glob(f"{scope.namespace}_[0-9]*_{kind}"))
        if known and known[-1].read_text(encoding="utf-8") == text:
            continue
        path = folder / f"{scope.namespace}_{datetime.now():%Y%m%d-%H%M%S-%f}_{kind}"
        write(path, text)
        written.append(path)
        for old in [*known, path][:-KEPT]:
            old.unlink(missing_ok=True)
    return written


def take_or_warn(scope, warn: Callable[[str], None] | None = None) -> None:
    """After a change: a copy that cannot be written must not undo or fail the change."""
    try:
        take(scope)
    except (OSError, ValueError, RuntimeError) as exc:
        text = f"Warning: the settings and accounts could not be copied to {backups.backup_dir(scope) / FOLDER}: {exc}"
        if warn is not None:
            warn(text)
        else:
            print(text, file=sys.stderr, flush=True)


def export(scope, path: Path) -> None:
    """Write the settings, or for a .json file the accounts, to one file."""
    kind = {".ini": SETTINGS, ".json": ACCOUNTS}.get(path.suffix)
    if kind is None:
        raise SnapshotError("Name a file that ends in .ini for the settings or in .json for the accounts.")
    if path.exists() or path.is_symlink():
        raise SnapshotError(f"{path} exists already. Choose another name.")
    if not path.parent.is_dir():
        raise SnapshotError(f"The folder {path.parent} does not exist.")
    write(path, texts(scope)[kind])


def import_accounts(scope, path: Path) -> None:
    """Merge the accounts of a file, like an import of the luntu type does."""
    entries = read_accounts(path)
    take(scope)
    luntu.merge_accounts(scope.project_dir, scope.namespace, entries, activity.host_account())
    take_or_warn(scope)
