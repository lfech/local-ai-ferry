# tests/test_vault.py - Secrets encrypted with the Luntu administrator's password (docs/proposals/done/secret-encryption.md).
"""The store over a temporary Luntu volume, its remote calls, the command guard's routes and loaf secrets. scrypt runs
with a low cost here, except where its cost is the subject."""

from contextlib import closing, redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from loaf import accounts, activity, cli, config, luntu, store
from tests import StockDefaultsTestCase, test_guard

HAS_NACL = importlib.util.find_spec("nacl") is not None
PASSWORD = "Correct-Horse-1"
FILES = luntu.SECRET_FILES
VALUES = {secret.id: f"plain-{secret.id}-0123456789" for secret in luntu.SECRETS}


# A deployment's volume with every secret, the account admin and the services' folders.
def volume(case: unittest.TestCase) -> tuple[Path, store.Store]:
    folder = tempfile.TemporaryDirectory(prefix="loaf-vault-")
    case.addCleanup(folder.cleanup)
    root = Path(folder.name)
    (root / "settings").mkdir()
    target = store.Store(root / "settings/loaf.db")
    case.addCleanup(target.close)
    target.set_secrets(VALUES)
    target.add_account("admin", accounts.hash_password(PASSWORD), list(accounts.ALL))
    target.write_files(FILES)
    return root, target


def cheap(case: unittest.TestCase) -> None:
    patcher = mock.patch.multiple(accounts, SCRYPT_N=2 ** 4)
    patcher.start()
    case.addCleanup(patcher.stop)
    # The defaults of hash_password are bound when the module loads.
    original = accounts.hash_password
    patcher = mock.patch.object(accounts, "hash_password", lambda password, n=2 ** 4: original(password, n=n))
    patcher.start()
    case.addCleanup(patcher.stop)


