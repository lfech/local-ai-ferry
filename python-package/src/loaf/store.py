"""The settings database of a deployment: its settings, secrets, accounts and the list of commands (CFG-1, CFG-5).

One SQLite file in the settings/ folder of Luntu's volume. Luntu's command guard opens the file itself; loaf on the host
reaches the same methods through RemoteStore, a disposable container of the Luntu image without a network. As a module
(`python3 -m loaf.store`) this file answers one such call: a JSON request on standard input, a JSON answer on standard
output. Only the standard library is used.
"""

from __future__ import annotations

from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import time
from typing import Iterable, Mapping

# The database inside a container that mounts Luntu's volume at /luntu; the guard and its commands get it as LOAF_STORE.
ENVIRONMENT = "LOAF_STORE"
FOLDER = "settings"
DATABASE = f"/luntu/{FOLDER}/loaf.db"
ACCOUNTS_FILE = "accounts.json"

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    section TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, applied TEXT NOT NULL, PRIMARY KEY (section, key));
CREATE TABLE IF NOT EXISTS secrets (name TEXT PRIMARY KEY, value TEXT NOT NULL, changed TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, hash TEXT NOT NULL, permissions TEXT NOT NULL,
    blocked INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS commands (
    id INTEGER PRIMARY KEY AUTOINCREMENT, time TEXT NOT NULL, account TEXT NOT NULL, type TEXT NOT NULL,
    arguments TEXT NOT NULL, title TEXT NOT NULL, docker TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL,
    result TEXT, started TEXT, finished TEXT, log TEXT NOT NULL DEFAULT '', progress TEXT);
CREATE TABLE IF NOT EXISTS facts (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT, time TEXT NOT NULL, kind TEXT NOT NULL, account TEXT,
    detail TEXT NOT NULL DEFAULT '{}');
"""
ACTIVE = ("queued", "running")
# The activity list keeps this many commands.
COMMANDS_KEPT = 2000
# The audit trail keeps this many events.
AUDIT_KEPT = 5000


class StoreError(RuntimeError):
    """The settings database cannot be read or changed."""


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# One setting by its INI address, such as ollama.context_length or luntu.port.
def setting_name(section: str, key: str) -> str:
    return f"{section}.{key}"


def split_name(name: str) -> tuple[str, str]:
    section, _, key = name.rpartition(".")
    return section, key


class Store:
    """The open database. Every method takes and returns plain JSON values, so that RemoteStore can call it."""

    # The methods that RemoteStore may call.
    REMOTE = ("exists", "stored", "snapshot", "fill", "save", "mark_applied", "set_secrets", "settings", "pending",
              "applied", "secrets", "secret_times", "facts", "accounts", "add_account", "change_account",
              "remove_account", "set_facts", "export_accounts", "imported_accounts", "restore_accounts",
              "write_files")

    def __init__(self, path: str | os.PathLike):
        # The guard runs as the project's owner and Luntu's helpers as user 1000; both share the file and its SQLite
        # journal through group 1000. SQLite creates new files with mode 0644 and copies the database mode to its
        # journal/WAL, so the database file itself must be group-writable (0660).
        previous = os.umask(0o002)
        try:
            self.db = sqlite3.connect(path, isolation_level=None, timeout=20, check_same_thread=False)
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.execute("PRAGMA secure_delete=ON")
            self.db.executescript(SCHEMA)
            # Add the activity columns to databases created by earlier versions.
            columns = {row["name"] for row in self.db.execute("PRAGMA table_info(commands)")}
            if "log" not in columns:
                self.db.execute("ALTER TABLE commands ADD COLUMN log TEXT NOT NULL DEFAULT ''")
            if "progress" not in columns:
                self.db.execute("ALTER TABLE commands ADD COLUMN progress TEXT")
            database = Path(path)
            if str(database) != ":memory:" and database.exists():
                try:
                    database.chmod(0o660)
                except OSError:
                    # The guard opens the owner-created 0660 database through group 1000; it cannot chmod it.
                    pass
        except sqlite3.Error as exc:
            raise StoreError(f"Cannot open the settings database: {exc}") from exc
        finally:
            os.umask(previous)

    def close(self) -> None:
        self.db.close()

    # --- Settings and secrets ---
    def exists(self) -> bool:
        return Path(self.path()).is_file()

    def stored(self) -> dict[str, str]:
        """The stored settings for a host-side read-only probe."""
        return self.settings()

    def settings(self) -> dict[str, str]:
        return {setting_name(row["section"], row["key"]): row["value"] for row in
                self.db.execute("SELECT section, key, value FROM settings ORDER BY section, key")}

    def pending(self) -> list[str]:
        """The settings that were saved for later: the running services do not use them yet."""
        return [setting_name(row["section"], row["key"]) for row in
                self.db.execute("SELECT section, key FROM settings WHERE value != applied ORDER BY section, key")]

    def applied(self) -> dict[str, str]:
        return {setting_name(row["section"], row["key"]): row["applied"] for row in
                self.db.execute("SELECT section, key, applied FROM settings")}

    def secrets(self) -> dict[str, str]:
        return {row["name"]: row["value"] for row in self.db.execute("SELECT name, value FROM secrets")}

    def secret_times(self) -> dict[str, str]:
        return {row["name"]: row["changed"] for row in self.db.execute("SELECT name, changed FROM secrets")}

    def facts(self) -> dict[str, str]:
        return {row["name"]: row["value"] for row in self.db.execute("SELECT name, value FROM facts")}

    def snapshot(self) -> dict:
        """What loaf needs for one command, read at once."""
        return {"settings": self.settings(), "secrets": self.secrets(), "facts": self.facts()}

    def fill(self, settings: Mapping[str, str], secrets: Mapping[str, str], accounts: Iterable[Mapping] = ()) -> dict:
        """Add what the database does not hold yet: everything on the first start, later only new settings. Stored
        values always stay. Accounts are added only while there are none."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            first = not self.db.execute("SELECT 1 FROM settings LIMIT 1").fetchone()
            for name, value in settings.items():
                self.db.execute("INSERT OR IGNORE INTO settings VALUES (?, ?, ?, ?)", (*split_name(name), value, value))
            for name, value in secrets.items():
                self.db.execute("INSERT OR IGNORE INTO secrets VALUES (?, ?, ?)", (name, value, now()))
            if not self.db.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
                for account in accounts:
                    self._insert_account(account["name"], account["hash"], account["permissions"], account.get("id"),
                                         blocked=account.get("blocked", False))
            self.db.execute("COMMIT")
        self._exported_accounts().unlink(missing_ok=True)
        return {"first": first}

    def save(self, changes: Mapping[str, str], applied: bool = False) -> None:
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            for name, value in changes.items():
                self.db.execute("INSERT INTO settings VALUES (?, ?, ?, ?) ON CONFLICT (section, key) DO UPDATE SET "
                                "value = excluded.value" + (", applied = excluded.applied" if applied else ""),
                                (*split_name(name), value, value))
            self.db.execute("COMMIT")

    def mark_applied(self) -> None:
        self.db.execute("UPDATE settings SET applied = value")

    def set_secrets(self, values: Mapping[str, str | None]) -> None:
        for name, value in values.items():
            if value is None:
                self.db.execute("DELETE FROM secrets WHERE name = ?", (name,))
            else:
                self.db.execute("INSERT OR REPLACE INTO secrets VALUES (?, ?, ?)", (name, value, now()))

    def set_facts(self, values: Mapping[str, str]) -> None:
        """Facts about the host that only loaf outside the containers can see."""
        self.db.executemany("INSERT OR REPLACE INTO facts VALUES (?, ?)", list(values.items()))

    # --- Accounts (CTL-10) ---
    @staticmethod
    def _account(row) -> dict:
        return {"id": row["id"], "name": row["name"], "permissions": json.loads(row["permissions"]),
                "blocked": bool(row["blocked"]), "revision": row["revision"], "created": row["created"]}

    def accounts(self) -> list[dict]:
        """Every account without its password hash."""
        return [self._account(row) for row in self.db.execute("SELECT * FROM accounts ORDER BY name")]

    def account(self, identifier: str) -> dict | None:
        row = self.db.execute("SELECT * FROM accounts WHERE id = ?", (identifier,)).fetchone()
        return self._account(row) if row else None

    def sign_in(self, name: str) -> tuple[dict, str] | None:
        """An account and its password hash by name."""
        row = self.db.execute("SELECT * FROM accounts WHERE name = ?", (name,)).fetchone()
        return (self._account(row), row["hash"]) if row else None

    def _insert_account(self, name: str, hashed: str, permissions: Iterable[str], identifier: str | None = None, *,
                        blocked: bool = False) -> str:
        # The ID is the first name of the account, which keeps its folders readable; it never changes or returns.
        taken = {row["id"] for row in self.db.execute("SELECT id FROM accounts")}
        taken.update(json.loads(self.facts().get("retired_accounts", "[]")))
        identifier = identifier or name
        while identifier in taken:
            identifier = f"{name[:55]}-{secrets.token_hex(3)}"
        self.db.execute("INSERT INTO accounts (id, name, hash, permissions, blocked, created) VALUES (?, ?, ?, ?, ?, ?)",
                        (identifier, name, hashed, json.dumps(sorted(permissions)), int(blocked), now()))
        return identifier

    def add_account(self, name: str, hashed: str, permissions: list[str]) -> dict:
        try:
            return self.account(self._insert_account(name, hashed, permissions))
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"There is already an account named {name}.") from exc

    def change_account(self, identifier: str, changes: Mapping) -> dict:
        """Change name, permissions, blocked or hash. A new password or a block ends the account's sessions."""
        columns = {"name": changes.get("name"), "hash": changes.get("hash"),
                   "permissions": json.dumps(sorted(changes["permissions"])) if "permissions" in changes else None,
                   "blocked": int(changes["blocked"]) if "blocked" in changes else None}
        columns = {name: value for name, value in columns.items() if value is not None}
        if not self.account(identifier):
            raise StoreError("There is no such account.")
        ends = ", revision = revision + 1" if columns.get("hash") or columns.get("blocked") else ""
        try:
            self.db.execute("UPDATE accounts SET " + ", ".join(f"{name} = ?" for name in columns) + ends + " WHERE id = ?",
                            (*columns.values(), identifier))
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"There is already an account named {changes['name']}.") from exc
        return self.account(identifier)

    def remove_account(self, identifier: str) -> None:
        retired = json.loads(self.facts().get("retired_accounts", "[]"))
        self.db.execute("DELETE FROM accounts WHERE id = ?", (identifier,))
        self.set_facts({"retired_accounts": json.dumps(sorted({*retired, identifier}))})

    # --- Commands (CTL-12) ---
    @staticmethod
    def _command(row) -> dict:
        return {**dict(row), "arguments": json.loads(row["arguments"]), "docker": json.loads(row["docker"])}

    def add_command(self, account: str, kind: str, arguments: Mapping, title: str, docker: list[str], status: str,
                    result: str | None = None, *, log: str = "", progress: str | None = None,
                    started: str | None = None) -> dict:
        time_ = now()
        cursor = self.db.execute(
            "INSERT INTO commands (time, account, type, arguments, title, docker, status, result, started, finished, "
            "log, progress) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (time_, account, kind, json.dumps(arguments), title, json.dumps(docker), status, result, started,
             None if status in ACTIVE else time_, log, progress))
        self.db.execute("DELETE FROM commands WHERE id <= ?", (cursor.lastrowid - COMMANDS_KEPT,))
        return self.command(cursor.lastrowid)

    def command(self, identifier: int) -> dict | None:
        row = self.db.execute("SELECT * FROM commands WHERE id = ?", (identifier,)).fetchone()
        return self._command(row) if row else None

    def commands(self, limit: int = 100, before: int | None = None) -> list[dict]:
        return [self._command(row) for row in self.db.execute(
            "SELECT * FROM commands WHERE id < ? ORDER BY id DESC LIMIT ?", (before or 2 ** 62, limit))]

    def active_commands(self) -> list[dict]:
        """The waiting and running commands, oldest first."""
        return [self._command(row) for row in self.db.execute(
            "SELECT * FROM commands WHERE status IN ('queued', 'running') ORDER BY id")]

    def update_command(self, identifier: int, **fields) -> None:
        values = {name: json.dumps(value) if name == "docker" else value for name, value in fields.items()}
        self.db.execute("UPDATE commands SET " + ", ".join(f"{name} = ?" for name in values) + " WHERE id = ?",
                        (*values.values(), identifier))

    # --- Audit trail ---
    def add_audit(self, kind: str, account: str | None = None, detail: Mapping | None = None) -> int:
        """Record an audit event without secrets, keeping the latest AUDIT_KEPT events."""
        cursor = self.db.execute(
            "INSERT INTO audit (time, kind, account, detail) VALUES (?, ?, ?, ?)",
            (now(), kind, account, json.dumps(dict(detail or {}), sort_keys=True)))
        self.db.execute("DELETE FROM audit WHERE id <= ?", (cursor.lastrowid - AUDIT_KEPT,))
        return cursor.lastrowid

    def audit_events(self, limit: int = 200) -> list[dict]:
        """The newest audit events first."""
        rows = self.db.execute(
            "SELECT id, time, kind, account, detail FROM audit ORDER BY id DESC LIMIT ?", (limit,))
        return [{"id": row["id"], "time": row["time"], "kind": row["kind"], "account": row["account"],
                 "detail": json.loads(row["detail"] or "{}")} for row in rows]

    # --- Export and secret files ---
    def _exported_accounts(self) -> Path:
        return Path(self.path()).with_name(ACCOUNTS_FILE)

    def export_accounts(self) -> None:
        """Write the accounts beside the database for loaf export, which leaves the database itself out: their IDs, which
        own the research data, names and permissions, without the password hashes (CFG-5)."""
        self._exported_accounts().write_text(json.dumps([{key: account[key] for key in ("id", "name", "permissions")}
                                                         for account in self.accounts()]), encoding="utf-8")

    def imported_accounts(self) -> list[dict]:
        """The accounts that an import brought, until fill adds them."""
        path = self._exported_accounts()
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []

    def restore_accounts(self, entries: Iterable[Mapping], blocked_hash: str) -> None:
        """Replace the accounts with a restored passwordless list.

        Accounts that keep their ID keep their password hash and blocked state; new ones are blocked with a hash that
        matches no password; removed ones are retired like deleted accounts.
        """
        entries = list(entries)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            current = {row["id"]: row for row in self.db.execute("SELECT * FROM accounts")}
            wanted = {entry["id"] for entry in entries}
            row = self.db.execute("SELECT value FROM facts WHERE name = 'retired_accounts'").fetchone()
            retired = set(json.loads(row["value"])) if row else set()
            for identifier in current:
                if identifier not in wanted:
                    self.db.execute("DELETE FROM accounts WHERE id = ?", (identifier,))
                    retired.add(identifier)

            # Rename in two passes so two accounts that swap names do not collide.
            for entry in entries:
                existing = current.get(entry["id"])
                if existing is not None and existing["name"] != entry["name"]:
                    self.db.execute("UPDATE accounts SET name = ? WHERE id = ?",
                                    (f".restore-{entry['id']}-{time.time_ns()}", entry["id"]))
            for entry in entries:
                permissions = json.dumps(sorted(entry["permissions"]))
                existing = current.get(entry["id"])
                if existing is None:
                    self.db.execute("INSERT INTO accounts (id, name, hash, permissions, blocked, created) "
                                    "VALUES (?, ?, ?, ?, ?, ?)",
                                    (entry["id"], entry["name"], blocked_hash, permissions, 1, now()))
                else:
                    changed = existing["name"] != entry["name"] or existing["permissions"] != permissions
                    self.db.execute("UPDATE accounts SET name = ?, permissions = ?" +
                                    (", revision = revision + 1" if changed else "") + " WHERE id = ?",
                                    (entry["name"], permissions, entry["id"]))
            self.db.execute("INSERT OR REPLACE INTO facts VALUES (?, ?)",
                            ("retired_accounts", json.dumps(sorted(retired))))
            self.db.execute("COMMIT")

    def write_files(self, files: Mapping[str, Mapping[str, str]]) -> None:
        """Write the secrets that services read as files: one folder of Luntu's volume per service, which mounts only
        its own. Their value is named by its secret, so that no secret leaves the database for this call."""
        stored, root = self.secrets(), Path(self.path()).parents[1] / "secrets"
        previous = os.umask(0o002)
        try:
            for service, names in files.items():
                folder = root / service
                folder.mkdir(parents=True, exist_ok=True)
                for name, secret in names.items():
                    target, pending = folder / name, folder / f".{name}.new"
                    value = stored.get(secret, "")
                    if target.is_file() and target.read_text(encoding="utf-8") == value:
                        continue
                    pending.write_text(value, encoding="utf-8")
                    pending.chmod(0o444)
                    pending.replace(target)
        finally:
            os.umask(previous)

    def path(self) -> str:
        return self.db.execute("PRAGMA database_list").fetchone()["file"]


