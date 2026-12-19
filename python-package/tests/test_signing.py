"""Check the integrity and authentication modes of the installation signature with OpenSSL."""

from contextlib import ExitStack, redirect_stderr, redirect_stdout
from hashlib import sha256
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from loaf import setup, signing


# PKG-2, PKG-3
@unittest.skipUnless(shutil.which("openssl", path=os.defpath), "OpenSSL is required for signature tests.")
class SigningTests(unittest.TestCase):
    # Create a signed installation and an isolated config directory per test.
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory(prefix="loaf-signing-")))
        self.installation = self.root / "installation"
        (self.installation / "lib").mkdir(parents=True)
        (self.installation / "lib/program.py").write_text("print('loaf')\n", encoding="utf-8")
        self.metadata = self.installation / signing.SIGNATURE_DIR
        signing.sign_installation(self.installation, self.metadata, [Path("lib")], self.private_key("release"))
        self.public_key = self.metadata / signing.PUBLIC_KEY
        self.fingerprint = sha256(self.public_key.read_bytes()).hexdigest()
        self.config_dir = self.root / "project/config"
        self.config_dir.mkdir(parents=True)
        system = self.root / "system"
        system.mkdir()
        self.stack.enter_context(patch.dict(os.environ, {"LOAF_SYSTEM_CONFIG_DIR": str(system)}))
        self.stack.enter_context(patch.object(signing, "installation", return_value=(self.installation, self.metadata)))

    # Generate a throwaway Ed25519 key for signing or pinning tests.
    def private_key(self, name: str) -> Path:
        path = self.root / f"{name}.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(path)], check=True,
                       capture_output=True)
        return path

    # Run the signature check against the given INI text.
    def check(self, settings: str) -> tuple[bool, str]:
        (self.config_dir / "config.ini").write_text(settings, encoding="utf-8")
        with redirect_stderr(io.StringIO()) as errors:
            result = signing.check("debian", project=self.config_dir.parent, config_dir=None, system=False)
        return result, errors.getvalue()

    # PKG-3: integrity accepts any valid signature; authentication also requires the pinned key.
    def test_authentication_requires_the_pinned_key_and_integrity_any_valid_key(self):
        signing.verify_installation(self.installation, self.metadata)
        signing.verify_installation(self.installation, self.metadata, self.fingerprint)
        for pinned, message in (("0" * 64, "not with the pinned key 0000"), ("", "run loaf setup signature-key")):
            with self.subTest(pinned=pinned), self.assertRaisesRegex(signing.SignatureError, message):
                signing.verify_installation(self.installation, self.metadata, pinned)

        self.assertEqual(self.check("[package]\ncode_signature = integrity\n"), (True, ""))
        pinned = f"[package]\ncode_signature = authentication\ncode_signature_key_sha256 = {self.fingerprint}\n"
        self.assertEqual(self.check(pinned), (True, ""))
        # Another key that signs a changed installation passes the integrity check but not the authentication.
        signing.sign_installation(self.installation, self.root / "resigned", [Path("lib")], self.private_key("other"))
        shutil.rmtree(self.metadata)
        (self.root / "resigned").rename(self.metadata)
        self.assertEqual(self.check("[package]\ncode_signature = integrity\n"), (True, ""))
        result, errors = self.check(pinned)
        self.assertFalse(result)
        self.assertIn("Loaf code authentication check failed", errors)
        result, errors = self.check(pinned + "code_signature_fail_allow = true\n")
        self.assertTrue(result)
        self.assertIn("authentication check failed", errors)

    # PKG-3: a changed, removed or re-listed installed file fails the check on every run, offline.
    def test_a_tampered_installation_fails_the_check(self):
        program = self.installation / "lib/program.py"
        self.assertEqual(self.check("[package]\ncode_signature = integrity\n"), (True, ""))
        program.write_text("print('tampered')\n", encoding="utf-8")
        result, errors = self.check("[package]\ncode_signature = integrity\n")
        self.assertFalse(result)
        self.assertIn("differs from its signed copy: lib/program.py", errors)
        program.unlink()
        self.assertFalse(self.check("[package]\ncode_signature = integrity\n")[0])
        program.write_text("print('loaf')\n", encoding="utf-8")
        (self.metadata / signing.MANIFEST).write_text("{}", encoding="utf-8")
        result, errors = self.check("[package]\ncode_signature = integrity\n")
        self.assertFalse(result)
        self.assertIn("signature is invalid", errors)

    # Setup pins only the key that signed the installed tree and keeps comments.
    def test_setup_pins_only_the_key_that_signs_the_installation(self):
        config_file = self.config_dir / "config.ini"
        config_file.write_text("# Keep this comment.\n[package]\n# code_signature = integrity\n", encoding="utf-8")
        with patch.object(signing, "channel", return_value=None), \
                self.assertRaisesRegex(setup.PartUnavailable, "carries no code signature"):
            setup.pin_signature_key(config_file, self.public_key.as_uri(), "")
        self.stack.enter_context(patch.object(signing, "channel", return_value="debian"))
        with redirect_stdout(io.StringIO()) as output:
            setup.pin_signature_key(config_file, self.public_key.as_uri(), "")
        self.assertIn(f"Note: {self.fingerprint}", output.getvalue())
        self.assertEqual(config_file.read_text(encoding="utf-8"),
                         "# Keep this comment.\n[package]\ncode_signature_key_sha256 = "
                         f"{self.fingerprint}\ncode_signature = authentication\n")

        other = self.root / "other-public.pem"
        subprocess.run(["openssl", "pkey", "-in", str(self.private_key("other")), "-pubout", "-out", str(other)],
                       check=True)
        with self.assertRaisesRegex(setup.SetupError, "signed with the key"):
            setup.pin_signature_key(config_file, other.as_uri(), self.fingerprint)
        with self.assertRaisesRegex(setup.SetupError, "Add --force"):
            setup.pin_signature_key(config_file, self.public_key.as_uri(), "1" * 64)
        not_a_key = self.root / "page.html"
        not_a_key.write_text("<html></html>", encoding="utf-8")
        with self.assertRaisesRegex(setup.SetupError, "no public key in PEM format"):
            setup.pin_signature_key(config_file, not_a_key.as_uri(), "")


# Standalone discovery entry point for the signature tests.
if __name__ == "__main__":
    unittest.main()
