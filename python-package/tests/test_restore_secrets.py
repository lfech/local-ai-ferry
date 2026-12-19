"""Offline checks that secrets stay in the settings database and out of restored archives."""

from pathlib import Path
import tempfile
import unittest

from loaf import luntu, transfer


# CFG-5: archives carry no secrets, and the first start imports legacy secret files once into the database.
class RestoreSecretTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-secrets-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_luntu_archives_take_the_ledger_and_passwordless_accounts_only(self):
        for name in ("data/ledger", "data/ledger/projects/demo.json",
                     "data/settings/accounts.json", "data/settings"):
            with self.subTest(name=name):
                self.assertTrue(transfer.luntu_path(Path(name)), name)
        for name in ("data/settings/loaf.db", "data/settings/loaf.db-wal", "data/settings/loaf.db-shm",
                     "data/secrets/terminal/terminal-server-key", "data/settings/accounts.model",
                     "data/settings/accounts.model.passwords"):
            with self.subTest(name=name):
                self.assertFalse(transfer.luntu_path(Path(name)), name)

    def test_imported_secret_files_must_hold_usable_values(self):
        key = b"a" * 64
        folder = self.root / "secrets"
        folder.mkdir()
        (folder / "terminal-server.secret").write_bytes(key)
        (folder / "insight-openlit.secret").write_text(
            "CLICKHOUSE_PASSWORD=clickhouse-secret-0123456789abcdef\n"
            "NEXTAUTH_SECRET=session-secret-0123456789abcdef\n"
            "LOAF_OPENLIT_ADMIN_PASSWORD=admin-secret-0123456789abcdef\n", encoding="ascii")
        self.assertEqual(luntu.imported_secrets(folder), {
            "terminal-key": key.decode(),
            "openlit-clickhouse": "clickhouse-secret-0123456789abcdef",
            "openlit-session": "session-secret-0123456789abcdef",
            "openlit-password": "admin-secret-0123456789abcdef",
        })

        (folder / "terminal-server.secret").write_text("short\n", encoding="ascii")
        with self.assertRaisesRegex(luntu.LuntuError, "Terminal server key"):
            luntu.imported_secrets(folder)