class RemoteStore:
    """The same methods for loaf on the host. `command` runs `python3 -m loaf.store` in a container of the Luntu image."""

    def __init__(self, call):
        self.call = call

    def __getattr__(self, name: str):
        if name not in Store.REMOTE:
            raise AttributeError(name)
        return lambda *arguments, **options: self.call({"method": name, "arguments": arguments, "options": options})


def database_path() -> str:
    return os.environ.get(ENVIRONMENT, DATABASE)


def exists(path: str | os.PathLike | None = None) -> bool:
    """Whether the database file exists, without opening or creating it."""
    return Path(path or database_path()).is_file()


def stored(path: str | os.PathLike | None = None) -> dict[str, str] | None:
    """Read the settings without creating or modifying the database; None when it does not exist."""
    database = Path(path or database_path())
    if not database.is_file():
        return None
    try:
        with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True, timeout=20)) as reader:
            reader.row_factory = sqlite3.Row
            return {setting_name(row["section"], row["key"]): row["value"] for row in
                    reader.execute("SELECT section, key, value FROM settings ORDER BY section, key")}
    except sqlite3.Error as exc:
        raise StoreError(f"Cannot read the settings database: {exc}") from exc


# Answer one call of RemoteStore on standard input.
def main() -> int:
    os.umask(0o002)
    request = json.load(sys.stdin)
    method = request["method"]
    if method not in Store.REMOTE:
        print(json.dumps({"error": "unknown method"}))
        return 1
    try:
        if method == "exists":
            answer = exists()
        elif method == "stored":
            answer = stored()
        else:
            with closing(Store(database_path())) as store:
                answer = getattr(store, method)(*request["arguments"], **request["options"])
    except (StoreError, sqlite3.Error, OSError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    print(json.dumps({"answer": answer}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