@unittest.skipUnless(HAS_NACL, "Install PyNaCl (the loaf/luntu image has it) to run the encryption tests.")
class StoreTests(unittest.TestCase):
    def setUp(self):
        cheap(self)
        self.root, self.store = volume(self)

    def state(self) -> tuple:
        rows = [tuple(row) for table in ("secrets", "vault", "accounts") for row in self.store.db.execute(f"SELECT * FROM {table}")]
        return rows, {str(path): path.read_bytes() for path in sorted((self.root / "secrets").rglob("*")) if path.is_file()}

    def names(self) -> set[str]:
        return set(VALUES) - {accounts.FIRST_PASSWORD}

    # No value is left in the file, its free pages or a journal, and no method returns a ciphertext as a value.
    def test_sealing_leaves_no_plain_value_in_the_database(self):
        self.assertIn(VALUES["terminal-key"].encode(), (self.root / "settings/loaf.db").read_bytes())
        answer = self.store.seal("admin", PASSWORD)
        self.assertEqual((answer["account"], answer["name"]), ("admin", "admin"))
        content = b"".join(path.read_bytes() for path in (self.root / "settings").iterdir())
        for value in (*VALUES.values(), PASSWORD):
            self.assertNotIn(value.encode(), content)
        self.assertEqual(self.store.secrets(), {})
        self.assertEqual(set(self.store.snapshot()["secrets"]), self.names())
        self.assertNotIn(accounts.FIRST_PASSWORD, self.store.secret_times())
        self.assertEqual(self.store.show_secrets(PASSWORD), {name: VALUES[name] for name in self.names()})
        self.assertEqual(self.store.show_secrets(PASSWORD, ["terminal-key"]), {"terminal-key": VALUES["terminal-key"]})

    def test_a_wrong_password_changes_nothing_and_shows_nothing(self):
        before = self.state()
        with self.assertRaisesRegex(store.WrongPassword, "the Luntu account admin"):
            self.store.seal("admin", "wrong")
        self.assertEqual(self.state(), before)
        with self.assertRaises(store.StoreError):
            self.store.seal("missing", PASSWORD)
        self.store.seal("admin", PASSWORD)
        before = self.state()
        for password in ("wrong", None, ""):
            with self.assertRaises(store.WrongPassword):
                self.store.show_secrets(password)
        with self.assertRaisesRegex(store.StoreError, "encrypted already"):
            self.store.seal("admin", PASSWORD)
        with self.assertRaises(store.WrongPassword):
            self.store.change_password("admin", "wrong", "Another-Pass-1")
        with self.assertRaises(accounts.AccountError):
            self.store.change_password("admin", PASSWORD, "short")
        self.assertEqual(self.state(), before)

    def test_swapped_and_changed_values_are_refused(self):
        self.store.seal("admin", PASSWORD)
        rows = dict(self.store.db.execute("SELECT name, value FROM secrets").fetchall())
        self.store.db.execute("UPDATE secrets SET value = ? WHERE name = 'terminal-key'", (rows["luntu-gate-key"],))
        with self.assertRaisesRegex(store.StoreError, "terminal-key was changed"):
            self.store.show_secrets(PASSWORD, ["terminal-key"])
        changed = ("A" if rows["terminal-key"][40] != "A" else "B").join((rows["terminal-key"][:40], rows["terminal-key"][41:]))
        for value in (changed, "not base64 at all", ""):
            self.store.db.execute("UPDATE secrets SET value = ? WHERE name = 'terminal-key'", (value,))
            with self.assertRaisesRegex(store.StoreError, "terminal-key was changed"):
                self.store.show_secrets(PASSWORD, ["terminal-key"])
        self.assertEqual(self.store.show_secrets(PASSWORD, ["luntu-gate-key"]), {"luntu-gate-key": VALUES["luntu-gate-key"]})
        # Another public key would collect the next values for somebody else.
        self.store.db.execute("UPDATE vault SET public = ?", ("A" * 43 + "=",))
        with self.assertRaisesRegex(store.StoreError, "key of the encrypted secrets was changed"):
            self.store.show_secrets(PASSWORD, ["luntu-gate-key"])

    def test_new_and_renewed_values_are_sealed_without_the_password(self):
        self.store.seal("admin", PASSWORD)
        self.store.renew_secret("openlit-clickhouse", "renewed-value-0123456789", FILES)
        self.store.fill({}, {"added-secret": "added-value-0123456789", "terminal-key": "ignored"})
        content = (self.root / "settings/loaf.db").read_bytes()
        for value in (b"renewed-value", b"added-value"):
            self.assertNotIn(value, content)
        shown = self.store.show_secrets(PASSWORD)
        self.assertEqual((shown["openlit-clickhouse"], shown["added-secret"], shown["terminal-key"]),
                         ("renewed-value-0123456789", "added-value-0123456789", VALUES["terminal-key"]))
        for service in ("openlit", "clickhouse"):
            self.assertEqual((self.root / "secrets" / service / "openlit-clickhouse").read_text(), "renewed-value-0123456789")

    def test_a_failed_file_leaves_the_old_secret_in_both_places(self):
        self.store.seal("admin", PASSWORD)
        before = self.state()
        with mock.patch.object(Path, "write_text", side_effect=OSError("no space left")), self.assertRaises(OSError):
            self.store.renew_secret("openlit-clickhouse", "renewed-value-0123456789", FILES)
        self.assertEqual(self.state(), before)

    # F9: a lost copy comes from another service's folder, or back from the vault with the password; never a new value.
    def test_missing_files_come_from_another_service_or_from_the_vault(self):
        self.store.seal("admin", PASSWORD)
        (self.root / "secrets/clickhouse/openlit-clickhouse").unlink()
        self.assertEqual(self.store.connect(FILES), self.store.facts())
        self.assertEqual((self.root / "secrets/clickhouse/openlit-clickhouse").read_text(), VALUES["openlit-clickhouse"])
        (self.root / "secrets/terminal/terminal-server-key").unlink()
        before = self.state()
        for refused in (lambda: self.store.connect(FILES), lambda: self.store.replace_password(
                "admin", accounts.hash_password("Another-Pass-1"), FILES)):
            with self.assertRaisesRegex(store.StoreError, "terminal-key has no copy.*loaf secrets encrypt.*admin"):
                refused()
            self.assertEqual(self.state(), before)
        with self.assertRaises(store.WrongPassword):
            self.store.restore_files(FILES, "wrong-password-1")
        self.assertEqual(self.state(), before)
        self.assertEqual(self.store.restore_files(FILES, PASSWORD), ["terminal-key"])
        self.assertEqual((self.root / "secrets/terminal/terminal-server-key").read_text(), VALUES["terminal-key"])
        self.assertEqual(self.store.restore_files(FILES, PASSWORD), [])
        self.store.connect(FILES)
        # A renewal that stopped between two services: the newer file wins.
        stale = self.root / "secrets/openlit/openlit-clickhouse"
        os.utime(stale, ns=(1, 1))
        newer = self.root / "secrets/clickhouse/openlit-clickhouse"
        newer.unlink()
        newer.write_text("newer-value-0123456789")
        self.store.write_files(FILES)
        self.assertEqual(stale.read_text(), "newer-value-0123456789")

    # An error or a kill at any point leaves a value that the database and the services share, at the latest after a start.
    def test_a_renewal_that_fails_at_the_commit_keeps_the_old_files(self):
        self.store.seal("admin", PASSWORD)
        before, real = self.folder_state(), self.store.db
        class Failing:
            in_transaction = property(lambda _: real.in_transaction)
            def __getattr__(self, name):
                return getattr(real, name)
            def execute(self, statement, *arguments):
                if statement == "COMMIT":
                    raise sqlite3.OperationalError("disk I/O error")
                return real.execute(statement, *arguments)
        self.store.db = Failing()
        try:
            with self.assertRaises(sqlite3.OperationalError):
                self.store.renew_secret("terminal-key", "f" * 64, FILES)
        finally:
            self.store.db = real
        self.assertEqual(self.folder_state(), before)
        self.assertEqual(self.store.show_secrets(PASSWORD)["terminal-key"], VALUES["terminal-key"])

    def test_a_renewal_that_is_killed_is_completed_or_undone_by_the_next_start(self):
        self.store.seal("admin", PASSWORD)
        before = self.folder_state()
        # Killed after the commit: the new value counts.
        with mock.patch.object(store.Store, "_place_files", autospec=True, side_effect=self.killed), \
                self.assertRaises(KeyboardInterrupt):
            self.store.renew_secret("terminal-key", "f" * 64, FILES)
        self.assertEqual({path: value for path, value in self.folder_state().items() if not Path(path).name.startswith(".")}, before)
        self.store.write_files(FILES)
        self.assertEqual({self.folder_state()[path] for path in before if path.endswith("terminal-server-key")}, {"f" * 64})
        self.assertEqual(self.store.show_secrets(PASSWORD)["terminal-key"], "f" * 64)
        self.assertEqual(set(self.folder_state()), set(before))
        self.assertNotIn(store.WAITING_FILES, self.store.facts())
        # Killed before the commit: the file that was left counts for nothing and goes.
        left = self.root / "secrets/terminal/.terminal-server-key.0123456789abcdef"
        left.write_text("never committed")
        self.store.write_files(FILES)
        self.assertEqual((left.exists(), self.store.show_secrets(PASSWORD)["terminal-key"]), (False, "f" * 64))

    def folder_state(self):
        return {str(path): path.read_text() for path in (self.root / "secrets").rglob("*") if path.is_file()}

    @staticmethod
    def killed(own):
        if not own.db.in_transaction:
            raise KeyboardInterrupt

    def test_changing_the_password_keeps_the_values_and_locks_out_the_old_one(self):
        self.store.seal("admin", PASSWORD)
        self.store.change_password("admin", PASSWORD, "Another-Pass-1")
        self.assertEqual(self.store.account("admin")["revision"], 2)
        with self.assertRaises(store.WrongPassword):
            self.store.show_secrets(PASSWORD)
        self.assertEqual(self.store.show_secrets("Another-Pass-1", ["terminal-key"]), {"terminal-key": VALUES["terminal-key"]})
        # The password of another account has nothing to do with them.
        self.store.add_account("bob", accounts.hash_password("Bobs-Password-1"), [])
        self.store.change_password("bob", "Bobs-Password-1", "Bobs-Password-2")
        self.assertEqual(set(self.store.show_secrets("Another-Pass-1")), self.names())

    def test_a_password_that_is_replaced_without_the_old_one_reopens_the_secrets(self):
        self.store.seal("admin", PASSWORD)
        hashed = accounts.hash_password("Another-Pass-1")
        before = self.state()
        # Without the services' folders, and with a helper that fails, everything stays.
        for refused in (lambda: self.store.replace_password("admin", hashed),
                        lambda: self.store.change_account("admin", {"hash": hashed}),
                        lambda: self.store.remove_account("admin"), lambda: self.store.delete_account("admin")):
            with self.assertRaises(store.StoreError):
                refused()
        with mock.patch.object(store.Store, "_write_files", side_effect=OSError("disk")), self.assertRaises(OSError):
            self.store.replace_password("admin", hashed, FILES)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.store.audit_events(), [])
        self.assertTrue(self.store.replace_password("admin", hashed, FILES, first="Another-Pass-1", by="max (host)"))
        self.assertIsNone(self.store.vault())
        event, = self.store.audit_events()
        self.assertEqual((event["kind"], event["account"], event["account_name"], event["target_name"], event["detail"]),
                         ("secrets.open", "max (host)", None, "admin",
                          {"id": "admin", "reason": "password reset", "result": "ok"}))
        self.assertEqual(self.store.secrets(), {**VALUES, accounts.FIRST_PASSWORD: "Another-Pass-1"})
        self.store.seal("admin", "Another-Pass-1")
        self.assertFalse(self.store.replace_password(
            self.store.add_account("bob", hashed, [])["id"], hashed, FILES))
        self.assertIsNotNone(self.store.vault())
        self.assertEqual(len(self.store.audit_events()), 1)  # nothing was reopened for bob

    def test_a_removed_or_dropped_account_reopens_the_secrets(self):
        self.store.add_account("bob", accounts.hash_password(PASSWORD), list(accounts.ALL))
        self.store.seal("bob", PASSWORD)
        entries = [{"id": "admin", "name": "admin", "permissions": list(accounts.ALL)}]
        before = self.state()
        with self.assertRaises(store.StoreError):
            self.store.restore_accounts(entries, accounts.NO_ACCOUNT)
        self.assertEqual(self.state(), before)
        self.store.restore_accounts(entries, accounts.NO_ACCOUNT, FILES)
        self.assertEqual((self.store.vault(), self.store.secrets()["terminal-key"]), (None, VALUES["terminal-key"]))
        self.store.seal("admin", PASSWORD)
        self.assertTrue(self.store.delete_account("admin", FILES))
        self.assertEqual([(e["kind"], e["account"], e["target_name"], e["detail"]["reason"]) for e in self.store.audit_events()],
                         [("secrets.open", "host", "admin", "account deleted"),
                          ("secrets.open", "host", "bob", "account dropped by a restore")])
        self.assertEqual(self.store.secrets(), {name: VALUES[name] for name in self.names()})

    # Issue 31: a restore whose administrators have no password keeps the current ones until one of them gets one.
    def test_a_restore_keeps_the_administrator_until_a_restored_one_has_a_password(self):
        entries = [{"id": "admin-x", "name": "admin", "permissions": list(accounts.ALL)},
                   {"id": "eve", "name": "eve", "permissions": ["r.view"]}]
        answer = self.store.restore_accounts(entries, accounts.NO_ACCOUNT, FILES, by="max (host)")
        self.assertEqual(answer, {"held": [{"id": "admin", "name": "admin.kept"}]})
        found = {row["id"]: row for row in self.store.accounts()}
        self.assertEqual((found["admin"]["name"], found["admin"]["blocked"], found["admin-x"]["name"],
                          found["admin-x"]["blocked"], found["eve"]["blocked"]),
                         ("admin.kept", False, "admin", True, True))
        self.assertTrue(accounts.verify_password(PASSWORD, self.store.sign_in("admin.kept")[1]))
        self.assertEqual(self.store.held_administrators(), [{"id": "admin", "name": "admin.kept", "removed": True, "follows": None, "until": ["admin"]}])
        held, = [e for e in self.store.audit_events() if e["kind"] == "accounts.held"]
        self.assertEqual((held["account"], held["detail"]["held"]), ("max (host)", ["admin.kept"]))
        # A password for a restored account that is no administrator, or for the kept one, releases nothing.
        hashed = accounts.hash_password(PASSWORD)
        self.store.replace_password("eve", hashed, FILES, unblock=True)
        self.store.change_password("admin", PASSWORD, "Another-Pass-1")
        self.assertEqual(len(self.store.held_administrators()), 1)
        self.store.replace_password("admin-x", hashed, FILES, unblock=True, by="max (host)")
        self.assertEqual(([row["id"] for row in self.store.accounts()], self.store.held_administrators()),
                         (["admin-x", "eve"], []))
        self.assertIn("admin", json.loads(self.store.facts()["retired_accounts"]))
        released = self.store.audit_events(1)[0]
        self.assertEqual((released["kind"], released["account"], released["detail"]["removed"]),
                         ("accounts.released", "max (host)", ["admin.kept"]))

    # The hold names the restored administrators; a password ends it only together with lifting the block, in either order.
    def test_a_blocked_restored_administrator_ends_the_hold_once_it_has_a_password_and_no_block(self):
        entries = [{"id": "chief", "name": "chief", "permissions": list(accounts.ALL)}]
        self.store.restore_accounts(entries, accounts.NO_ACCOUNT, FILES)
        self.assertEqual(self.store.held_administrators()[0]["until"], ["chief"])
        # Unblocked without a password: nobody can sign in as chief, the hold stays.
        self.store.change_account("chief", {"blocked": False})
        self.assertEqual(len(self.store.held_administrators()), 1)
        self.store.change_account("chief", {"blocked": True})
        # A password from the account panel keeps the block: the hold stays until the block is lifted.
        self.store.replace_password("chief", accounts.hash_password(PASSWORD))
        self.assertEqual(len(self.store.held_administrators()), 1)
        self.store.change_account("chief", {"blocked": False})
        self.assertEqual((self.store.held_administrators(), self.store.account("admin")), ([], None))

    def test_a_kept_administrator_in_the_export_follows_it(self):
        entries = [{"id": "admin", "name": "boss", "permissions": ["r.view"]},
                   {"id": "new", "name": "new", "permissions": list(accounts.ALL)}]
        self.assertEqual(self.store.restore_accounts(entries, accounts.NO_ACCOUNT, FILES)["held"],
                         [{"id": "admin", "name": "admin"}])
        self.assertEqual(self.store.account("admin")["permissions"], sorted(accounts.ALL))
        self.assertEqual(self.store.held_administrators(),
                         [{"id": "admin", "name": "admin", "removed": False, "follows": "boss", "until": ["new"]}])
        self.store.replace_password("new", accounts.hash_password(PASSWORD), FILES, unblock=True)
        kept = self.store.account("admin")
        self.assertEqual((kept["name"], kept["permissions"], kept["blocked"]), ("boss", ["r.view"], False))
        # A restore with a usable restored administrator keeps nobody.
        self.assertEqual(self.store.restore_accounts([{"id": "new", "name": "new", "permissions": list(accounts.ALL)}],
                                                     accounts.NO_ACCOUNT, FILES), {"held": []})
        self.assertEqual([row["id"] for row in self.store.accounts()], ["new"])

    def test_a_kept_administrator_that_encrypts_the_secrets_leaves_only_through_the_host(self):
        self.store.seal("admin", PASSWORD)
        entries = [{"id": "other", "name": "other", "permissions": list(accounts.ALL)}]
        self.store.restore_accounts(entries, accounts.NO_ACCOUNT, FILES)
        self.assertIsNotNone(self.store.vault())
        # The guard has no service folders: the kept administrator stays, and says so in Activity.
        self.store.replace_password("other", accounts.hash_password(PASSWORD), unblock=True)
        self.assertIsNotNone(self.store.account("admin"))
        self.assertEqual(self.store.held_administrators(),
                         [{"id": "admin", "name": "admin", "removed": True, "follows": None, "until": ["other"]}])
        self.assertEqual(self.store.audit_events(1)[0]["detail"]["kept"], ["admin"])
        self.assertIsNotNone(self.store.vault())
        self.assertTrue(self.store.delete_account("admin", FILES))
        self.assertEqual((self.store.held_administrators(), self.store.vault()), ([], None))

    # An administrator for the hold manages users: an export of an earlier release, which lacks newer permissions, counts.
    def test_an_administrator_of_an_older_export_with_its_password_ends_no_hold(self):
        older = [permission for permission in accounts.ALL if permission != "r.all.write"]
        self.assertEqual(self.store.restore_accounts([{"id": "admin", "name": "admin", "permissions": older}],
                                                     accounts.NO_ACCOUNT, FILES), {"held": []})
        self.assertEqual(self.store.account("admin")["permissions"], sorted(older))
        # One that does not manage users is no administrator for it, whatever else it holds.
        self.store.add_account("bob", accounts.hash_password(PASSWORD), list(accounts.ALL))
        entries = [{"id": "admin", "name": "admin", "permissions": [p for p in accounts.ALL if p != "x.users"]},
                   {"id": "bob", "name": "bob", "permissions": ["r.view"]}]
        self.assertEqual([entry["id"] for entry in self.store.restore_accounts(entries, accounts.NO_ACCOUNT, FILES)["held"]],
                         ["admin", "bob"])

    # A database of v0.13.1 has neither the vault table nor the marker.
    def test_an_older_database_is_extended(self):
        path = self.root / "settings/old.db"
        with closing(sqlite3.connect(path)) as old:
            old.execute("CREATE TABLE secrets (name TEXT PRIMARY KEY, value TEXT NOT NULL, changed TEXT NOT NULL)")
            old.execute("INSERT INTO secrets VALUES ('terminal-key', 'old-value-0123456789', '2026-12-01T00:00:00Z')")
            old.commit()
        with closing(store.Store(path)) as target:
            self.assertEqual((target.vault(), target.secrets()), (None, {"terminal-key": "old-value-0123456789"}))
            # The hash of that release has a lower cost: sealing replaces it, or it would be the easier target.
            weak = accounts.hash_password(PASSWORD, n=2)
            target.add_account("admin", weak, list(accounts.ALL))
            target.seal("admin", PASSWORD)
            found, hashed = target.sign_in("admin")
            self.assertEqual((found["revision"], hashed.split("$")[1]), (1, "16"))
            self.assertEqual(target.show_secrets(PASSWORD), {"terminal-key": "old-value-0123456789"})


