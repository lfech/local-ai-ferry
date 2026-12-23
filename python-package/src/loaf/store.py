"""The settings database of a deployment: its settings, secrets, accounts and the list of commands (CFG-1, CFG-5).

One SQLite file in the settings/ folder of Luntu's volume. Luntu's command guard opens the file itself; loaf on the host
reaches the same methods through RemoteStore, a disposable container of the Luntu image without a network. As a module
(`python3 -m loaf.store`) this file answers one such call: a JSON request on standard input, a JSON answer on standard
output. Only the standard library is used, except for encrypted secrets: vault.py needs PyNaCl, which the image has.
"""

from __future__ import annotations

from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import time
from typing import Iterable, Mapping

from . import accounts as rules, vault
from .vault import StoreError, WrongPassword

# The database inside a container that mounts Luntu's volume at /luntu; the guard and its commands get it as LOAF_STORE.
ENVIRONMENT = "LOAF_STORE"
FOLDER = "settings"
DATABASE = f"/luntu/{FOLDER}/loaf.db"
ACCOUNTS_FILE = "accounts.json"

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    section TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, applied TEXT NOT NULL, PRIMARY KEY (section, key));
CREATE TABLE IF NOT EXISTS secrets (
    name TEXT PRIMARY KEY, value TEXT NOT NULL, changed TEXT NOT NULL, sealed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS vault (
    id INTEGER PRIMARY KEY CHECK (id = 1), account TEXT NOT NULL, salt TEXT NOT NULL, n INTEGER NOT NULL, r INTEGER NOT NULL,
    p INTEGER NOT NULL, public TEXT NOT NULL, private TEXT NOT NULL, time TEXT NOT NULL);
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
    detail TEXT NOT NULL DEFAULT '{}', account_name TEXT, target_name TEXT);
