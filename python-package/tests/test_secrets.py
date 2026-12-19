import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import tempfile
from unittest import mock

from loaf import cli, config, setup, training
from tests import StockDefaultsTestCase


# CFG-7
class SecretsCommandTests(StockDefaultsTestCase):
    # Prepare a project config plus the secret file paths it references.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf secrets ")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        self.config = self.project / "config"
        self.config.mkdir()
        self.path = self.config / "config.ini"
        self.secrets = self.config / "secrets"
        self.secrets.mkdir()
        self.openlit = self.secrets / "insight-openlit.secret"
        self.terminal = self.secrets / "terminal-server.secret"

    # Write the project config used by the secrets command.
    def write(self, text: str) -> None:
        self.path.write_text(text, encoding="utf-8")

    # Run `loaf secrets` with captured streams and optional stdin.
    def run_secrets(self, *options: str, stdin=None):
        output, error = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(error), \
                mock.patch("sys.stdin", stdin if stdin is not None else io.StringIO()):
            status = cli.main(["--project-dir", str(self.project), "--config-dir", str(self.config),
                               "secrets", *options])
        return status, output.getvalue(), error.getvalue()

    def test_default_lists_native_service_credentials_without_values(self):
        self.write("[insight.openlit]\nenabled = true\n[terminal_server]\nenabled = true\n")
        self.openlit.write_text("LOAF_OPENLIT_ADMIN_PASSWORD=admin-password\n")
        self.terminal.write_text("terminal-key\n")
        status, output, _ = self.run_secrets()
        self.assertEqual(status, 0)
        self.assertIn("Open WebUI at the first sign-up", output)
        self.assertIn("\nOpenLIT user@openlit.io  config/secrets/insight-openlit.secret\n", output)
        self.assertIn("Terminal server key", output)
        for value in ("admin-password", "terminal-key"):
            self.assertNotIn(value, output)

    # Verbose output on a pipe refuses to reveal values without explicit permission.
    def test_verbose_refuses_without_permission_on_a_pipe(self):
        self.write("[insight.openlit]\nenabled = true\n")
        self.openlit.write_text("LOAF_OPENLIT_ADMIN_PASSWORD=admin-password\n", encoding="utf-8")
        status, output, error = self.run_secrets("-v")
        self.assertEqual(status, 1)
        self.assertIn("Refusing to print secret values without --allow-secrets-printing.", error)
        self.assertNotIn("admin-password", output)

    def test_verbose_with_permission_prints_only_user_credentials(self):
        self.write("[insight.openlit]\nenabled = true\n")
        self.openlit.write_text("LOAF_OPENLIT_ADMIN_PASSWORD=admin-password\nNEXTAUTH_SECRET=internal-secret\n")
        status, output, _ = self.run_secrets("-v", "--allow-secrets-printing")
        self.assertEqual(status, 0)
        self.assertIn("admin-password", output)
        self.assertNotIn("internal-secret", output)

    # The printing permission is only valid together with verbose mode.
    def test_permission_without_verbose_is_refused(self):
        self.write("[insight.openlit]\nenabled = true\n")
        self.openlit.write_text("LOAF_OPENLIT_ADMIN_PASSWORD=admin-password\n", encoding="utf-8")
        output, error = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(error), mock.patch("sys.stdin", io.StringIO()), \
                self.assertRaises(SystemExit) as raised:
            cli.main(["--project-dir", str(self.project), "--config-dir", str(self.config),
                      "secrets", "--allow-secrets-printing"])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("needs -v", error.getvalue())
        self.assertNotIn("admin-password", output.getvalue())

    # The listing explains where to obtain missing credentials.
    def test_missing_openlit_credential(self):
        self.write("[insight.openlit]\nenabled = true\n")
        status, output, _ = self.run_secrets()
        self.assertEqual(status, 0)
        self.assertIn("Open WebUI at the first sign-up", output)
        self.assertNotIn("Langfuse", output)
        self.assertIn("missing: loaf setup insight-key", output)
        self.assertNotIn("openlituser", output)

    # -v shows a web UI password that still fits its account; the hash and a stale password never print.
    def test_research_accounts(self):
        self.write("[research.ui]\nenabled = manual\n")
        self.assertIn("missing: loaf research ui-account NAME", self.run_secrets()[1])
        path = self.secrets / "research-ui-accounts.secret"
        password, _ = training.set_account(path, "alice")
        passwords = training.passwords_file(path)
        self.assertEqual(passwords.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(password, self.run_secrets()[1])
        _, output, _ = self.run_secrets("-v", "--allow-secrets-printing")
        self.assertRegex(output, rf"\nLuntu alice +{password} +config/secrets/research-ui-passwords.secret\n")
        self.assertNotIn("scrypt", output)
        passwords.write_text("alice:stale\n")
        _, output, _ = self.run_secrets("-v", "--allow-secrets-printing")
        self.assertNotIn("stale", output)
        self.assertIn("not stored, renew: loaf research ui-account alice", output)
        training.remove_account(path, "alice")
        self.assertEqual(training.read_passwords(path), {})

    # The two keys that loaf creates for Luntu are listed, and their values print only on request.
    def test_luntu_keys(self):
        self.write("[research.ui]\nenabled = manual\n")
        _, output, _ = self.run_secrets()
        self.assertIn("Luntu signing key  created when Luntu starts", output)
        signing, runner = training.ensure_ui_keys(self.project, config.load(self.config))
        _, output, _ = self.run_secrets()
        self.assertRegex(output, r"Luntu signing key +config/secrets/research-ui-signing.secret\n")
        self.assertRegex(output, r"Luntu runner key +config/secrets/research-ui-runner.secret\n")
        self.assertNotIn(signing.read_text(), output)
        _, output, _ = self.run_secrets("-v", "--allow-secrets-printing")
        self.assertIn(signing.read_text(), output)
        self.assertIn(runner.read_text(), output)
        self.write("[research.ui]\nenabled = false\n")
        self.assertNotIn("Luntu signing key", self.run_secrets()[1])