class CostTests(unittest.TestCase):
    def test_the_hash_and_the_key_have_the_same_cost(self):
        stored = accounts.hash_password(PASSWORD)
        self.assertTrue(stored.startswith("scrypt$65536$8$1$"))
        self.assertTrue(accounts.NO_ACCOUNT.startswith("scrypt$65536$8$1$"))
        self.assertTrue(accounts.verify_password(PASSWORD, stored))
        self.assertFalse(accounts.verify_password(PASSWORD, accounts.NO_ACCOUNT))
        self.assertFalse(accounts.weak(stored))
        self.assertTrue(accounts.weak(accounts.hash_password(PASSWORD, n=2 ** 14)))

    def test_admin_is_asked_and_every_administrator_without_it(self):
        def entry(name, permissions=accounts.ALL, blocked=False):
            return {"id": name, "name": name, "permissions": list(permissions), "blocked": blocked}

        self.assertEqual([row["id"] for row in accounts.keepers([entry("bob"), entry("admin")])], ["admin"])
        for unable in ([], [entry("admin", ["s.view"])], [entry("admin", blocked=True)]):
            people = [entry("bob"), entry("carol"), entry("dave", ["s.view"]), *unable]
            self.assertEqual([row["id"] for row in accounts.keepers(people)], ["bob", "carol"])


