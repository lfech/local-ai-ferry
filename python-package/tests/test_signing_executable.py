"""Offline checks of the standalone executable's payload verification (no OpenSSL needed)."""

from contextlib import redirect_stderr
from hashlib import sha256
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from loaf import signing

PAYLOAD = b"payload bytes\n" * 100
MARKER = b"__LOAF_PAYLOAD__\n"


# PKG-3
class VerifyExecutableTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-executable-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.payload_hash = sha256(PAYLOAD).hexdigest()
        self.template = b"#!/bin/sh\nBUNDLE=@BUNDLE_ID@\n" + MARKER
        self.executable = self.root / "loaf"
        self.write(self.template.replace(b"@BUNDLE_ID@", self.payload_hash.encode()), PAYLOAD)
        (self.root / ".loaf-launcher.sha256").write_text(sha256(self.template).hexdigest() + "\n", encoding="ascii")
        environment = patch.dict(os.environ, {"LOAF_RELEASE_PAYLOAD_SHA256": self.payload_hash})
        environment.start()
        self.addCleanup(environment.stop)

    def write(self, header, payload):
        self.executable.write_bytes(header + payload)

    def verify(self):
        signing.verify_executable(self.executable, self.root)

    def refuse(self, text):
        with self.assertRaisesRegex(signing.SignatureError, text):
            self.verify()

    def test_unchanged_executable_is_accepted(self):
        self.verify()

    def test_missing_payload_hash_is_refused(self):
        for value in ("", "abc"):
            with patch.dict(os.environ, {"LOAF_RELEASE_PAYLOAD_SHA256": value}):
                self.refuse("missing its payload hash")

    def test_changed_launcher_header_is_refused(self):
        self.write(b"#!/bin/sh\necho changed\nBUNDLE=" + self.payload_hash.encode() + b"\n" + MARKER, PAYLOAD)
        self.refuse("differs from its signed copy")

    def test_changed_payload_is_refused(self):
        self.write(self.template.replace(b"@BUNDLE_ID@", self.payload_hash.encode()), PAYLOAD + b"tampered")
        self.refuse("payload hash is invalid")

    def test_missing_marker_or_oversized_header_is_refused(self):
        self.executable.write_bytes(b"#!/bin/sh\nno marker here\n")
        self.refuse("payload marker is missing")
        self.executable.write_bytes(b"x" * 70000 + b"\n" + MARKER + PAYLOAD)
        self.refuse("payload marker is missing")

    def test_missing_signed_header_record_is_an_error(self):
        (self.root / ".loaf-launcher.sha256").unlink()
        with self.assertRaises(OSError):
            self.verify()


# PKG-3
class StandaloneCheckTests(unittest.TestCase):
    # The standalone check must name the executable and fail closed unless the settings allow otherwise.
    def check(self, settings="", **environment):
        with tempfile.TemporaryDirectory(prefix="loaf-standalone-") as folder:
            project = Path(folder)
            (project / "config").mkdir()
            (project / "config/config.ini").write_text(settings, encoding="utf-8")
            with patch.dict(os.environ), patch.object(signing, "installation", return_value=(project, project)), \
                    patch.object(signing, "verify_installation"), redirect_stderr(io.StringIO()) as errors:
                os.environ.pop("LOAF_RELEASE_EXECUTABLE", None)
                os.environ.update(environment)
                result = signing.check("standalone", project=project, config_dir=None, system=False)
        return result, errors.getvalue()

    def test_unlocatable_executable_fails_the_check(self):
        result, errors = self.check()
        self.assertFalse(result)
        self.assertIn("Cannot locate the standalone executable", errors)
        self.assertIn("code_signature_fail_allow", errors)

    def test_failing_check_can_be_allowed_by_the_deployment(self):
        result, errors = self.check("[package]\ncode_signature_fail_allow = true\n")
        self.assertTrue(result)
        self.assertIn("Cannot locate", errors)

    def test_executable_is_verified_after_the_installation(self):
        with patch.object(signing, "verify_executable") as verify:
            result, errors = self.check(LOAF_RELEASE_EXECUTABLE="/opt/loaf/loaf")
        self.assertEqual((result, errors), (True, ""))
        verify.assert_called_once()
        self.assertEqual(verify.call_args.args[0], Path("/opt/loaf/loaf"))


if __name__ == "__main__":
    unittest.main()
