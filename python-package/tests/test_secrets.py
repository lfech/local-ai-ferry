from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import tempfile
from unittest import mock

from loaf import cli, luntu, store
from tests import StockDefaultsTestCase


# CFG-5, CFG-7: `loaf secrets` lists the secrets of the settings database and prints values only on request.
class SecretsCommandTests(StockDefaultsTestCase):
    # Prepare a project config and an open settings database for the command.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf secrets ")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        self.config = self.project / "config"
        self.config.mkdir()
        self.path = self.config / "luntu.ini"
        self.addCleanup(luntu.clear_settings_cache)
        self.database = store.Store(self.project / "loaf.db")
        self.addCleanup(self.database.close)
        self.has_store = True

    # Write the project config used by the secrets command.
    def write(self, text: str) -> None:
        self.path.write_text(text, encoding="utf-8")

    # Store secret values in the settings database as a first start would.
    def set_secrets(self, values):
        self.database.set_secrets(values)

    # Run `loaf secrets` with captured streams and optional stdin.
    def run_secrets(self, *options: str, stdin=None):
        output, error = io.StringIO(), io.StringIO()
        with mock.patch.object(luntu, "has_store", return_value=self.has_store), \
                mock.patch.object(luntu, "open_store", return_value=self.database), \
                mock.patch.object(luntu, "stored_settings",
                                  side_effect=lambda project, namespace: self.database.settings() if self.has_store else None), \
                redirect_stdout(output), redirect_stderr(error), \
                mock.patch("sys.stdin", stdin if stdin is not None else io.StringIO()):
            status = cli.main(["--project-dir", str(self.project), "--config-dir", str(self.config),
                               "secrets", *options])
        return status, output.getvalue(), error.getvalue()

    def test_default_lists_native_service_credentials_without_values(self):
        self.write("[openlit]\nenabled = true\n[open_terminal]\nenabled = true\n")
        self.set_secrets({"openlit-password": "admin-password", "openlit-clickhouse": "database-secret",
                          "terminal-key": "terminal-key-value", "luntu-signing-key": "signing-secret"})
        status, output, _ = self.run_secrets()
        self.assertEqual(status, 0)
        self.assertIn("Deployment loaf in", output)
        self.assertIn("Open WebUI administrator", output)
        self.assertIn("Chosen at the first sign-up", output)
        self.assertIn("openlit-password", output)
        self.assertIn("OpenLIT password. Sign-in of user@openlit.io", output)
        self.assertIn("openlit-clickhouse", output)
        self.assertIn("terminal-key", output)
        self.assertIn("Terminal server key. Open WebUI to the terminal server", output)
        self.assertIn("luntu-signing-key", output)
        for value in ("admin-password", "database-secret", "terminal-key-value", "signing-secret"):
            self.assertNotIn(value, output)

    # Issue 35: the export passwords are a list of their own with the day of their creation, and a former one can be removed.
    def test_export_passwords_have_their_own_list(self):
        self.write("")
        self.database.set_secrets({"luntu-signing-key": "signing", "export-password": "present-value", "export-password-20261201": "old-value"},
                                  {"export-password": "2026-12-24T00:00:00Z", "export-password-20261201": "2026-12-01T00:00:00Z"})
        _, output, _ = self.run_secrets()
        first, second = output.split("Export password", 1)
        self.assertNotIn("export-password", first)
        self.assertRegex(second, r"export-password +2026-12-24 +Opens the encrypted exports[^\n]*\nexport-password-20261201 +2026-12-01 ")
        self.assertNotIn("old-value", output)
        _, output, _ = self.run_secrets("-v", "--allow-secrets-printing")
        self.assertRegex(output, r"export-password-20261201 +old-value +2026-12-01")
        with mock.patch.object(luntu, "file_store", return_value=self.database), mock.patch.object(cli, "require_luntu"):
            status, output, _ = self.run_secrets("remove", "export-password-20261201", "--dry-run")
            self.assertEqual((status, len(self.database.secret_times())), (0, 3))
            self.assertIn("2026-12-01", output)
            for name in ("export-password", "luntu-signing-key"):
                status, _, error = self.run_secrets("remove", name, "--yes")
                self.assertEqual(status, 1)
                self.assertIn("This deployment has: export-password-20261201.", error)
            self.assertEqual(self.run_secrets("remove", "export-password-20261201", "--yes")[0], 0)
        self.assertEqual(sorted(self.database.secret_times()), ["export-password", "luntu-signing-key"])

    # Verbose output on a pipe refuses to reveal values without explicit permission.
    def test_verbose_refuses_without_permission_on_a_pipe(self):
        self.write("[openlit]\nenabled = true\n")
        self.set_secrets({"openlit-password": "admin-password"})
        status, output, error = self.run_secrets("-v")
        self.assertEqual(status, 1)
        self.assertIn("Refusing to print secret values without --allow-secrets-printing.", error)
        self.assertNotIn("admin-password", output)

    def test_verbose_with_permission_prints_the_used_secrets(self):
        self.write("[openlit]\nenabled = true\n")
        self.set_secrets({"openlit-password": "admin-password", "openlit-clickhouse": "database-secret",
                          "terminal-key": "terminal-key-value"})
        status, output, _ = self.run_secrets("-v", "--allow-secrets-printing")
        self.assertEqual(status, 0)
        self.assertIn("admin-password", output)
        self.assertIn("database-secret", output)
        # The terminal server is off, so its key is neither listed nor printed.
        self.assertNotIn("terminal-key-value", output)
        self.write("")
        status, output, _ = self.run_secrets("-v", "--allow-secrets-printing")
        self.assertEqual(status, 0)
        self.assertNotIn("admin-password", output)
        self.assertNotIn("database-secret", output)

    # The printing permission is only valid together with verbose mode.
    def test_permission_without_verbose_is_refused(self):
        self.write("[openlit]\nenabled = true\n")
        self.set_secrets({"openlit-password": "admin-password"})
        output, error = io.StringIO(), io.StringIO()
        with mock.patch.object(luntu, "has_store", return_value=True), \
                mock.patch.object(luntu, "open_store", return_value=self.database), \
                mock.patch.object(luntu, "stored_settings", return_value=self.database.settings()), \
                redirect_stdout(output), redirect_stderr(error), mock.patch("sys.stdin", io.StringIO()):
            status = cli.main(["--project-dir", str(self.project), "--config-dir", str(self.config),
                               "secrets", "--allow-secrets-printing"])
        self.assertEqual(status, 1)
        self.assertIn("needs -v", error.getvalue())
        self.assertNotIn("admin-password", output.getvalue())

    # Without a database, the listing names the first start that creates every secret.
    def test_without_a_database_points_to_the_first_start(self):
        self.write("[openlit]\nenabled = true\n")
        self.has_store = False
        status, output, _ = self.run_secrets()
        self.assertEqual(status, 0)
        self.assertIn("Luntu has not started yet", output)
        self.assertIn("Its first start creates the secrets:", output)
        self.assertNotIn("run offline", output)
        self.assertNotIn("openlit-password", output)

    # Only the secrets that the enabled services use are listed.
    def test_only_used_service_credentials_are_listed(self):
        self.write("")
        self.set_secrets({"openlit-password": "admin-password", "terminal-key": "terminal-key-value",
                          "luntu-signing-key": "signing-secret"})
        status, output, _ = self.run_secrets()
        self.assertEqual(status, 0)
        self.assertNotIn("openlit-password", output)
        self.assertNotIn("terminal-key", output)
        self.assertIn("luntu-signing-key", output)
        status, output, _ = self.run_secrets("-v", "--allow-secrets-printing")
        self.assertEqual(status, 0)
        self.assertIn("signing-secret", output)
        self.assertNotIn("admin-password", output)
        self.assertNotIn("terminal-key-value", output)

    # Luntu's keys are listed by name and printed only with permission.
    def test_luntu_keys(self):
        self.write("")
        self.set_secrets({"luntu-signing-key": "a" * 48, "luntu-runner-key": "b" * 48,
                          "luntu-actor-key": "c" * 48})
        _, output, _ = self.run_secrets()
        self.assertIn("luntu-signing-key", output)
        self.assertIn("Luntu signing key. Sign-in gate to Luntu", output)
        self.assertIn("luntu-runner-key", output)
        self.assertIn("luntu-actor-key", output)
        self.assertIn("Luntu actor key. Sign-in gate to the command guard and runner", output)
        for value in ("a" * 48, "b" * 48, "c" * 48):
            self.assertNotIn(value, output)
        _, output, _ = self.run_secrets("-v", "--allow-secrets-printing")
        self.assertIn("a" * 48, output)
        self.assertIn("b" * 48, output)
        self.assertIn("c" * 48, output)
        self.assertNotIn("scrypt", output)