# How the host reaches the store: containers of the image, which can be older than this loaf.
class RemoteTests(unittest.TestCase):
    def run_helper(self, answer: dict):
        run = mock.Mock(return_value=subprocess.CompletedProcess([], 1, json.dumps(answer), ""))
        patcher = mock.patch.object(luntu.subprocess, "run", run)  # enterContext needs Python 3.11
        patcher.start()
        self.addCleanup(patcher.stop)
        return run

    def test_an_older_image_is_named_with_the_command_that_builds_it(self):
        run = self.run_helper({"error": "unknown method"})
        target = luntu.remote(Path("/"), "loaf")
        for call in (target.vault, lambda: target.renew_secret("terminal-key", "a-new-value", FILES),
                     lambda: target.replace_password("admin", "hash", FILES), lambda: target.connect(FILES)):
            with self.assertRaisesRegex(luntu.LuntuError, "Nothing was changed.*loaf build luntu"):
                call()
        self.assertTrue(all("a-new-value" not in " ".join(call.args[0]) for call in run.call_args_list))
        self.assertIn("none", run.call_args.args[0][run.call_args.args[0].index("--log-driver") + 1])

    # A start asks the image first and changes neither the database nor a file of a deployment that it does not understand.
    def test_a_start_with_an_older_image_changes_nothing(self):
        calls = []

        def answer(command, **options):
            calls.append(json.loads(options["input"])["method"])
            return subprocess.CompletedProcess([], 1, json.dumps({"error": "unknown method"}), "")

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(luntu, "require_image"), \
                mock.patch.object(luntu, "prepare_volumes", return_value="0"), \
                mock.patch.object(luntu.training, "ensure_sources_dir"), \
                mock.patch.object(luntu.subprocess, "run", side_effect=answer), self.assertRaises(luntu.LuntuError):
            luntu.prepare(luntu.Deployment(Path(folder), Path(folder), "loaf"), config.Settings(), (), {}, reload=None)
        self.assertEqual(calls, ["vault"])

    def test_a_wrong_password_keeps_its_kind(self):
        self.run_helper({"error": "This is not the password.", "kind": "password"})
        with self.assertRaises(store.WrongPassword):
            luntu.remote(Path("/"), "loaf").show_secrets("wrong")

    # Its containers keep running after a build; their guard would take the encrypted text for its keys.
    def test_a_guard_of_an_earlier_release_is_refused(self):
        for mounts, refused in (("/luntu /var/run/docker.sock ", True), ("/luntu/settings /run/secrets ", False), (None, False)):
            answers = [subprocess.CompletedProcess([], 0, "abc\n" if mounts else "", ""),
                       subprocess.CompletedProcess([], 0, mounts or "", "")]
            with self.subTest(mounts), mock.patch.object(luntu.subprocess, "run", side_effect=answers):
                if refused:
                    with self.assertRaisesRegex(luntu.LuntuError, "loaf run luntu"):
                        luntu.require_current_guard(Path("/"), "loaf")
                else:
                    luntu.require_current_guard(Path("/"), "loaf")

    def test_an_insight_image_without_secret_files_is_refused(self):
        for output, code, refused in (("files\n", 0, False), ("\n", 0, True), ("", 1, False)):
            result = subprocess.CompletedProcess([], code, output, "")
            with self.subTest(output=output, code=code), mock.patch.object(luntu.subprocess, "run", return_value=result):
                if refused:
                    with self.assertRaisesRegex(luntu.LuntuError, "loaf build openlit"):
                        luntu.require_openlit_image(Path("/"), "loaf")
                else:
                    luntu.require_openlit_image(Path("/"), "loaf")


