"""Offline checks of how a restore publishes the terminal server key and managed credentials."""

from contextlib import redirect_stderr
import io
from pathlib import Path
import tempfile
import unittest

from loaf import config, transfer

KEY = b"a" * 64
OTHER = b"b" * 64
SECRETS = b"CLICKHOUSE_PASSWORD=one\nINIT_DB_PASSWORD=two\nNEXTAUTH_SECRET=three\n"


# RST-3, CFG-5
class RestoreTerminalKeyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-key-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "config/terminal.key"

    def leftovers(self):
        return [path for path in self.root.rglob("*") if path.name.startswith(transfer.TERMINAL_KEY_STAGING)]

    def test_new_key_appears_only_after_the_restore_body(self):
        with transfer.restore_terminal_key(self.path, KEY):
            self.assertFalse(self.path.exists())
        self.assertEqual(self.path.read_bytes(), KEY)
        self.assertEqual(self.leftovers(), [])

    def test_failed_restore_leaves_no_key(self):
        with self.assertRaises(RuntimeError), transfer.restore_terminal_key(self.path, KEY):
            raise RuntimeError("restore failed")
        self.assertFalse(self.path.exists())
        self.assertEqual(self.leftovers(), [])

    def test_matching_key_is_kept_and_a_different_one_refused(self):
        self.path.parent.mkdir()
        self.path.write_bytes(KEY + b"\n")
        with transfer.restore_terminal_key(self.path, KEY):
            pass
        self.assertEqual(self.path.read_bytes(), KEY + b"\n")
        with self.assertRaises(transfer.TransferError) as caught, transfer.restore_terminal_key(self.path, OTHER):
            self.fail("a different key must be refused before the body runs")
        self.assertIn("differs from the export's key", str(caught.exception))
        self.assertEqual(self.path.read_bytes(), KEY + b"\n")

    def test_key_created_during_the_restore_must_match(self):
        with transfer.restore_terminal_key(self.path, KEY):
            self.path.parent.mkdir(exist_ok=True)
            self.path.write_bytes(KEY)
        self.assertEqual(self.path.read_bytes(), KEY)
        other = self.root / "config/second.key"
        with self.assertRaises(transfer.TransferError), transfer.restore_terminal_key(other, KEY):
            other.write_bytes(OTHER)
        self.assertEqual(other.read_bytes(), OTHER)

    def test_invalid_existing_key_is_refused(self):
        self.path.parent.mkdir()
        self.path.write_bytes(b"short")
        with self.assertRaises(config.ConfigError), transfer.restore_terminal_key(self.path, KEY):
            self.fail("an invalid key must be refused")

    def test_rotation_keeps_the_old_key_until_the_restore_commits(self):
        self.path.parent.mkdir()
        self.path.write_bytes(OTHER)
        previous = self.root / "config/previous.key"
        with self.assertRaises(RuntimeError), \
                transfer.restore_terminal_key(self.path, KEY, previous_path=previous):
            self.assertEqual(self.path.read_bytes(), OTHER)
            raise RuntimeError("restore failed")
        self.assertEqual(self.path.read_bytes(), OTHER)
        self.assertFalse(previous.exists())
        self.assertEqual(self.leftovers(), [])

        with redirect_stderr(io.StringIO()) as notice, \
                transfer.restore_terminal_key(self.path, KEY, previous_path=previous):
            self.assertEqual(self.path.read_bytes(), OTHER)
        self.assertIn("Previous terminal server key saved", notice.getvalue())
        self.assertEqual((self.path.read_bytes(), previous.read_bytes()), (KEY, OTHER))
        self.assertEqual(self.leftovers(), [])

    def test_rotation_to_the_same_key_changes_nothing(self):
        self.path.parent.mkdir()
        self.path.write_bytes(KEY)
        previous = self.root / "config/previous.key"
        with transfer.restore_terminal_key(self.path, KEY, previous_path=previous):
            pass
        self.assertFalse(previous.exists())


class RestoreManagedSecretTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-secret-")
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "config/openlit.env"

    def test_new_credentials_are_published_after_the_body(self):
        with transfer.restore_managed_secret(self.path, SECRETS, "openlit"):
            self.assertFalse(self.path.exists())
        self.assertEqual(self.path.read_bytes(), SECRETS)
        self.assertEqual([path.name for path in self.path.parent.iterdir()], [self.path.name])

    def test_failed_restore_publishes_nothing(self):
        with self.assertRaises(RuntimeError), transfer.restore_managed_secret(self.path, SECRETS, "openlit"):
            raise RuntimeError("restore failed")
        self.assertFalse(self.path.exists())

    def test_matching_credentials_are_kept_and_different_ones_refused(self):
        self.path.parent.mkdir()
        reordered = b"NEXTAUTH_SECRET=three\r\nCLICKHOUSE_PASSWORD=one\r\nINIT_DB_PASSWORD=two\r\n"
        self.path.write_bytes(reordered)
        with transfer.restore_managed_secret(self.path, SECRETS, "openlit"):
            pass
        self.assertEqual(self.path.read_bytes(), reordered)
        different = SECRETS.replace(b"two", b"2")
        with self.assertRaises(transfer.TransferError), transfer.restore_managed_secret(self.path, different, "openlit"):
            self.fail("different credentials must be refused before the body runs")
        self.assertEqual(self.path.read_bytes(), reordered)

    def test_symlinked_credentials_are_refused(self):
        self.path.parent.mkdir()
        target = self.path.parent / "target"
        target.write_bytes(SECRETS)
        self.path.symlink_to(target)
        with self.assertRaises(transfer.TransferError), transfer.restore_managed_secret(self.path, SECRETS, "openlit"):
            self.fail("a symbolic link must be refused")


if __name__ == "__main__":
    unittest.main()
