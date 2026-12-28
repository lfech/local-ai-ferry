"""BAK-1: the encryption of exports. A changed, shortened or rearranged file and a wrong password never give data."""

import io
import os
import signal
import subprocess
import sys
import unittest
from unittest import mock

from loaf import accounts, exportcrypt, luntu, store

MANIFEST = b'{"format": "loaf-archive"}\n'


def cheap(case: unittest.TestCase) -> None:
    """The slow derivation with the least cost."""
    patcher = mock.patch.object(exportcrypt, "COST", {"n": 2, "r": 8, "p": 1})
    patcher.start()
    case.addCleanup(patcher.stop)


class ExportCryptTests(unittest.TestCase):
    def setUp(self):
        cheap(self)
        patcher = mock.patch.multiple(exportcrypt, BLOCK=4096, FRAME=4 + 4096 + exportcrypt.TAG)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.keys = exportcrypt.derive("password", MANIFEST)

    def encrypt(self, data: bytes) -> bytes:
        output = io.BytesIO()
        writer = exportcrypt.Writer(output, self.keys)
        try:
            for start in range(0, len(data), 1000):
                writer.write(data[start:start + 1000])
            writer.finish()
        finally:
            writer.discard()
        return output.getvalue()

    def decrypt(self, data: bytes, keys=None) -> bytes:
        reader = exportcrypt.Reader(io.BytesIO(data), keys or self.keys)
        try:
            parts = []
            while part := reader.read(1500):
                parts.append(part)
            return b"".join(parts)
        finally:
            reader.discard()

    def test_every_length_comes_back(self):
        for size in (0, 1, 4095, 4096, 4097, 8192, 20000):
            with self.subTest(size=size):
                data = os.urandom(size)
                encrypted = self.encrypt(data)
                self.assertEqual(self.decrypt(encrypted), data)
                self.assertEqual(len(encrypted), size + 36 * max(1, -(-size // 4096)))

    def test_the_same_letters_open_an_export_however_a_system_writes_them(self):
        composed, decomposed = "Gr\u00fc\u00dfe-und-K\u00fcsse-1", "Gru\u0308\u00dfe-und-Ku\u0308sse-1"
        self.assertNotEqual(composed, decomposed)
        self.assertEqual(exportcrypt.derive(composed, MANIFEST), exportcrypt.derive(decomposed, MANIFEST))
        self.assertEqual(exportcrypt.from_luntu_password(composed), exportcrypt.from_luntu_password(decomposed))

    def test_every_change_is_refused(self):
        encrypted, frame = self.encrypt(os.urandom(3 * 4096 + 9)), exportcrypt.FRAME
        first, second, rest = encrypted[:frame], encrypted[frame:2 * frame], encrypted[2 * frame:]
        flipped = bytearray(encrypted)
        flipped[frame + 50] ^= 1
        for name, changed, error in (
                ("flipped bit", bytes(flipped), exportcrypt.EncryptionError), ("short", encrypted[:-1], EOFError),
                ("missing end", first + second, EOFError), ("missing block", first + rest, exportcrypt.EncryptionError),
                ("swapped blocks", second + first + rest, exportcrypt.WrongPassword),
                ("appended", encrypted + b"x", exportcrypt.EncryptionError), ("empty", b"", EOFError),
                ("huge block", b"\x7f\xff\xff\xff" + encrypted[4:], exportcrypt.EncryptionError)):
            with self.subTest(name), self.assertRaises(error):
                self.decrypt(changed)

    def test_the_password_and_the_exact_manifest_make_the_key(self):
        encrypted = self.encrypt(b"data")
        self.assertTrue(exportcrypt.opens(io.BytesIO(encrypted), self.keys))
        for password, manifest in (("Password", MANIFEST), ("password", MANIFEST + b" ")):
            keys = exportcrypt.derive(password, manifest)
            self.assertFalse(exportcrypt.opens(io.BytesIO(encrypted), keys))
            with self.assertRaises(exportcrypt.WrongPassword):
                self.decrypt(encrypted, keys)

    def test_a_full_disk_ends_the_writer_with_its_error(self):
        output = mock.Mock(write=mock.Mock(side_effect=OSError(28, "No space left on device")))
        writer = exportcrypt.Writer(output, self.keys)
        with self.assertRaisesRegex(OSError, "No space left"):
            try:
                for _ in range(200):
                    writer.write(b"x" * 4096)
                writer.finish()
            finally:
                writer.discard()

    def test_the_key_is_no_argument(self):
        with mock.patch.object(exportcrypt, "Popen", wraps=subprocess.Popen) as started:
            self.encrypt(b"data")
        self.assertNotIn(self.keys.cipher.hex(), str(started.call_args))

    def test_a_missing_openssl_is_named(self):
        with mock.patch.object(exportcrypt.shutil, "which", return_value=None), \
                self.assertRaisesRegex(exportcrypt.EncryptionError, "apt install openssl"):
            self.encrypt(b"data")

    def test_the_description_in_the_manifest(self):
        described = exportcrypt.header("password")
        self.assertTrue(exportcrypt.check_header(described))
        self.assertNotEqual(described["random"], exportcrypt.header("password")["random"])
        self.assertFalse(described["luntu"])
        self.assertTrue(exportcrypt.header(exportcrypt.from_luntu_password("same"))["luntu"])
        # Every export password that loaf makes follows the rule for an entered one.
        for made in (*(luntu.SECRET[store.EXPORT_PASSWORD].new() for _ in range(50)), exportcrypt.from_luntu_password("same")):
            self.assertEqual(accounts.check_password(made), made)
        self.assertRegex(luntu.SECRET[store.EXPORT_PASSWORD].new(), r"^Loaf(-[a-z2-9]{5}){6}$")
        self.assertEqual(exportcrypt.from_luntu_password("same"), exportcrypt.from_luntu_password("same"))
        # A file cannot make loaf derive with another cost.
        for changed in ({"n": 1 << 30}, {"cipher": "none"}, {"random": "x"}, {"luntu": 1}, {"p": True}):
            self.assertFalse(exportcrypt.check_header({**described, **changed}), changed)


class InterruptedStartTests(unittest.TestCase):
    """OUT-4: Ctrl+C outside a command, for example while loaf's modules load, gives one line and no traceback."""

    def test_an_interrupt_shows_one_line(self):
        for code in ("import loaf, os, signal; os.kill(os.getpid(), signal.SIGINT); import time; time.sleep(5)",
                     "import loaf\ntry:\n    raise KeyboardInterrupt\nexcept KeyboardInterrupt:\n    raise ValueError('lost')"):
            result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
            self.assertEqual(result.stderr.strip(), "Interrupted.")
            self.assertIn(result.returncode, (1, -signal.SIGINT, 128 + signal.SIGINT))


if __name__ == "__main__":
    unittest.main()