@unittest.skipUnless(HAS_NACL and test_guard.HAS_AIOHTTP, "Install PyNaCl and aiohttp to run the guard's encryption tests.")
class GuardTests(unittest.IsolatedAsyncioTestCase):
    headers, call, sign_in, helper = (getattr(test_guard.GuardHttpTests, name) for name in ("headers", "call", "sign_in", "helper"))

    async def asyncSetUp(self):
        cheap(self)
        await test_guard.GuardHttpTests.asyncSetUp(self)
        self.addAsyncCleanup(self.client.close)
        self.addCleanup(self.temp.cleanup)
        self.password = test_guard.PASSWORDS["admin"]

    async def post(self, path, body, *, account="admin", expect=200):
        return await self.call("POST", f"/auth/{path}", account=account, key=test_guard.GATE_KEY, body=body, expect=expect)

    async def test_sealing_showing_and_the_state(self):
        self.assertEqual((await self.call("GET", "/me", account="viewer"))["secrets"],
                         {"sealed": False, "account": "admin", "ask": False})
        self.assertIn("Only admin", (await self.post("secrets/seal", {"password": "x"}, account="viewer", expect=403))["error"])
        await self.post("secrets/seal", {}, expect=400)
        wrong = await self.post("secrets/seal", {"password": "wrong"}, expect=400)
        self.assertEqual(wrong["error"], "This is not the password of the Luntu account admin.")
        self.assertIsNone(self.store.vault())
        sealed = {"sealed": True, "account": "admin", "ask": False}
        self.assertEqual(await self.post("secrets/seal", {"password": self.password}), {"secrets": sealed})
        self.assertEqual((await self.call("GET", "/me"))["secrets"], sealed)
        await self.post("secrets/seal", {"password": self.password}, expect=409)
        rows = await self.call("GET", "/system/secrets", account="viewer")
        self.assertTrue(all(row["sealed"] == row["stored"] for row in rows))

        missing = await self.post("secrets/luntu-gate-key/show", {}, expect=400)
        self.assertIn("password of admin", missing["error"])
        await self.post("secrets/luntu-gate-key/show", {"password": "wrong"}, expect=400)
        await self.post("secrets/luntu-gate-key/show", {"password": self.password}, account="viewer", expect=403)
        shown = await self.post("secrets/luntu-gate-key/show", {"password": self.password})
        self.assertEqual(shown, {"value": test_guard.GATE_KEY})
        trail = json.dumps([self.store.audit_events(), self.store.commands()])
        self.assertIn("wrong password", trail)
        for value in (self.password, test_guard.GATE_KEY, "scrypt$"):
            self.assertNotIn(value, trail)

    async def test_wrong_passwords_lock_the_check_for_a_minute(self):
        await self.post("secrets/seal", {"password": self.password})
        for _ in range(test_guard.guard.PASSWORD_FAILURES):
            await self.post("secrets/luntu-gate-key/show", {"password": "wrong"}, expect=400)
        # The right password and the other route of the same account wait too.
        await self.post("secrets/luntu-gate-key/show", {"password": self.password}, expect=429)
        await self.post("password", {"current": self.password, "new": "Another-Pass-1"}, expect=429)
        later = test_guard.guard.time.monotonic() + test_guard.guard.PASSWORD_LOCK_SECONDS + 1
        with mock.patch.object(test_guard.guard, "time", SimpleNamespace(monotonic=lambda: later)):
            await self.post("secrets/luntu-gate-key/show", {"password": self.password})

    async def test_the_routes_need_the_gate_and_the_actor(self):
        for headers in ({"Authorization": f"Bearer {test_guard.GATE_KEY}"}, self.headers("admin"),
                        {**self.headers("admin", test_guard.GATE_KEY), "X-Loaf-Account": "viewer"}):
            for path in ("/auth/password", "/auth/secrets/seal", "/auth/secrets/terminal-key/show"):
                answer = await self.client.post(path, headers=headers, json={"password": self.password})
                self.assertEqual(answer.status, 401)
        await self.call("POST", "/system/secrets/luntu-gate-key/show", expect=404)

    # CFG-9: a web app under foreign control holds the guard key and the actor token of whoever uses it.
    async def test_nobody_undoes_the_encryption_over_http(self):
        self.store.add_account("bob", accounts.hash_password("Bobs-Password-1"), list(accounts.ALL))
        listed = {entry["id"]: entry["encrypts"] for entry in await self.call("GET", "/accounts")}
        self.assertFalse(any(listed.values()))
        await self.post("secrets/seal", {"password": self.password})
        before, vault = self.store.sign_in("admin"), self.store.vault()
        for account in ("admin", "bob"):
            # With the guard key: the routes that answer with a password do not exist, and the gate's refuse this key.
            await self.call("POST", "/accounts/admin/password", account=account, expect=404)
            await self.call("POST", "/accounts", account=account, body={"name": "eve", "permissions": []}, expect=405)
            for path in ("/auth/accounts/admin/password", "/auth/accounts"):
                await self.call("POST", path, account=account, body={"name": "eve", "permissions": []}, expect=401)
            for refused in (await self.call("DELETE", "/accounts/admin", account=account, expect=409),
                            await self.post("accounts/admin/password", {}, account=account, expect=409)):
                self.assertIn("loaf research ui-account admin", refused["error"])
        # The gate key alone, without an actor token, creates and resets nothing.
        for path in ("/auth/accounts/bob/password", "/auth/accounts"):
            response = await self.client.post(path, headers={"Authorization": f"Bearer {test_guard.GATE_KEY}"}, json={})
            self.assertEqual(response.status, 401)
        self.assertEqual((self.store.sign_in("admin"), self.store.vault(), self.store.secrets()), (before, vault, {}))
        self.assertIsNone(next((entry for entry in self.store.accounts() if entry["name"] == "eve"), None))
        listed = {entry["id"]: entry["encrypts"] for entry in await self.call("GET", "/accounts")}
        self.assertEqual((listed.pop("admin"), any(listed.values())), (True, False))
        # Other accounts can still be reset and deleted.
        self.assertTrue((await self.post("accounts/bob/password", {}))["password"])
        await self.call("DELETE", "/accounts/bob")

    async def test_a_restore_from_luntu_keeps_the_account_that_encrypts(self):
        self.store.add_account("bob", accounts.hash_password("Bobs-Password-1"), list(accounts.ALL))
        await self.post("secrets/seal", {"password": self.password})
        before, vault = (self.store.sign_in("admin"), self.store.account("admin")["permissions"]), self.store.vault()
        prepared = Path(self.store.path()).with_name(store.ACCOUNTS_FILE)
        bob = {"id": "bob", "name": "bob", "permissions": list(accounts.ALL)}
        with mock.patch.object(luntu, "in_guard", return_value=True), mock.patch.object(luntu, "open_store", side_effect=lambda *_: self.helper()), \
                mock.patch.object(luntu, "file_store", side_effect=AssertionError("a restore from Luntu reached the folders")):
            for entries, said in (([bob], True), ([bob, {"id": "admin", "name": "admin", "permissions": []}], True),
                                  ([bob, {"id": "admin", "name": "admin", "permissions": sorted(accounts.ALL)}], False)):
                prepared.write_text(json.dumps(entries))
                with self.subTest(entries), redirect_stdout(io.StringIO()) as output:
                    luntu.restore_accounts(Path("/"), "loaf")
                self.assertEqual("Kept the account admin" in output.getvalue(), said)
                self.assertEqual((self.store.sign_in("admin"), self.store.account("admin")["permissions"]), before)
                self.assertEqual((self.store.vault(), self.store.secrets()), (vault, {}))
            prepared.write_text(json.dumps([{**bob, "name": "admin"}]))
            with self.assertRaisesRegex(luntu.LuntuError, "loaf import"):
                luntu.restore_accounts(Path("/"), "loaf")
        self.assertEqual([entry["name"] for entry in self.store.accounts()], ["admin", "bob"])

    async def test_an_older_hash_is_replaced_at_the_sign_in_without_ending_sessions(self):
        self.store.change_account("admin", {"hash": accounts.hash_password(self.password, n=2)})
        revision = self.store.account("admin")["revision"]
        await self.sign_in("admin", "wrong-password-123", expect=401)
        self.assertTrue(accounts.weak(self.store.sign_in("admin")[1]))
        self.assertEqual((await self.sign_in("admin", self.password))["revision"], revision)
        self.assertFalse(accounts.weak(self.store.sign_in("admin")[1]))
        await self.sign_in("admin", self.password)


