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
import re
import secrets
import sqlite3
import sys
import time
from typing import Any, Iterable, Mapping

from . import accounts as rules, exportcrypt, vault
from .typed import present
from .vault import StoreError, WrongPassword

# The database inside a container that mounts Luntu's volume at /luntu; the guard and its commands get it as LOAF_STORE.
ENVIRONMENT = "LOAF_STORE"
FOLDER = "settings"
DATABASE = f"/luntu/{FOLDER}/loaf.db"
ACCOUNTS_FILE = "accounts.json"
SECRETS_FILE = "secrets.json"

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
# The permission that makes an account an administrator, which no import changes.
MANAGES = "x.users"
# How a refusal names a missing copy of an encrypted secret (F9); 'loaf secrets encrypt' recognizes it.
MISSING_COPY = "has no copy in the secrets folder of Luntu's volume"
# The fact that marks service files which a committed change has written and not placed yet.
WAITING_FILES = "waiting_files"
# The image pins that the administrator chose on purpose (a JSON list of fields), and those whose shipped value they kept
# (a JSON object of field and shipped value); pins.py reads them.
PINS_CHOSEN = "pins_chosen"
PINS_DECLINED = "pins_declined"
PIN_FACTS = (PINS_CHOSEN, PINS_DECLINED)
# The secret that encrypts exports, and the fact that names the account whose password it was made from.
EXPORT_PASSWORD, EXPORT_ACCOUNT = "export-password", "export_password_account"
# The secrets that an encrypted export can carry: those that a person enters somewhere. The keys between the services stay,
# because every deployment makes its own.
PORTABLE_SECRETS = (rules.FIRST_PASSWORD, "openlit-password", EXPORT_PASSWORD)
# An export password that another one replaced stays, because the exports that it encrypted need it. Its name holds the day on
# which it was created.
FORMER_PASSWORD = re.compile(EXPORT_PASSWORD + r"-[0-9]{8}(-[0-9]{1,4})?")
TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def is_export_password(name: str) -> bool:
    return name == EXPORT_PASSWORD or FORMER_PASSWORD.fullmatch(name) is not None


