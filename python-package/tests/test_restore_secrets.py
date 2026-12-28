"""Offline checks that secrets stay in the settings database and out of restored archives."""

from pathlib import Path
import unittest

from loaf import transfer


# CFG-5: archives carry no secrets.
class RestoreSecretTests(unittest.TestCase):
    def test_luntu_archives_take_the_ledger_and_passwordless_accounts_only(self):
        def allowed(name):
            return any(transfer.path_filter(kind)(Path(name)) for kind in ("accounts", "projects"))

        for name in ("data/ledger", "data/ledger/projects/demo.json",
                     "data/settings/accounts.json", "data/settings"):
            with self.subTest(name=name):
                self.assertTrue(allowed(name), name)
        for name in ("data/settings/loaf.db", "data/settings/loaf.db-wal", "data/settings/loaf.db-shm",
                     "data/secrets/terminal/terminal-server-key", "data/settings/accounts.model",
                     "data/settings/accounts.model.passwords"):
            with self.subTest(name=name):
                self.assertFalse(allowed(name), name)