@unittest.skipUnless(HAS_NACL, "Install PyNaCl (the loaf/luntu image has it) to run the encryption tests.")
class CommandTests(StockDefaultsTestCase):
    def setUp(self):
        super().setUp()
        cheap(self)
        self.root, self.store = volume(self)
        self.addCleanup(luntu.clear_settings_cache)
        self.project = self.root / "project"
        (self.project / "config").mkdir(parents=True)
        (self.project / "config/luntu.ini").write_text("[openlit]\nenabled = true\n[open_terminal]\nenabled = true\n")
        self.running = {"luntu", "webui"}

    def run_loaf(self, *arguments: str, stdin: str = "", terminal: bool = False, answer: str = "") -> tuple[int, str, str]:
        output, error, source = io.StringIO(), io.StringIO(), io.StringIO(stdin)
        source.isatty = lambda: terminal
        with mock.patch.object(luntu, "has_store", return_value=True), mock.patch.object(luntu, "open_store", return_value=self.store), \
                mock.patch.object(luntu, "file_store", return_value=self.store), \
                mock.patch.object(luntu, "require_current_guard"), \
                mock.patch.object(luntu, "stored_settings", side_effect=lambda *_: self.store.settings()), \
                mock.patch.object(cli, "getpass", return_value=answer) as asked, mock.patch("builtins.input", return_value=answer), \
                mock.patch.object(cli, "running_services", side_effect=lambda _: set(self.running)), \
                mock.patch.object(cli.Compose, "execute") as self.executed, \
                mock.patch.object(cli, "start_luntu") as self.started, \
                mock.patch.object(cli, "show_generated_password", side_effect=lambda *lines: output.write("\n".join(lines))), \
                mock.patch("sys.stdin", source), redirect_stdout(output), redirect_stderr(error):
            status = cli.main(["--project-dir", str(self.project), *arguments])
        self.asked = asked.call_count
        return status, output.getvalue(), error.getvalue()

    # F1: plain secret files of an earlier release are named once, and never read or deleted.
    def test_plain_secret_files_of_an_earlier_release_are_named(self):
        system = self.root / "system"
        with mock.patch.object(cli.assets, "system_directories", return_value=(system, self.root / "var")):
            self.assertNotIn("plain secrets", self.run_loaf("secrets")[2])
            old = self.project / "config/secrets"
            old.mkdir()
            (old / "luntu-gate-key.secret").write_text("plain")
            (old / "luntu-gate-key.secret").chmod(0)
            status, _, error = self.run_loaf("secrets")
            self.assertEqual(status, 0)
            self.assertEqual(error.count("plain secrets from an earlier release"), 1)
            self.assertIn(str(old), error)
            (system / "secrets").mkdir(parents=True)
            error = self.run_loaf("secrets")[2]
            self.assertEqual(error.count("Warning:"), 1)
            self.assertIn(str(system / "secrets"), error)
            (old / "luntu-gate-key.secret").chmod(0o600)
            self.assertEqual((old / "luntu-gate-key.secret").read_text(), "plain")

    def test_encrypt_and_show(self):
        self.assertIn("Not encrypted", self.run_loaf("secrets")[1])
        self.assertEqual(self.run_loaf("secrets", "encrypt")[0], 1)
        status, _, error = self.run_loaf("secrets", "encrypt", "--password-stdin", stdin="wrong\n")
        self.assertEqual((status, self.store.vault()), (1, None))
        self.assertIn("not the password of the Luntu account admin", error)
        status, output, _ = self.run_loaf("secrets", "encrypt", terminal=True, answer=PASSWORD)
        self.assertEqual((status, self.asked), (0, 1))
        self.assertNotIn(PASSWORD, output)
        self.assertIn("already", self.run_loaf("secrets", "encrypt")[1])

        status, output, _ = self.run_loaf("secrets")
        self.assertIn("Encrypted with the password of the Luntu account admin.", output)
        self.assertNotIn(VALUES["luntu-gate-key"], output)
        self.assertIn(VALUES["luntu-gate-key"], self.run_loaf("secrets", "-v", terminal=True, answer=PASSWORD)[1])
        scripted = ("secrets", "-v", "--allow-secrets-printing", "--password-stdin")
        self.assertIn(VALUES["luntu-gate-key"], self.run_loaf(*scripted, stdin=PASSWORD + "\n")[1])
        for arguments, stdin in ((scripted, "wrong\n"), (scripted, ""), (scripted[:3], ""), (("secrets", "-v"), ""),
                                 (("secrets", "-v", "--password-stdin"), PASSWORD + "\n"), (("secrets", "--password-stdin"), "")):
            status, output, _ = self.run_loaf(*arguments, stdin=stdin)
            self.assertEqual(status, 1, arguments)
            self.assertNotIn(VALUES["luntu-gate-key"], output)

    # F9: 'loaf secrets encrypt' writes a lost copy back from the vault with the password; a wrong one changes nothing.
    def test_encrypt_writes_a_lost_copy_back(self):
        self.store.seal("admin", PASSWORD)
        lost = self.root / "secrets/terminal/terminal-server-key"
        lost.unlink()
        status, _, error = self.run_loaf("secrets", "encrypt", "--password-stdin", stdin="wrong\n")
        self.assertEqual((status, lost.exists()), (1, False))
        self.assertIn("not the password", error)
        status, output, _ = self.run_loaf("secrets", "encrypt", terminal=True, answer=PASSWORD)
        self.assertEqual(status, 0)
        self.assertIn("Wrote the copies of terminal-key back", output)
        self.assertEqual(lost.read_text(), VALUES["terminal-key"])
        self.assertNotIn(VALUES["terminal-key"], output)

    def test_renew_asks_first_and_previews(self):
        before = self.store.secrets()
        for arguments, options in ((("--dry-run",), {}), ((), {}), ((), {"terminal": True, "answer": "n"})):
            status, output, _ = self.run_loaf("secrets", "renew", "terminal-key", *arguments, **options)
            self.assertEqual(status, 0 if arguments else 1)
            self.assertIn("These services start again: Open WebUI.", output)
            self.assertEqual(self.store.secrets(), before)
            self.executed.assert_not_called()
        self.assertEqual(self.run_loaf("secrets", "renew", "terminal-key", "--yes")[0], 0)
        self.executed.assert_called()
        value = self.store.secrets()["terminal-key"]
        self.assertNotEqual(value, before["terminal-key"])
        self.assertEqual((self.root / "secrets/terminal/terminal-server-key").read_text(), value)
        self.assertEqual(self.run_loaf("secrets", "renew", "luntu-gate-key", terminal=True, answer="y")[0], 0)
        self.started.assert_called_once()
        # From Luntu's page the guard runs the renewal: it must not recreate itself in the middle.
        with mock.patch.object(luntu, "in_guard", return_value=True):
            self.assertEqual(self.run_loaf("secrets", "renew", "luntu-gate-key", "--yes")[0], 0)
        self.started.assert_not_called()
        step = self.executed.call_args.args[0].arguments
        self.assertTrue({"research-ui", "research-ui-gate", "luntu-runner", "--force-recreate"} <= set(step))
        self.assertNotIn("luntu-guard", step)

    def test_renew_refuses_an_older_insight_image_before_it_changes_the_secret(self):
        self.running = {"openlit", "clickhouse"}
        before = self.store.secrets()
        with mock.patch.object(luntu, "require_openlit_image", side_effect=luntu.LuntuError("older")):
            self.assertEqual(self.run_loaf("secrets", "renew", "openlit-clickhouse", "--yes")[0], 1)
        self.assertEqual(self.store.secrets(), before)

    def test_options_belong_to_their_command(self):
        for arguments in (("--dry-run",), ("--yes",), ("encrypt", "--yes"), ("renew", "terminal-key", "--password-stdin"),
                          ("encrypt", "extra"), ("renew",)):
            with self.subTest(arguments), self.assertRaises(SystemExit):
                self.run_loaf("secrets", *arguments)

    # CTL-12: the activity list names the command and its result, never a password or value.
    def test_encrypt_and_renew_are_recorded_without_values(self):
        self.store.fill({"luntu.enabled": "true"}, {})
        with mock.patch.object(luntu, "volume_exists", return_value=True), mock.patch.object(luntu, "image_exists", return_value=True), \
                mock.patch.object(luntu, "remote", return_value=self.store):
            self.run_loaf("secrets", "encrypt", "--password-stdin", stdin="wrong-password\n")
            self.run_loaf("secrets", "encrypt", "--password-stdin", stdin=PASSWORD + "\n")
            old = self.store.show_secrets(PASSWORD)["terminal-key"]
            self.run_loaf("secrets", "renew", "terminal-key", "--yes")
            self.run_loaf("secrets", "renew", "terminal-key", "--dry-run")
            self.run_loaf("secrets", "-v", "--allow-secrets-printing", "--password-stdin", stdin=PASSWORD + "\n")
        entries = self.store.commands(10)
        self.assertEqual([(entry["title"], entry["status"]) for entry in reversed(entries)],
                         [("loaf secrets encrypt --password-stdin", "failed"), ("loaf secrets encrypt --password-stdin", "done"),
                          ("loaf secrets renew terminal-key --yes", "done"), ("loaf secrets -v", "done")])
        self.assertTrue(all(entry["account"].endswith("(host)") for entry in entries))
        text = "\n".join(str(tuple(row)) for row in self.store.db.execute("SELECT * FROM commands"))
        for value in (PASSWORD, "wrong-password", old, *self.store.show_secrets(PASSWORD).values()):
            self.assertNotIn(value, text)

    def test_the_account_that_encrypted_can_be_blocked_demoted_renamed_and_removed_from_the_host(self):
        self.store.seal("admin", PASSWORD)
        values = self.store.show_secrets(PASSWORD)
        # The last administrator stays, and so does the encryption.
        for change in (("--block",), ("--remove", "--yes"), ("--role", "Researcher")):
            with self.subTest(change):
                self.assertEqual(self.run_loaf("research", "ui-account", "admin", *change)[0], 1)
                self.assertEqual(self.store.vault()["account"], "admin")
        self.store.add_account("eva", accounts.hash_password("another password"), list(accounts.ALL))
        # Its password is unchanged, so it still opens the secrets.
        for change in (("--block",), ("--role", "Researcher"), ("--rename", "chief")):
            with self.subTest(change):
                self.assertEqual(self.run_loaf("research", "ui-account", "admin", *change)[0], 0)
                self.assertEqual(self.store.show_secrets(PASSWORD), values)
        self.assertIn("Luntu account chief", self.run_loaf("secrets")[1])
        status, output, _ = self.run_loaf("research", "ui-account", "chief", "--remove", "--yes")
        self.assertEqual((status, self.store.vault()), (0, None))
        self.assertIn("not encrypted any more", output)
        self.assertEqual(self.store.secrets(), values)

    def test_a_reset_from_the_host_reopens_the_secrets(self):
        self.store.seal("admin", PASSWORD)
        status, output, _ = self.run_loaf("research", "ui-account", "admin")
        self.assertEqual(status, 0)
        self.assertIn("not encrypted any more", output)
        self.assertIsNone(self.store.vault())
        password = self.store.secrets()[accounts.FIRST_PASSWORD]
        self.assertIn(password, output)
        self.assertTrue(accounts.verify_password(password, self.store.sign_in("admin")[1]))
        event, = [e for e in self.store.audit_events() if e["kind"] == "secrets.open"]
        self.assertEqual((event["account"], event["target_name"]), (activity.host_account(), "admin"))
        self.assertNotIn(password, json.dumps(event))


if __name__ == "__main__":
    unittest.main()