# Check the passwords of an export: the hash of each account that can sign in, the secrets that a person enters, when each
# export password was created, and the account whose password the export password comes from.
def check_portable(data: bytes | str) -> dict:
    try:
        held = json.loads(data)
        hashes, values, account, created = held["hashes"], held["secrets"], held["export_account"], held["created"]
        valid = (set(held) == {"hashes", "secrets", "export_account", "created"}
                 and all(rules.NAME.fullmatch(name) and rules.HASH.fullmatch(value) for name, value in hashes.items())
                 and all(name in PORTABLE_SECRETS or is_export_password(name) for name in values)
                 and set(created) == {name for name in values if is_export_password(name)}
                 and all(TIME.fullmatch(value) for value in created.values())
                 and all(isinstance(value, str) and 0 < len(value) <= 1024 and value.isprintable() for value in values.values())
                 and (account is None or rules.NAME.fullmatch(account)))
    except (ValueError, KeyError, TypeError, AttributeError):
        valid = False
    if not valid:
        raise StoreError("The passwords in the export are invalid.")
    return held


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
              "secret_times", "facts", "probe", "accounts", "add_account", "set_facts", "export_accounts", "imported_accounts",
              "merge_accounts", "write_files", "vault", "seal", "show_secrets", "renew_secret", "replace_password",
              "delete_account", "derive_export_password", "connect", "service_files", "export_passwords", "remove_export_password",
              "portable_secrets", "imported_secrets", "change_account", "commands",
              "add_command", "audit_events", "restore_files")

    def __init__(self, path: str | os.PathLike):
        # The guard runs as the project's owner and Luntu's helpers as user 1000; both share the file and its SQLite
        # journal through group 1000. SQLite creates new files with mode 0644 and copies the database mode to its
        # journal/WAL, so the database file itself must be group-writable (0660).
        previous = os.umask(0o002)
        self._mark: str | None = None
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

    def probe(self) -> dict:
        """The settings with the facts about image pins, for the host's read of one command."""
        facts = self.facts()
        return {"settings": self.settings(), "facts": {name: facts[name] for name in PIN_FACTS if name in facts}}

    def snapshot(self) -> dict:
        """What loaf needs for one command, read at once: of the secrets only the names."""
        return {"settings": self.settings(), "secrets": sorted(self.secret_times()), "facts": self.facts()}

    def fill(self, settings: Mapping[str, str], secrets: Mapping[str, str], accounts: Iterable[Mapping] = (),
             created: Mapping[str, str] | None = None) -> dict:
        """Add what the database does not hold yet: everything on the first start, later only new settings. Stored
        values always stay. Accounts are added only while there are none. created says since when a secret exists that an
        import brought."""
        with self._transaction():
            first = not self.db.execute("SELECT 1 FROM settings LIMIT 1").fetchone()
            for name, value in settings.items():
                self.db.execute("INSERT OR IGNORE INTO settings VALUES (?, ?, ?, ?)", (*split_name(name), value, value))
            present = self.secret_times()
            self.set_secrets({name: value for name, value in secrets.items() if name not in present}, created)
            if not self.db.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
                for account in accounts:
                    self._insert_account(account["name"], account["hash"], account["permissions"], account.get("id"),
                                         blocked=account.get("blocked", False))
        self._exported_accounts().unlink(missing_ok=True)
        self._exported_accounts().with_name(SECRETS_FILE).unlink(missing_ok=True)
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

    def set_secrets(self, values: Mapping[str, str | None], created: Mapping[str, str] | None = None) -> None:
        """Store new values, or remove those that are None. Once there is a vault, every value is encrypted for it. created
        says when a value was made that is not new."""
        with self._transaction():
            key = self._vault()
            for name, value in values.items():
                if value is None:
                    self.db.execute("DELETE FROM secrets WHERE name = ?", (name,))
                else:
                    self.db.execute("INSERT OR REPLACE INTO secrets (name, value, changed, sealed) VALUES (?, ?, ?, ?)",
                                    (name, vault.seal(key, name, value) if key else value, (created or {}).get(name) or now(),
                                     int(bool(key))))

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
        return present(self.vault())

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

    def renew_secret(self, name: str, value: str, files: Mapping[str, Mapping[str, str]], *,
                     account: str | None = None) -> None:
        """Replace one secret in the database and in the folders of its services, or nowhere. account is the one whose
        password the new export password comes from. The export password that it replaces stays as a former one."""
        with self._transaction():
            if name == EXPORT_PASSWORD:
                values = self._replace_export_password(value, now(), files)
                self._export_password_of(account)
            else:
                values = {name: value}
                self.set_secrets(values)
            self._write_changed(files, values)

    # --- Export passwords ---
    # The services' folders with the former export passwords beside the present one.
    def _with_former(self, files: Mapping[str, Mapping[str, str]]) -> dict[str, dict[str, str]]:
        former = {name: name for name in self.secret_times() if FORMER_PASSWORD.fullmatch(name)}
        return {service: {**names, **(former if EXPORT_PASSWORD in names.values() else {})} for service, names in files.items()}

    def export_passwords(self, files: Mapping[str, Mapping[str, str]]) -> list[dict]:
        """The export passwords, the present one first and then the newest, each with its name, value and day of creation.
        Encrypted ones come from their copies, so that no password is needed."""
        files, times = self._with_former(files), self.secret_times()
        values = {**self._copies(files), **self.secrets()}
        names = sorted((name for name in times if is_export_password(name)), key=lambda name: times[name], reverse=True)
        return [{"name": name, "value": values[name], "created": times[name]}
                for name in sorted(names, key=lambda name: name != EXPORT_PASSWORD) if values.get(name)]

    # Make value the export password. The one that it replaces stays as a former one, and those of an import are added. Returns
    # the new values, which the caller writes to the folders.
    def _replace_export_password(self, value: str, created: str, files: Mapping[str, Mapping[str, str]],
                                 former: Iterable[tuple[str, str]] = ()) -> dict[str, str]:
        held = {entry["name"]: entry for entry in self.export_passwords(files)}
        times = self.secret_times()
        if EXPORT_PASSWORD in times and EXPORT_PASSWORD not in held:
            raise StoreError(f"The present export password {MISSING_COPY}, so it cannot be kept for the exports that need it. "
                             "Nothing was changed. Write the copy back with 'loaf secrets encrypt' first.")
        present = held.pop(EXPORT_PASSWORD, None)
        changed: dict[str, str | None] = {}
        since: dict[str, str] = {}
        if present is None or present["value"] != value:
            changed[EXPORT_PASSWORD], since[EXPORT_PASSWORD] = value, created
        # One that is the present password again is no former one any more.
        changed.update({name: None for name, entry in held.items() if entry["value"] == value})
        known = {value, *(entry["value"] for entry in held.values())}
        for old, day in (*(((present["value"], present["created"]),) if present else ()), *former):
            if old in known:
                continue
            known.add(old)
            name = base = f"{EXPORT_PASSWORD}-{day[:10].replace('-', '')}"
            number = 1
            while name in times or name in changed:
                number += 1
                name = f"{base}-{number}"
            changed[name], since[name] = old, day
        self.set_secrets(changed, since)
        return {name: text for name, text in changed.items() if text is not None}

    def remove_export_password(self, name: str, files: Mapping[str, Mapping[str, str]]) -> None:
        """Forget a former export password, in the database and in its folder."""
        if FORMER_PASSWORD.fullmatch(name) is None or name not in self.secret_times():
            raise StoreError("Only a former export password can be removed. Nothing was changed.")
        with self._transaction():
            self.set_secrets({name: None})
        self._drop_removed(files)

    # Delete the copies of export passwords that the database does not hold any more.
    def _drop_removed(self, files: Mapping[str, Mapping[str, str]]) -> None:
        kept = self.secret_times()
        for service, names in files.items():
            if EXPORT_PASSWORD in names.values():
                for path in (self._secret_folder() / service).glob(f"{EXPORT_PASSWORD}-*"):
                    if FORMER_PASSWORD.fullmatch(path.name) and path.name not in kept:
                        path.unlink(missing_ok=True)

    def _export_password_of(self, identifier: str | None) -> None:
        self.db.execute("DELETE FROM facts WHERE name = ?", (EXPORT_ACCOUNT,))
        if identifier is not None:
            self.set_facts({EXPORT_ACCOUNT: identifier})

    def derive_export_password(self, identifier: str, password: str, files: Mapping[str, Mapping[str, str]], *,
                               follow: bool = False) -> bool:
        """Make the export password from the password of an administrator. With follow, only if it already comes from this
        account, after its password changed. Returns whether it was made."""
        if follow and self.facts().get(EXPORT_ACCOUNT) != identifier:
            return False
        if not rules.verify_password(password, self._hash(identifier)):
            raise self._wrong_password(identifier)
        if not follow and MANAGES not in present(self.account(identifier))["permissions"]:
            raise StoreError("Only the password of an administrator can become the export password.")
        self.renew_secret(EXPORT_PASSWORD, exportcrypt.from_luntu_password(password), files, account=identifier)
        return True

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
        files = self._with_former(files)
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
            return present(self.account(self._insert_account(name, hashed, permissions)))
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"There is already an account named {name}.") from exc

    def change_account(self, identifier: str, changes: Mapping) -> dict:
        """Change name, permissions, blocked or hash. A new password or a block ends the account's sessions."""
        if changes.get("hash") and self._owns_vault(identifier):
            raise self._host_only(identifier)
        with self._transaction():
            changed = self._change_account(identifier, changes)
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
        return present(self.account(identifier))

    def remove_account(self, identifier: str) -> None:
        if self._owns_vault(identifier):
            raise self._host_only(identifier)
        retired = json.loads(self.facts().get("retired_accounts", "[]"))
        if self.facts().get(EXPORT_ACCOUNT) == identifier:
            # The value stays: exports need it.
            self._export_password_of(None)
        self.db.execute("DELETE FROM accounts WHERE id = ?", (identifier,))
        self.set_facts({"retired_accounts": json.dumps(sorted({*retired, identifier}))})

    # --- Commands (CTL-12) ---
    @staticmethod
    def _command(row) -> dict:
        return {**dict(row), "arguments": json.loads(row["arguments"]), "docker": json.loads(row["docker"])}

    def add_command(self, account: str, kind: str, arguments: Mapping, title: str, docker: list[str], status: str,
                    result: str | None = None, *, progress: str | None = None, started: str | None = None) -> dict:
        time_ = now()
        cursor = self.db.execute(
            "INSERT INTO commands (time, account, type, arguments, title, docker, status, result, started, finished, "
            "progress) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (time_, account, kind, json.dumps(arguments), title, json.dumps(docker), status, result, started,
             None if status in ACTIVE else time_, progress))
        self.db.execute("DELETE FROM commands WHERE id <= ?", (present(cursor.lastrowid) - COMMANDS_KEPT,))
        return present(self.command(present(cursor.lastrowid)))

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
        self.db.execute("DELETE FROM audit WHERE id <= ?", (present(cursor.lastrowid) - AUDIT_KEPT,))
        return present(cursor.lastrowid)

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

    def portable_secrets(self, files: Mapping[str, Mapping[str, str]]) -> dict:
        """The passwords for an encrypted export. Encrypted secrets come from the copies in the services' folders, so that no
        password is needed. A blocked account has none to take along."""
        carried = {service: {file: secret for file, secret in names.items()
                             if secret in PORTABLE_SECRETS or is_export_password(secret)}
                   for service, names in self._with_former(files).items()}
        self._refuse_missing(carried)
        values = {**self._copies(carried), **self.secrets()}
        hashes = {row["id"]: row["hash"] for row in self.db.execute("SELECT id, hash FROM accounts WHERE blocked = 0")}
        times = self.secret_times()
        names = [*PORTABLE_SECRETS, *sorted(name for name in times if FORMER_PASSWORD.fullmatch(name))]
        held = {name: values[name] for name in names if values.get(name)}
        return {"hashes": hashes, "secrets": held, "export_account": self.facts().get(EXPORT_ACCOUNT),
                "created": {name: times[name] for name in held if is_export_password(name)}}

    def imported_secrets(self) -> dict | None:
        """The passwords that an import brought, until fill adds them."""
        path = self._exported_accounts().with_name(SECRETS_FILE)
        return check_portable(path.read_bytes()) if path.is_file() else None

    def merge_accounts(self, entries: Iterable[Mapping], blocked_hash: str, *, by: str | None = None,
                       passwords: Mapping | None = None, files: Mapping[str, Mapping[str, str]] | None = None) -> dict:
        """Add the accounts of an export to the ones that exist. Returns the names `{"added", "updated", "kept", "renamed"}`.

        No account is removed, and every account keeps its name, password and blocked state. An administrator that exists,
        and the account whose password encrypts the secrets, stay exactly as they are. Another account that exists gets
        the permissions of the export, but never becomes an administrator by it. A new account is blocked with a hash
        that matches no password; when its name is taken it is added as NAME.imported. IDs decide who is who, because
        they own the research data.

        With the passwords of an encrypted export, a new account keeps its password and is not blocked, and the OpenLIT and
        the export password are replaced, also in files, the services' folders. The export password that was here stays as a
        former one, and the former ones of the export join it."""
        hashes = passwords["hashes"] if passwords else {}
        merged: dict[str, list[str]] = {"added": [], "updated": [], "kept": [], "renamed": []}
        with self._transaction():
            current = {row["id"]: row for row in self.db.execute("SELECT * FROM accounts")}
            names = {row["name"] for row in current.values()}
            back = set()
            for entry in entries:
                permissions = sorted(entry["permissions"])
                existing = current.get(entry["id"])
                if existing is None:
                    name, number = entry["name"], 1
                    while name in names:
                        name = f"{entry['name'][:52]}.imported{number if number > 1 else ''}"
                        number += 1
                    names.add(name)
                    back.add(entry["id"])
                    self.db.execute("INSERT INTO accounts (id, name, hash, permissions, blocked, created) "
                                    "VALUES (?, ?, ?, ?, ?, ?)",
                                    (entry["id"], name, hashes.get(entry["id"], blocked_hash), json.dumps(permissions),
                                     int(entry["id"] not in hashes), now()))
                    merged["added"].append(name)
                    if name != entry["name"]:
                        merged["renamed"].append(name)
                    continue
                held = sorted(json.loads(existing["permissions"]))
                if held == permissions:
                    continue
                if MANAGES in held or MANAGES in permissions or self._owns_vault(entry["id"]):
                    merged["kept"].append(existing["name"])
                    continue
                self.db.execute("UPDATE accounts SET permissions = ?, revision = revision + 1 WHERE id = ?",
                                (json.dumps(permissions), entry["id"]))
                merged["updated"].append(existing["name"])
            # A deleted account that comes back is the same person again: its ID is in use.
            retired = json.loads(self.facts().get("retired_accounts", "[]"))
            self.set_facts({"retired_accounts": json.dumps(sorted(set(retired) - back))})
            if passwords:
                brought, created = passwords["secrets"], passwords["created"]
                files = present(files)
                values = {name: value for name, value in brought.items()
                          if name != rules.FIRST_PASSWORD and not is_export_password(name)}
                self.set_secrets(values)
                if EXPORT_PASSWORD in brought:
                    values.update(self._replace_export_password(
                        brought[EXPORT_PASSWORD], created[EXPORT_PASSWORD], files,
                        [(value, created[name]) for name, value in brought.items() if FORMER_PASSWORD.fullmatch(name)]))
                    # An account that was here keeps its own password, which does not make the imported export password.
                    source = passwords["export_account"]
                    self._export_password_of(source if source in back and source in hashes else None)
                self._write_changed(files, values)
                self.add_audit("secrets.imported", by or "host", {"names": sorted(values), "result": "ok"})
            if any(merged.values()):
                self.add_audit("accounts.merged", by or "host", {**merged, "result": "ok"})
        return merged

    def write_files(self, files: Mapping[str, Mapping[str, str]]) -> None:
        """Write the secrets that services read as files: one folder of Luntu's volume per service, which mounts only
        its own. Their value is named by its secret, so that no secret leaves the database for this call. An encrypted
        secret stays as the folders have it; one that no folder has is replaced by a new value."""
        with self._transaction():
            self._place_files()
            files = self._with_former(files)
            self._refuse_missing(files)
            self._write_files(files, {**self._copies(files), **self.secrets()})
        self._drop_removed(files)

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
            files = self._with_former(files)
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

    # Write only the files of the secrets that values holds.
    def _write_changed(self, files: Mapping[str, Mapping[str, str]], values: Mapping[str, str]) -> None:
        self._write_files({service: {file: secret for file, secret in names.items() if secret in values}
                           for service, names in self._with_former(files).items()}, values)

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


def probe(path: str | os.PathLike | None = None) -> dict | None:
    """Store.probe without creating or modifying the database; None when it does not exist."""
    database = Path(path or database_path())
    if not database.is_file():
        return None
    try:
        with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True, timeout=20)) as reader:
            reader.row_factory = sqlite3.Row
            settings = {setting_name(row["section"], row["key"]): row["value"] for row in
                        reader.execute("SELECT section, key, value FROM settings ORDER BY section, key")}
            facts = {row["name"]: row["value"] for row in reader.execute(
                f"SELECT name, value FROM facts WHERE name IN ({', '.join('?' for _ in PIN_FACTS)})", PIN_FACTS)}
    except sqlite3.Error as exc:
        raise StoreError(f"Cannot read the settings database: {exc}") from exc
    return {"settings": settings, "facts": facts}


# Answer one call of RemoteStore on standard input.
def main() -> int:
    os.umask(0o002)
    request = json.load(sys.stdin)
    method = request["method"]
    if method not in Store.REMOTE:
        print(json.dumps({"error": "unknown method"}))
        return 1
    answer: Any
    try:
        if method == "exists":
            answer = exists()
        elif method == "stored":
            answer = stored()
        elif method == "probe":
            answer = probe()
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
