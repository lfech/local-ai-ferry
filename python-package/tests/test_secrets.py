import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import tempfile
from unittest import mock

from loaf import cli, config, setup
from tests import StockDefaultsTestCase


class SecretsCommandTests(StockDefaultsTestCase):
    # Prepare a project config plus the secret file paths it references.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf secrets ")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        self.config = self.project / "config"
        self.config.mkdir()
        self.path = self.config / "config.ini"
        self.openlit = self.config / "insight-openlit.env"
        self.terminal = self.config / "terminal-server.key"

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
        self.assertIn(f"{self.openlit} (LOAF_OPENLIT_ADMIN_PASSWORD)", output)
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
        self.write("[research]\nenabled = true\n"
                   "[insight.openlit]\nenabled = true\n")
        status, output, _ = self.run_secrets()
        self.assertEqual(status, 0)
        self.assertIn("Open WebUI at the first sign-up", output)
        self.assertNotIn("Langfuse", output)
        self.assertIn(f"{self.config / 'insight-openlit.env'} (LOAF_OPENLIT_ADMIN_PASSWORD)", output)
        self.assertIn("missing; run loaf setup insight-key", output)
        self.assertNotIn("openlituser", output)