"""
ACTIVE = ("queued", "running")
# The activity list keeps this many commands.
COMMANDS_KEPT = 2000
# The audit trail keeps this many events.
AUDIT_KEPT = 5000
# The fact that names the administrators that a restore kept until a restored one has a password (Issue 31).
HELD = "held_administrators"
# The permission that makes an account an administrator for that hold: it can give a restored account a password.
MANAGES = "x.users"
PASSWORDLESS = "restored_without_password"
# How a refusal names a missing copy of an encrypted secret (F9); 'loaf secrets encrypt' recognizes it.
MISSING_COPY = "has no copy in the secrets folder of Luntu's volume"
# The fact that marks service files which a committed change has written and not placed yet.
WAITING_FILES = "waiting_files"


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
    REMOTE = ("exists", "stored", "snapshot", "fill", "save", "mark_applied", "settings", "pending", "applied",
              "secret_times", "facts", "accounts", "add_account", "set_facts", "export_accounts", "imported_accounts",
              "restore_accounts", "write_files", "vault", "seal", "show_secrets", "renew_secret", "replace_password",
              "delete_account", "held_administrators", "connect", "service_files", "change_account", "commands",
              "add_command", "audit_events", "restore_files")

    def __init__(self, path: str | os.PathLike):
        # The guard runs as the project's owner and Luntu's helpers as user 1000; both share the file and its SQLite
        # journal through group 1000. SQLite creates new files with mode 0644 and copies the database mode to its
        # journal/WAL, so the database file itself must be group-writable (0660).
        previous, self._mark = os.umask(0o002), None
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
            if "sealed" not in {row["name"] for row in self.db.execute("PRAGMA table_info(secrets)")}:
                self.db.execute("ALTER TABLE secrets ADD COLUMN sealed INTEGER NOT NULL DEFAULT 0")
            events = {row["name"] for row in self.db.execute("PRAGMA table_info(audit)")}
            for column in ("account_name", "target_name"):
                if column not in events:
                    self.db.execute(f"ALTER TABLE audit ADD COLUMN {column} TEXT")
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

    # One change of several rows: all of it or nothing. A method that is part of a larger change joins it.
    @contextmanager
    def _transaction(self):
        if self.db.in_transaction:
            yield
            return
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            self._discard_files(self._mark)
            raise
        finally:
            written, self._mark = self._mark, None
        if written:
            self._place_files()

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
        """The secrets that are not encrypted. An encrypted one is never returned as if its text were the value."""
        return {row["name"]: row["value"] for row in self.db.execute("SELECT name, value FROM secrets WHERE sealed = 0")}

    def secret_times(self) -> dict[str, str]:
        return {row["name"]: row["changed"] for row in self.db.execute("SELECT name, changed FROM secrets")}

    def facts(self) -> dict[str, str]:
        return {row["name"]: row["value"] for row in self.db.execute("SELECT name, value FROM facts")}

    def snapshot(self) -> dict:
        """What loaf needs for one command, read at once: of the secrets only the names."""
        return {"settings": self.settings(), "secrets": sorted(self.secret_times()), "facts": self.facts()}

    def fill(self, settings: Mapping[str, str], secrets: Mapping[str, str], accounts: Iterable[Mapping] = ()) -> dict:
        """Add what the database does not hold yet: everything on the first start, later only new settings. Stored
        values always stay. Accounts are added only while there are none."""
        with self._transaction():
            first = not self.db.execute("SELECT 1 FROM settings LIMIT 1").fetchone()
            for name, value in settings.items():
                self.db.execute("INSERT OR IGNORE INTO settings VALUES (?, ?, ?, ?)", (*split_name(name), value, value))
            present = self.secret_times()
            self.set_secrets({name: value for name, value in secrets.items() if name not in present})
            if not self.db.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
                for account in accounts:
                    self._insert_account(account["name"], account["hash"], account["permissions"], account.get("id"),
                                         blocked=account.get("blocked", False))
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
        """Store new values, or remove those that are None. Once there is a vault, every value is encrypted for it."""
        with self._transaction():
            key = self._vault()
            for name, value in values.items():
                if value is None:
                    self.db.execute("DELETE FROM secrets WHERE name = ?", (name,))
                else:
                    self.db.execute("INSERT OR REPLACE INTO secrets (name, value, changed, sealed) VALUES (?, ?, ?, ?)",
                                    (name, vault.seal(key, name, value) if key else value, now(), int(bool(key))))

    def set_facts(self, values: Mapping[str, str]) -> None:
        """Facts about the host that only loaf outside the containers can see."""
        self.db.executemany("INSERT OR REPLACE INTO facts VALUES (?, ?)", list(values.items()))

    # --- Encrypted secrets ---
    def _vault(self) -> dict | None:
        row = self.db.execute("SELECT * FROM vault").fetchone()
        return dict(row) if row else None

    def vault(self) -> dict | None:
        """Whose password encrypts the secrets, and since when; None while they are stored in plain text."""
        key = self._vault()
        if key is None:
            return None
        account = self.account(key["account"])
        return {"account": key["account"], "name": account["name"] if account else key["account"], "time": key["time"]}

    def _wrong_password(self, identifier: str) -> WrongPassword:
        account = self.account(identifier)
        return WrongPassword(f"This is not the password of the Luntu account {account['name'] if account else identifier}.")

    # Without the services' folders the encryption cannot end; the command guard has none (CFG-9).
    def _host_only(self, identifier: str) -> StoreError:
        name = (self.account(identifier) or {"name": identifier})["name"]
        return StoreError(f"The secrets are encrypted with the password of {name}. Only the host can replace that password or "
                          f"delete the account: loaf research ui-account {name}")

    def _hash(self, identifier: str) -> str:
        row = self.db.execute("SELECT hash FROM accounts WHERE id = ?", (identifier,)).fetchone()
        if row is None:
            raise StoreError("There is no such account.")
        return row["hash"]

    # The slow derivations run before a transaction; this refuses one whose account or key changed while they ran.
    def _unchanged(self, identifier: str, hashed: str, key: Mapping | None) -> None:
        if self._hash(identifier) != hashed or self._vault() != key:
            raise StoreError("The account or the encryption changed meanwhile. Try again.")

    def seal(self, identifier: str, password: str) -> dict:
        """Encrypt every secret with the password of an account and forget the first password."""
        hashed = self._hash(identifier)
        if self._vault():
            raise StoreError("The secrets are encrypted already.")
        if not rules.verify_password(password, hashed):
            raise self._wrong_password(identifier)
        key = vault.create(password)
        # A cheaper sign-in hash of an earlier release would be the easier target.
        strong = rules.hash_password(password) if rules.weak(hashed) else hashed
        with self._transaction():
            self._unchanged(identifier, hashed, None)
            self.db.execute("DELETE FROM secrets WHERE name = ?", (rules.FIRST_PASSWORD,))
            for name, value in self.secrets().items():
                self.db.execute("UPDATE secrets SET value = ?, sealed = 1 WHERE name = ?",
                                (vault.seal(key, name, value), name))
            self.db.execute("INSERT INTO vault (id, account, salt, n, r, p, public, private, time) "
                            "VALUES (1, :account, :salt, :n, :r, :p, :public, :private, :time)",
                            {**key, "account": identifier, "time": now()})
            self.db.execute("UPDATE accounts SET hash = ? WHERE id = ?", (strong, identifier))
        try:
            # secure_delete has overwritten the old values; a new file also drops what page moves may have left behind.
            self.db.execute("PRAGMA temp_store=MEMORY")
            self.db.execute("VACUUM")
        except sqlite3.OperationalError:
            pass
        return self.vault()

    def show_secrets(self, password: str | None = None, names: Iterable[str] | None = None) -> dict[str, str]:
        """The values of all or some secrets. Encrypted ones need the password of the account that encrypted them."""
        rows = [row for row in self.db.execute("SELECT name, value, sealed FROM secrets").fetchall()
                if names is None or row["name"] in names]
        private = None
        if any(row["sealed"] for row in rows):
            key = self._vault()
            if key is None:
                raise StoreError("The key of the encrypted secrets is missing.")
            try:
                private = vault.unlock(key, password or "")
            except WrongPassword:
                raise self._wrong_password(key["account"]) from None
        return {row["name"]: vault.unseal(private, row["name"], row["value"]) if row["sealed"] else row["value"]
                for row in rows}

    def renew_secret(self, name: str, value: str, files: Mapping[str, Mapping[str, str]]) -> None:
        """Replace one secret in the database and in the folders of its services, or nowhere."""
        with self._transaction():
            self.set_secrets({name: value})
            self._write_files({service: {file: secret for file, secret in names.items() if secret == name}
                               for service, names in files.items()}, {name: value})

    def change_password(self, identifier: str, current: str, new: str) -> None:
        """Replace a password by its owner, together with the encryption of the secrets that depends on it."""
        hashed, key = self._hash(identifier), self._vault()
        if not rules.verify_password(current, hashed):
            raise self._wrong_password(identifier)
        replaced = rules.hash_password(rules.check_password(new))
        locked = vault.relock(key, current, new) if key and key["account"] == identifier else None
        with self._transaction():
            self._unchanged(identifier, hashed, key)
            if locked:
                self.db.execute("UPDATE vault SET salt = :salt, n = :n, r = :r, p = :p, private = :private", locked)
            self._change_account(identifier, {"hash": replaced})
            if identifier == rules.FIRST_ACCOUNT:
                self.set_secrets({rules.FIRST_PASSWORD: None})
            self._has_password(identifier)
            self._release_held(identifier, None, None)

    def replace_password(self, identifier: str, hashed: str, files: Mapping[str, Mapping[str, str]] | None = None, *,
                         unblock: bool = False, first: str | None = None, by: str | None = None) -> bool:
        """Set a password without the old one. Returns whether that ended the encryption: when this account's password
        encrypted the secrets, their values come back from the services' folders. first is kept as the first password; by
        is the user of the host's command line, for the audit trail."""
        with self._transaction():
            reopened = self._reopen(identifier, files, by, "password reset")
            self._change_account(identifier, {"hash": hashed, **({"blocked": False} if unblock else {})})
            if identifier == rules.FIRST_ACCOUNT:
                self.set_secrets({rules.FIRST_PASSWORD: first})
            self._has_password(identifier)
            self._release_held(identifier, files, by)
        return reopened

    def delete_account(self, identifier: str, files: Mapping[str, Mapping[str, str]] | None = None, *,
                       by: str | None = None) -> bool:
        """Remove an account. Returns whether that ended the encryption, as in replace_password."""
        with self._transaction():
            reopened = self._reopen(identifier, files, by, "account deleted")
            self.remove_account(identifier)
            if identifier == rules.FIRST_ACCOUNT:
                self.set_secrets({rules.FIRST_PASSWORD: None})
        return reopened

    # Return to unencrypted secrets when the account that encrypted them loses its password or is removed.
    # Only the host can do that, so the audit event names the user of its command line.
    def _reopen(self, identifier: str, files: Mapping[str, Mapping[str, str]] | None, by: str | None, reason: str) -> bool:
        key = self._vault()
        if key is None or key["account"] != identifier:
            return False
        if files is None:
            raise self._host_only(identifier)
        self._place_files()
        self._refuse_missing(files)
        copies, values = self._copies(files), {}
        for row in self.db.execute("SELECT name FROM secrets WHERE sealed = 1").fetchall():
            # A secret that no service reads has no copy and needs none.
            values[row["name"]] = copies.get(row["name"])
        self.db.execute("DELETE FROM vault")
        for name, value in values.items():
            self.db.execute("UPDATE secrets SET value = ?, sealed = 0 WHERE name = ?", (value or "", name))
        self.set_secrets({name: None for name, value in values.items() if value is None})
        self._write_files(files, self.secrets())
        self.add_audit("secrets.open", by or "host", {"id": identifier, "reason": reason, "result": "ok"})
        return True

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
        if changes.get("hash") and self._owns_vault(identifier):
            raise self._host_only(identifier)
        with self._transaction():
            changed = self._change_account(identifier, changes)
            if changes.get("hash"):
                self._has_password(identifier)
            # Unblocking or promoting a restored administrator that has a password ends a restore's hold (Issue 31).
            self._release_held(identifier, None, None)
        return changed

    def _owns_vault(self, identifier: str) -> bool:
        return (self._vault() or {}).get("account") == identifier

    def strengthen(self, identifier: str, hashed: str, stronger: str) -> None:
        """Replace the hash of the same password by one with a higher cost; sessions stay."""
        self.db.execute("UPDATE accounts SET hash = ? WHERE id = ? AND hash = ?", (stronger, identifier, hashed))

    def _change_account(self, identifier: str, changes: Mapping) -> dict:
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
        if self._owns_vault(identifier):
            raise self._host_only(identifier)
        retired = json.loads(self.facts().get("retired_accounts", "[]"))
        self.db.execute("DELETE FROM accounts WHERE id = ?", (identifier,))
        if held := self.facts().get(HELD):
            self.set_facts({HELD: json.dumps([note for note in json.loads(held) if note["id"] != identifier])})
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
        """Record an audit event without secrets, keeping the latest AUDIT_KEPT events. The names of the account and of
        the account that it changed (`detail.id`) are kept as they are now, so that deleted accounts stay readable."""
        detail = dict(detail or {})
        target = detail.get("id")
        target_name = self._account_name(target) or detail.get("name") if target else None
        name = self._account_name(account) or (target_name if account and account == target else None)
        cursor = self.db.execute(
            "INSERT INTO audit (time, kind, account, detail, account_name, target_name) VALUES (?, ?, ?, ?, ?, ?)",
            (now(), kind, account, json.dumps(detail, sort_keys=True), name, target_name))
        self.db.execute("DELETE FROM audit WHERE id <= ?", (cursor.lastrowid - AUDIT_KEPT,))
        return cursor.lastrowid

    def _account_name(self, identifier: str | None) -> str | None:
        row = self.db.execute("SELECT name FROM accounts WHERE id = ?", (identifier,)).fetchone()
        return row["name"] if row else None

    def audit_events(self, limit: int = 200) -> list[dict]:
        """The newest audit events first. A name is None when the account was unknown or the event is older than names."""
        rows = self.db.execute(
            "SELECT id, time, kind, account, detail, account_name, target_name FROM audit ORDER BY id DESC LIMIT ?", (limit,))
        return [{"id": row["id"], "time": row["time"], "kind": row["kind"], "account": row["account"],
                 "account_name": row["account_name"], "target_name": row["target_name"],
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

    def restore_accounts(self, entries: Iterable[Mapping], blocked_hash: str,
                         files: Mapping[str, Mapping[str, str]] | None = None, *, by: str | None = None) -> dict:
        """Replace the accounts with a restored passwordless list. Returns `{"held": [{id, name}]}`.

        Accounts that keep their ID keep their password hash and blocked state; new ones are blocked with a hash that
        matches no password; removed ones are retired like deleted accounts. files and by as in replace_password.
        Issue 31: when no restored administrator (MANAGES, not blocked, with its password) could sign in, the current ones
        stay as they are, with their passwords, until a password is set for a restored administrator (_release_held); a
        restored account that wants the name of one gets it, and the kept administrator is renamed NAME.kept.
        """
        entries = list(entries)
        with self._transaction():
            current = {row["id"]: row for row in self.db.execute("SELECT * FROM accounts")}
            wanted = {entry["id"]: entry for entry in entries}
            row = self.db.execute("SELECT value FROM facts WHERE name = 'retired_accounts'").fetchone()
            retired = set(json.loads(row["value"])) if row else set()

            # An administrator who can sign in manages users, is not blocked and has a password: a new account has none.
            def administrator(row) -> bool:
                return not row["blocked"] and MANAGES in json.loads(row["permissions"])

            signs_in = any(entry["id"] in current and not current[entry["id"]]["blocked"]
                           and MANAGES in entry["permissions"] for entry in entries)
            held = [] if signs_in else [row for row in current.values() if administrator(row)]
            follow = {row["id"]: wanted.pop(row["id"], None) for row in held}
            entries = list(wanted.values())
            names = {entry["name"] for entry in entries}
            for row in held:
                if row["name"] in names:
                    taken = names | {other["name"] for other in current.values()}
                    base, number = row["name"][:58], 1
                    kept = f"{base}.kept"
                    while kept in taken:
                        number += 1
                        kept = f"{base}.kept{number}"
                    self.db.execute("UPDATE accounts SET name = ? WHERE id = ?", (kept, row["id"]))
                    names.add(kept)
            for identifier in current:
                if identifier not in wanted and identifier not in follow:
                    self._reopen(identifier, files, by, "account dropped by a restore")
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
            notes = [{"id": row["id"], "follow": None if follow[row["id"]] is None else
                      {"name": follow[row["id"]]["name"], "permissions": sorted(follow[row["id"]]["permissions"])}}
                     for row in held]
            self.db.execute("INSERT OR REPLACE INTO facts VALUES (?, ?)", (HELD, json.dumps(notes)))
            # The restored accounts that have no password yet: they end the hold only once they get one.
            self.db.execute("INSERT OR REPLACE INTO facts VALUES (?, ?)", (PASSWORDLESS, json.dumps(
                sorted(entry["id"] for entry in entries if entry["id"] not in current) if held else [])))
            kept = [{"id": row["id"], "name": self._account_name(row["id"])} for row in held]
            if kept:
                self.add_audit("accounts.held", by or "host", {
                    "held": [entry["name"] for entry in kept], "reason": "the restored administrators have no password",
                    "result": "ok"})
        return {"held": kept}

    def held_administrators(self) -> list[dict]:
        """The administrators that a restore kept until a restored administrator has a password (Issue 31)."""
        notes = json.loads(self.facts().get(HELD) or "[]")
        kept = {note["id"] for note in notes}
        # The restored administrators. One of them ends the hold when it has a password and is not blocked: 'loaf
        # research ui-account NAME' does both; in the account panel, a new password and lifting the block.
        until = [account["name"] for account in self.accounts()
                 if account["id"] not in kept and MANAGES in account["permissions"]]
        return [{"id": note["id"], "name": name, "removed": note["follow"] is None,
                 "follows": None if note["follow"] is None else note["follow"]["name"], "until": until}
                for note in notes if (name := self._account_name(note["id"]))]

    def _has_password(self, identifier: str) -> None:
        if passwordless := self.facts().get(PASSWORDLESS):
            self.set_facts({PASSWORDLESS: json.dumps([item for item in json.loads(passwordless) if item != identifier])})

    def _release_held(self, identifier: str, files: Mapping[str, Mapping[str, str]] | None, by: str | None) -> None:
        """After a password for identifier: when it is an administrator that a restore brought, the kept administrators
        follow the restored list, which removes those that it does not hold. One whose password encrypts the secrets
        stays kept until the host does it, because only the host can end the encryption (CFG-9)."""
        notes = json.loads(self.facts().get(HELD) or "[]")
        account = self.account(identifier)
        passwordless = set(json.loads(self.facts().get(PASSWORDLESS) or "[]"))
        if (not notes or identifier in {note["id"] for note in notes} or account is None or account["blocked"]
                or MANAGES not in account["permissions"] or identifier in passwordless):
            return
        waiting, removed, followed = [], [], []
        for note in notes:
            name = self._account_name(note["id"])
            if name is None:
                continue
            if note["follow"] is None:
                if self._owns_vault(note["id"]) and files is None:
                    waiting.append(note)
                    continue
                self._reopen(note["id"], files, by, "administrator kept by a restore removed")
                self.remove_account(note["id"])
                if note["id"] == rules.FIRST_ACCOUNT:
                    self.set_secrets({rules.FIRST_PASSWORD: None})
                removed.append(name)
            else:
                taken = self.db.execute("SELECT 1 FROM accounts WHERE name = ? AND id != ?",
                                        (note["follow"]["name"], note["id"])).fetchone()
                self._change_account(note["id"], {"permissions": note["follow"]["permissions"],
                                                  **({} if taken else {"name": note["follow"]["name"]})})
                followed.append(name)
        self.set_facts({HELD: json.dumps(waiting), **({} if waiting else {PASSWORDLESS: "[]"})})
        self.add_audit("accounts.released", by or account["id"], {
            "id": identifier, "removed": removed, "followed": followed,
            "kept": [self._account_name(note["id"]) for note in waiting], "result": "ok"})

    def write_files(self, files: Mapping[str, Mapping[str, str]]) -> None:
        """Write the secrets that services read as files: one folder of Luntu's volume per service, which mounts only
        its own. Their value is named by its secret, so that no secret leaves the database for this call. An encrypted
        secret stays as the folders have it; one that no folder has is replaced by a new value."""
        with self._transaction():
            self._place_files()
            self._refuse_missing(files)
            self._write_files(files, {**self._copies(files), **self.secrets()})

    # An encrypted secret is never replaced silently: OpenLIT and ClickHouse also keep their passwords in their own data.
    def _missing(self, files: Mapping[str, Mapping[str, str]]) -> list[str]:
        """The encrypted secrets that a service reads and that no service folder holds a copy of."""
        used = {secret for names in files.values() for secret in names.values()}
        sealed = {row["name"] for row in self.db.execute("SELECT name FROM secrets WHERE sealed = 1")}
        return sorted((sealed & used) - set(self._copies(files)))

    def _refuse_missing(self, files: Mapping[str, Mapping[str, str]]) -> None:
        if missing := self._missing(files):
            key = self.vault() or {"name": "the account that encrypted them"}
            raise StoreError(
                f"The encrypted secret {', '.join(missing)} {MISSING_COPY}, so its "
                f"value is only in the vault. Nothing was changed. Write the copy back with 'loaf secrets encrypt', which "
                f"asks for the password of {key['name']}, or replace the secret on purpose with 'loaf secrets renew NAME'.")

    def restore_files(self, files: Mapping[str, Mapping[str, str]], password: str) -> list[str]:
        """Write the missing copies of encrypted secrets from the vault, opened with the password. Returns their names."""
        with self._transaction():
            self._place_files()
            if not (missing := self._missing(files)):
                return []
            values = self.show_secrets(password, missing)
            self._write_files(files, {**self._copies(files), **self.secrets(), **values})
        return missing

    def connect(self, files: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
        """What a start of services needs: their folders complete, and the facts about the host."""
        self.write_files(files)
        return self.facts()

    def service_files(self, service: str) -> dict[str, str]:
        """The secret files in one service's folder."""
        return {path.name: path.read_text(encoding="utf-8") for path in (self._secret_folder() / service).glob("[!.]*")}

    def _secret_folder(self) -> Path:
        return Path(self.path()).parents[1] / "secrets"

    # The value of each secret in the services' folders. The newest file wins if two of them differ.
    def _copies(self, files: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
        found: dict[str, tuple[int, str]] = {}
        for service, names in files.items():
            for file, secret in names.items():
                path = self._secret_folder() / service / file
                if path.is_file() and (value := path.read_text(encoding="utf-8")):
                    found[secret] = max(found.get(secret, (0, "")), (path.stat().st_mtime_ns, value))
        return {secret: value for secret, (_, value) in found.items()}

    # Write every file that differs beside its target. They take their places only after the commit, which also stores
    # their mark: a failed commit leaves the old files, and after an interruption the next call places the new ones.
    def _write_files(self, files: Mapping[str, Mapping[str, str]], values: Mapping[str, str]) -> None:
        self._place_files()
        # This transaction holds the lock, so what still waits belongs to a change that was never committed.
        self._discard_files()
        previous, mark, waiting = os.umask(0o002), secrets.token_hex(8), False
        self._mark = mark
        try:
            for service, names in files.items():
                folder = self._secret_folder() / service
                folder.mkdir(parents=True, exist_ok=True)
                for name, secret in names.items():
                    target, value = folder / name, values.get(secret) or ""
                    if target.is_file() and target.read_text(encoding="utf-8") == value:
                        continue
                    new, waiting = folder / f".{name}.{mark}", True
                    new.write_text(value, encoding="utf-8")
                    new.chmod(0o444)
        finally:
            os.umask(previous)
        if waiting:
            self.set_facts({WAITING_FILES: mark})

    # Put the files of the last committed change in their places, if that has not happened yet.
    def _place_files(self) -> None:
        if not (mark := self.facts().get(WAITING_FILES)) or not self._secret_folder().is_dir():
            return
        for new in self._secret_folder().glob(f"*/.*.{mark}"):
            try:
                new.replace(new.with_name(new.name[1:-len(mark) - 1]))
            except FileNotFoundError:
                # Another helper was faster.
                pass
        self.db.execute("DELETE FROM facts WHERE name = ? AND value = ?", (WAITING_FILES, mark))

    # Remove the files of one change, or of all, that were never committed.
    def _discard_files(self, mark: str | None = "*") -> None:
        if mark:
            for new in self._secret_folder().glob(f"*/.*.{mark}"):
                new.unlink(missing_ok=True)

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
        print(json.dumps({"error": str(exc), **({"kind": "password"} if isinstance(exc, WrongPassword) else {})}))
        return 1
    print(json.dumps({"answer": answer}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
