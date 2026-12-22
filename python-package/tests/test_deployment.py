"""Deployment files, settings layers, system mode and bundled guides."""

import argparse
from contextlib import redirect_stderr, redirect_stdout
from fnmatch import fnmatch
import grp
import io
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tempfile
import unittest
from unittest.mock import patch

from loaf import assets, cli, config, docs, locks, setup
from tests import StockDefaultsTestCase


class DeploymentFilesTests(StockDefaultsTestCase):
    """Every installation uses its own deployment files; a project holds settings and data (CFG-4, GEN-3)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-files-")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        stored = patch.object(cli.luntu, "stored_settings", return_value=None)
        stored.start()
        self.addCleanup(stored.stop)

    # Render a verbose dry-run plan for the fixture project.
    def plan(self, *arguments):
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            code = cli.main(["--project-dir", str(self.project), "-vv", *arguments, "run", "offline", "--dry-run"])
        return code, output.getvalue(), errors.getvalue()

    # A project's settings trigger its deployment; its own compose.yml is ignored.
    def test_a_project_with_settings_uses_this_loafs_files_and_ignores_its_own(self):
        (self.project / "config").mkdir()
        (self.project / "config/luntu.ini").touch()
        # A Compose file in the project does not change the deployment files.
        (self.project / "compose.yml").write_text("services: {}\n", encoding="utf-8")
        code, output, _ = self.plan()
        self.assertEqual(code, 0)
        self.assertIn(f"--file {assets.DATA_DIR / 'compose.yml'}", output)
        self.assertNotIn(f"--file {self.project / 'compose.yml'}", output)

    # Without configuration files a directory is not a project; --config-dir can supply settings.
    def test_a_directory_without_settings_is_no_project(self):
        (self.project / "compose.yml").write_text("services: {}\n", encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.plan()
        settings = self.project / "settings"
        settings.mkdir()
        (settings / "luntu.ini").touch()
        # The settings of --config-dir count as well.
        self.assertEqual(self.plan("--config-dir", str(settings))[0], 0)

    # A deployment is ready when it has any of its configuration files.
    def test_project_ready_accepts_each_configuration_file(self):
        for name in ("luntu.ini", "cli.ini", "models.ini", "mcpo.json"):
            with self.subTest(name=name):
                project = self.project / name.replace(".", "-")
                (project / "config").mkdir(parents=True)
                (project / "config" / name).touch()
                self.assertTrue(cli.project_ready(project, project / "config"))
        legacy = self.project / "legacy"
        (legacy / "config").mkdir(parents=True)
        (legacy / "config/config.ini").touch()
        self.assertFalse(cli.project_ready(legacy, legacy / "config"))


class BuildContextTests(unittest.TestCase):
    # A file that .dockerignore hides fails the build only in Docker.
    def test_every_copied_file_is_in_the_build_context(self):
        for dockerfile in sorted((assets.DATA_DIR / "docker").glob("*/Dockerfile")):
            # A context either keeps nothing but the "!" patterns after "*", or leaves out the listed patterns.
            patterns = [line for line in (dockerfile.parent / ".dockerignore").read_text(encoding="utf-8").splitlines()
                        if line and not line.startswith("#")]
            kept = [line[1:] for line in patterns if line.startswith("!")]
            hidden = [line for line in patterns if not line.startswith("!") and line != "*"]
            for line in dockerfile.read_text(encoding="utf-8").splitlines():
                words = line.split()
                if words[:1] != ["COPY"] or "--from=" in line:
                    continue
                for name in [word for word in words[1:] if not word.startswith("--")][:-1]:
                    with self.subTest(context=dockerfile.parent.name, file=name):
                        self.assertTrue((dockerfile.parent / name).exists())
                        path = name.rstrip("/")
                        if "*" in patterns:
                            self.assertTrue(any(fnmatch(path, pattern) for pattern in kept), ".dockerignore hides the file.")
                        else:
                            self.assertFalse(any(fnmatch(path, pattern) for pattern in hidden), ".dockerignore hides the file.")


# CFG-1, CFG-4
class SettingsLayerTests(StockDefaultsTestCase):
    # Isolate system and project settings layers in a temporary root.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-layers-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.system = self.root / "etc-loaf"
        self.system.mkdir()
        self.project = self.root / "project"
        (self.project / "config").mkdir(parents=True)
        (self.project / "config/luntu.ini").touch()
        environment = patch.dict(os.environ, {"LOAF_SYSTEM_CONFIG_DIR": str(self.system)})
        environment.start()
        self.addCleanup(environment.stop)
        stored = patch.object(cli.luntu, "stored_settings", return_value=None)
        stored.start()
        self.addCleanup(stored.stop)

    # Write config content into one settings layer.
    def write(self, directory, text, name="luntu.ini"):
        (directory / name).write_text(text, encoding="utf-8")

    # The first present layer wins: the project config dir stops /etc/loaf, and missing values use packaged defaults.
    def test_project_layer_stops_precedence_and_missing_values_use_defaults(self):
        self.write(self.system, "[openwebui]\nport = 3100\nauth = false\n"
                                 "[launcher]\nwait_timeout = 400\n")
        self.write(self.project / "config", "[openwebui]\nport = 3200\n")
        layers = config.layers(assets.config_dir(), self.project / "config")
        self.assertEqual(layers, (assets.config_dir(), self.project / "config"))
        settings = config.load(*layers)
        self.assertEqual((settings.port, settings.auth, settings.wait_timeout), (3200, True, 300))

    # When the project config dir is absent, /etc/loaf is detected; otherwise packaged defaults apply.
    def test_system_layer_applies_only_without_a_project_config_dir(self):
        defaults = assets.config_dir()
        self.write(self.system, "[openwebui]\nport = 3100\nauth = false\n")
        (self.project / "config" / "luntu.ini").unlink()
        (self.project / "config").rmdir()
        self.assertEqual(config.layers(defaults, self.project / "config"), (defaults, self.system))
        settings = config.load(*config.layers(defaults, self.project / "config"))
        self.assertEqual((settings.port, settings.auth), (3100, False))
        (self.system / "luntu.ini").unlink()
        self.system.rmdir()
        self.assertEqual(config.layers(defaults, self.project / "config"), (defaults,))
        settings = config.load(*config.layers(defaults, self.project / "config"))
        self.assertEqual((settings.port, settings.auth), (3000, True))

    # The highest detected layer's models.ini wins; when it has none, the packaged list applies, not /etc/loaf.
    def test_models_come_from_the_selected_layer_or_the_packaged_default(self):
        defaults = assets.config_dir()
        self.write(self.system, "", "models.ini")
        layers = config.layers(defaults, self.project / "config")
        self.assertEqual(layers, (defaults, self.project / "config"))
        self.assertEqual(cli.select_models_file(layers, None, None), defaults / "models.ini")
        self.write(self.project / "config", "", "models.ini")
        self.assertEqual(cli.select_models_file(layers, None, None), self.project / "config/models.ini")
        (self.project / "config/models.ini").unlink()
        (self.project / "config" / "luntu.ini").unlink()
        (self.project / "config").rmdir()
        layers = config.layers(defaults, self.project / "config")
        self.assertEqual(layers, (defaults, self.system))
        self.assertEqual(cli.select_models_file(layers, None, None), self.system / "models.ini")

    # The split seed and CLI files merge per selected layer, and models.local.ini appends only to its own list.
    def test_split_files_merge_in_the_selected_layer_and_models_local_appends(self):
        defaults = assets.config_dir()
        self.write(self.system, "[openwebui]\nport = 3100\n")
        self.write(self.system, "[launcher]\nnamespace = system\n", "cli.ini")
        layers = config.layers(defaults, self.project / "config")
        self.assertEqual((config.load(*layers).port, config.load(*layers).namespace_name), (3000, ""))
        self.write(self.project / "config", "[openwebui]\nport = 3200\n")
        self.write(self.project / "config", "[launcher]\nnamespace = project\n", "cli.ini")
        self.assertEqual((config.load(*layers).port, config.load(*layers).namespace_name), (3200, "project"))
        # The selected layer's list is read with its own local list, not with /etc/loaf's.
        self.write(self.system, "[models.chat.a]\nmodel_gguf = hf.co/o/r:Q4_K_M\nrevision_gguf = " + "a" * 40 + "\n", "models.ini")
        self.write(self.system, "[models.chat.b]\nmodel_gguf = hf.co/o/r:Q8_0\nrevision_gguf = " + "b" * 40 + "\n",
                   "models.local.ini")
        self.write(self.project / "config", "[models.chat.c]\nmodel_gguf = hf.co/o/r:Q4_K_M\nrevision_gguf = " + "c" * 40 + "\n", "models.ini")
        self.write(self.project / "config", "[models.chat.d]\nmodel_gguf = hf.co/o/r:Q8_0\nrevision_gguf = " + "d" * 40 + "\n",
                   "models.local.ini")
        selected = cli.select_models_file(layers, None, None)
        self.assertEqual(selected, self.project / "config/models.ini")
        self.assertEqual([model.section for model in cli.models.read(selected).chat], ["c", "d"])
        # A local list with no list beside it would be ignored, so it is refused.
        (self.project / "config/models.ini").unlink()
        with self.assertRaisesRegex(cli.models.ModelFileError, "has no .*models.ini to append to"):
            cli.select_models_file(layers, None, None)

    # Status names the seed and CLI settings files of the selected layers.
    def test_status_names_the_split_settings_files(self):
        self.write(self.system, "[openwebui]\nport = 3100\n")
        self.write(self.system, "[launcher]\nnamespace = system\n", "cli.ini")
        self.write(self.project / "config", "[openwebui]\nport = 3200\n")
        self.write(self.project / "config", "[launcher]\nnamespace = project\n", "cli.ini")
        with (
            patch.object(cli.readiness, "check", return_value=True), patch.object(cli.Compose, "execute"),
            redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(cli.main(["--project-dir", str(self.project), "status"]), 0)
        self.assertIn(f"packaged defaults, {self.project / 'config/luntu.ini'}, "
                      f"{self.project / 'config/cli.ini'}", output.getvalue())

    # Status and setup must not warn about a missing namespace.
    def test_status_names_the_settings_without_namespace_warnings(self):
        self.write(self.system, "[openwebui]\nport = 3100\n")
        with (
            patch.object(cli.readiness, "check", return_value=True), patch.object(cli.Compose, "execute"),
            redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(cli.main(["--project-dir", str(self.project), "status"]), 0)
            self.assertIn(f"packaged defaults, {self.project / 'config/luntu.ini'}", output.getvalue())
            self.assertNotIn("namespace", errors.getvalue())
        with (
            patch.object(setup, "check_checkout"), patch.object(setup, "prepare_docker"),
            patch.object(setup, "install_toolkit"), patch.object(setup, "install_venv"),
            patch.object(setup, "prepare_python_wheels"), patch.object(setup, "install_editable"),
            patch.object(setup, "install_test_packages"), patch.object(setup, "create_test_repository"),
            redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(cli.main(["--project-dir", str(self.project), "setup"]), 0)
        self.assertNotIn("namespace", errors.getvalue())


# CFG-4, CFG-5, GEN-3
class SystemModeTests(StockDefaultsTestCase):
    # Simulate a system deployment with mocked host-changing setup parts.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-system-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.system_config = self.root / "etc"
        self.system_config.mkdir()
        self.state = self.root / "var-lib-loaf"
        self.state.mkdir()
        # The setup parts that change the host stay mocks.
        self.host = {name: patch.object(setup, name) for name in (
            "prepare_docker", "install_toolkit", "prepare_system_test_environment", "install_test_packages",
            "create_test_repository")}
        for patcher in (
            patch.dict(os.environ, {"LOAF_SYSTEM_CONFIG_DIR": str(self.system_config)}),
            patch.object(assets, "system_directories", return_value=(self.system_config, self.state)),
            patch.object(cli.luntu, "stored_settings", return_value=None),
            *self.host.values(),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    # Run the CLI with a pinned cwd and a mocked executor.
    def run_cli(self, *arguments, cwd=None):
        with (
            patch.object(cli, "execute_plan") as execute,
            patch.object(cli.Path, "cwd", return_value=cwd or self.root),
            redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors,
        ):
            status = cli.main(list(arguments))
        return status, execute, output.getvalue(), errors.getvalue()

    # System mode reads /etc/loaf settings and serves from /var/lib/loaf.
    def test_system_mode_uses_the_system_settings_and_state_directory(self):
        (self.system_config / "luntu.ini").write_text("[openwebui]\nport = 3111\n", encoding="utf-8")
        status, execute, _, errors = self.run_cli("--system", "run", "offline", "--dry-run")
        self.assertEqual(status, 0, errors)
        compose = execute.call_args.args[0]
        self.assertEqual(compose.project_dir, self.state)
        self.assertEqual(compose.files[0], assets.DATA_DIR / "compose.yml")
        self.assertEqual(compose.settings.port, 3111)

    # A Debian install defaults to system mode unless a project is named explicitly.
    def test_debian_defaults_to_system_and_accepts_explicit_project_selection(self):
        (self.system_config / "luntu.ini").write_text("[openwebui]\nport = 3111\n", encoding="utf-8")
        project = self.root / "portable"
        (project / "config").mkdir(parents=True)
        (project / "config/luntu.ini").write_text("[openwebui]\nport = 3222\n", encoding="utf-8")
        (project / "compose.yml").touch()
        with patch.object(assets, "debian_package", return_value=True):
            for cwd, arguments, expected_project, port in (
                (self.root, ("status", "--dry-run"), self.state, 3111),
                (project, ("status", "--dry-run"), self.state, 3111),
                (project, ("download", "--dry-run"), self.state, 3111),
                (project, ("run", "offline", "--dry-run"), self.state, 3111),
                (project, ("--system", "run", "offline", "--dry-run"), self.state, 3111),
                (self.root, ("--project-dir", str(project), "run", "offline", "--dry-run"), project, 3222),
                (project, ("--config-dir", str(project / "config"), "download", "--dry-run"), project, 3222),
            ):
                with self.subTest(arguments=arguments, cwd=cwd):
                    status, execute, _, _ = self.run_cli(*arguments, cwd=cwd)
                    self.assertEqual(status, 0)
                    compose = execute.call_args.args[0]
                    self.assertEqual((compose.project_dir, compose.settings.port), (expected_project, port))
            self.assertEqual(cli.project_command(self.state, None, None, system=True),
                             [str(assets.SYSTEM_LAUNCHER), "--system"])

    # Test commands use the selected checkout's virtualenv interpreter.
    def test_debian_test_commands_use_the_selected_checkouts_virtualenv(self):
        checkout = self.root / "source checkout"
        (checkout / cli.TESTS_DIR).mkdir(parents=True)
        (checkout / setup.TEST_REQUIREMENTS).touch()
        (checkout / "config").mkdir()
        (checkout / "config/luntu.ini").touch()
        environment = checkout / ".venv"
        python = setup.venv_python(environment)
        python.parent.mkdir(parents=True)
        (environment / "pyvenv.cfg").touch()
        for executable in (python, environment / "bin/loaf"):
            executable.touch(mode=0o755)
        with (
            patch.object(assets, "debian_package", return_value=True),
            patch.object(cli.subprocess, "run") as run,
        ):
            run.return_value.returncode = 5
            for cwd, arguments in (
                (checkout, ("test", "--config-dir", str(checkout / "config"))),
                (self.root, ("test", "--project-dir", str(checkout), "--config-dir", "settings",
                             "-v", "--badges", "--cpu")),
            ):
                with self.subTest(arguments=arguments):
                    status, _, _, _ = self.run_cli(*arguments, cwd=cwd)
                    self.assertEqual(status, 5)
                    run.assert_called_once_with([str(python), "-I", "-m", "loaf", *arguments], check=False)
                    run.reset_mock()
            # The Debian launcher runs on the system Python, so the checkout's virtualenv gets the test packages.
            (checkout / setup.PYTHON_PACKAGE_DIR / "pyproject.toml").touch()
            with patch.object(cli.sys, "prefix", cli.sys.base_prefix):
                status, _, output, _ = self.run_cli("--project-dir", str(checkout), "setup", "test-packages",
                                                    "--dry-run")
            self.assertEqual(status, 0)
            self.assertIn(f"install them into {environment}.", output)
            run.assert_not_called()

    # Inside a checkout, tests run from the bundled verification suite.
    def test_debian_test_uses_the_bundled_suite_inside_a_checkout(self):
        (self.root / cli.TESTS_DIR).mkdir(parents=True)
        (self.root / "python-package/pyproject.toml").touch()
        (self.root / "config").mkdir()
        (self.root / "config/luntu.ini").touch()
        verification = self.root / "installed verification"
        tests = verification / cli.TESTS_DIR
        tests.mkdir(parents=True)
        with (
            patch.object(assets, "debian_package", return_value=True),
            patch.object(assets, "SYSTEM_TEST_SOURCE", verification),
            patch.object(cli.subprocess, "run") as run,
        ):
            run.return_value.returncode = 0
            self.assertEqual(self.run_cli("test")[0], 0)
            command = run.call_args.args[0]
            self.assertIn(str(tests), command)
            self.assertEqual(command[-3:], [str(self.state / "tests")] * 2 + [str(self.state / "tests/test.log")])
            self.assertEqual(run.call_args.kwargs["cwd"], verification)

            (self.system_config / "cli.ini").write_text("[tests]\nlog_file = reports/run.log\n", encoding="utf-8")
            self.assertEqual(self.run_cli("test")[0], 0)
            self.assertEqual(run.call_args.args[0][-1], str(self.state / "reports/run.log"))

    # Debian setup uses the installed test environment rather than the checkout's.
    def test_debian_setup_tests_uses_the_installed_environment_inside_a_checkout(self):
        (self.root / cli.TESTS_DIR).mkdir(parents=True)
        (self.root / setup.TEST_REQUIREMENTS).touch()
        (self.root / "config").mkdir()
        (self.root / "config/luntu.ini").touch()
        with (
            patch.object(assets, "debian_package", return_value=True),
            patch.object(setup, "install_test_packages") as install,
        ):
            status, _, output, _ = self.run_cli("setup", "test-packages", "--dry-run")
            self.assertEqual(status, 0)
            self.assertIn("with APT", output)
            self.assertIn(f"install them into {setup.system_test_environment(self.state)}.", output)
            install.assert_not_called()
            self.assertEqual(self.run_cli("setup", "test-packages")[0], 0)
            install.assert_called_once_with(self.state, system=True, allow_downloads=True)

    # A missing virtualenv produces the exact setup command to fix it.
    def test_debian_test_reports_how_to_prepare_a_missing_virtualenv(self):
        (self.root / cli.TESTS_DIR).mkdir(parents=True)
        (self.root / "python-package/pyproject.toml").touch()
        with patch.object(assets, "debian_package", return_value=True), patch.object(cli.subprocess, "run") as run:
            status, _, _, errors = self.run_cli("test", "--project-dir", str(self.root))
        self.assertEqual(status, 1)
        self.assertIn(str(self.root / ".venv"), errors)
        self.assertIn("python3 -m loaf setup venv wheels editable", errors)
        run.assert_not_called()

    # Missing project settings suggest the system launcher command.
    def test_missing_project_settings_point_to_the_installed_debian_launcher(self):
        with (
            patch.object(assets, "system_deployment_installed", return_value=True),
            patch.object(cli.Path, "cwd", return_value=self.root),
            redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit),
        ):
            cli.main(["status", "--cpu", "--dry-run"])
        self.assertIn(f"{assets.SYSTEM_LAUNCHER} --system status --cpu --dry-run", errors.getvalue())

    # System mode rejects project options and requires its state directory.
    def test_system_mode_refuses_project_options_and_a_missing_state_directory(self):
        for arguments, message in (
            (("--system", "--project-dir", ".", "status"), "Omit --project-dir and --config-dir"),
            (("--system", "setup", "--with-docker-deps"), "uses the Debian package's dependencies"),
        ):
            with self.subTest(arguments=arguments), self.assertRaises(SystemExit):
                self.run_cli(*arguments)
        # The example names a part that the system deployment accepts.
        with redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit):
            cli.main(["--system", "setup", "--force"])
        self.assertIn("for example: loaf setup docs --force", errors.getvalue())
        status, _, output, _ = self.run_cli("--system", "setup", "test-packages", "--dry-run")
        self.assertEqual(status, 0)
        self.assertIn("Try to install python3-aiohttp python3-httpx python3-yarl with APT.", output)
        self.assertIn(str(setup.system_test_environment(self.state)), output)
        self.state.rmdir()
        status, _, _, errors = self.run_cli("--system", "status")
        self.assertEqual(status, 1)
        self.assertIn("system deployment directory", errors)

    # System setup prepares the deployment without creating secret files; Luntu's first start creates secrets.
    def test_system_setup_prepares_the_deployment_without_secret_files(self):
        (self.system_config / "luntu.ini").write_text(
            "[open_terminal]\nenabled = true\n[transfer]\narchive_version_min = 5\n", encoding="utf-8")
        status, _, output, errors = self.run_cli("--system", "setup")
        self.assertEqual(status, 0, errors)
        self.assertIn("prepared the system deployment", output)
        for name in ("prepare_docker", "install_toolkit", "prepare_system_test_environment",
                     "install_test_packages"):
            getattr(setup, name).assert_called_once()
        setup.install_test_packages.assert_called_once_with(self.state, system=True, allow_downloads=True)
        self.assertFalse((self.system_config / "secrets").exists())
        self.assertFalse((self.system_config / "secrets/terminal-server.secret").exists())
        # The removed key part is refused in system mode too and changes nothing.
        with redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit):
            cli.main(["--system", "setup", "terminal-server-key"])
        self.assertIn("setup part terminal-server-key is gone", errors.getvalue())
        self.assertFalse((self.system_config / "secrets").exists())

    # A setgid directory gives its lock to the group; otherwise only docker members share it.
    def test_a_setgid_directory_shares_its_lock_with_the_group(self):
        shared = self.root / "shared"
        shared.mkdir()
        shared.chmod(0o2770)
        with locks.project_lock(shared / ".run.lock"):
            pass
        self.assertEqual(stat.S_IMODE((shared / ".run.lock").stat().st_mode), 0o660)
        with locks.project_lock(self.root / ".run.lock"):
            pass
        # Elsewhere the docker group shares the lock, so that its members can use a project after a root run.
        try:
            docker = grp.getgrnam(locks.SHARED_GROUP).gr_gid
        except KeyError:
            docker = None
        member = docker is not None and (os.geteuid() == 0 or docker in (os.getegid(), *os.getgroups()))
        lock = (self.root / ".run.lock").stat()
        self.assertEqual(stat.S_IMODE(lock.st_mode), 0o660 if member else 0o600)
        if member:
            self.assertEqual(lock.st_gid, docker)


# DOC-1, GEN-3
class GuideTests(unittest.TestCase):
    # Version output names the installation, data and config locations.
    def test_version_reports_the_release_installation_and_default_deployment(self):
        with patch.object(assets, "debian_package", return_value=False), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(["version"]), 0)
        report = output.getvalue()
        self.assertIn(f"loaf {assets.release_version()}\n", report)
        checkout = assets.source_checkout()
        if checkout is not None:
            self.assertRegex(report, rf"(?m)^Deployment data: +{re.escape(str(assets.data_path(checkout, Path('dist'))))}$")
            self.assertRegex(report, rf"(?m)^Configuration: +{re.escape(str(checkout / 'config'))}$")
        else:
            self.assertRegex(report, r"(?m)^Deployment data: +")
            self.assertRegex(report, r"(?m)^Configuration: +")
        self.assertRegex(report, r"(?m)^Default deployment: +current directory")
        with patch.object(assets, "debian_package", return_value=True), redirect_stdout(io.StringIO()) as output:
            cli.main(["version"])
        self.assertRegex(output.getvalue(), r"(?m)^Installation: +Debian package$")
        self.assertRegex(output.getvalue(), r"(?m)^Deployment data: +/var/lib/loaf$")
        self.assertRegex(output.getvalue(), r"(?m)^Configuration: +/etc/loaf$")
        self.assertRegex(output.getvalue(), r"(?m)^Default deployment: +system deployment")
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["version", "--dry-run"])

    # A local build links to the release tag, not the bare version.
    def test_documentation_links_to_the_release_for_a_local_build(self):
        with patch.object(assets, "release_version", return_value="0.8.1+build.17"):
            self.assertTrue(docs.release_url().endswith("/blob/v0.8.1"))

    # `docs` lists user guides and rejects unknown names.
    def test_docs_list_every_user_guide_and_refuse_unknown_names(self):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(["docs"]), 0)
        listing = output.getvalue()
        for name in ("readme", "installation", "configuration", "open-webui", "transfer", "architecture", "loaf.1"):
            self.assertRegex(listing, rf"(?m)^  {name} ")
        self.assertNotIn("record", listing)
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(cli.main(["docs", "missing"]), 1)
        self.assertIn("No guide named 'missing'", errors.getvalue())

    # Relative links stay local; repository links become release URLs.
    def test_links_point_into_the_exported_docs_or_the_release(self):
        files = {
            PurePosixPath("README.md"): None,
            PurePosixPath("docs/launcher.md"): None,
        }
        with tempfile.TemporaryDirectory() as folder:
            guide = Path(folder) / "guide.md"
            guide.write_text(
                "[R](../README.md) [S](launcher.md#select-models) [C](../python-package/src/loaf/data/compose.yml) "
                "[W](../.github/workflows/verify.yml) [U](https://example.invalid/x) [A](#local)\n"
                "[RR](/README.md) [RS](/docs/launcher.md#L2) [RW](/.github/workflows/verify.yml#L3)\n",
                encoding="utf-8",
            )
            files[PurePosixPath("docs/guide.md")] = guide
            rendered = docs.render(PurePosixPath("docs/guide.md"), files, "https://git.example/loaf/blob/v1")
        self.assertEqual(rendered, (
            "[R](README.md) [S](launcher.md#select-models) "
            "[C](https://git.example/loaf/blob/v1/python-package/src/loaf/data/compose.yml) "
            "[W](https://git.example/loaf/blob/v1/.github/workflows/verify.yml) [U](https://example.invalid/x) "
            "[A](#local)\n"
            "[RR](README.md) [RS](launcher.md#L2) [RW](https://git.example/loaf/blob/v1/.github/workflows/verify.yml#L3)\n"
        ))

    # Export stamps its release and only replaces another release's files.
    def test_export_writes_a_stamped_copy_and_keeps_user_directories(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            with redirect_stdout(io.StringIO()):
                docs.export(project)
                stamp = project / "docs" / docs.STAMP
                self.assertEqual(stamp.read_text().strip(), assets.release_version())
                functions = project / "docs/examples/functions"
                for name in ("ollama_tool_history.py", "markdown_normalizer.py", "metadata_id_debug.py",
                             "LICENSE.fu-jie.txt"):
                    self.assertTrue((functions / name).is_file(), name)
                self.assertIn("(examples/functions/ollama_tool_history.py)",
                              (project / "docs/open-webui.md").read_text(encoding="utf-8"))
                self.assertTrue((project / "docs/loaf.1").is_file())
                self.assertFalse(list(project.glob("docs/*-record.md")))
                # Guides of another release and directories without a stamp stay unless force replaces them.
                stamp.write_text("0.0.1\n", encoding="utf-8")
                (project / "docs/obsolete.md").touch()
                docs.export(project)
                self.assertTrue((project / "docs/obsolete.md").exists())
                docs.export(project, force=True)
                self.assertFalse((project / "docs/obsolete.md").exists())
                stamp.unlink()
                (project / "docs/notes.md").touch()
                docs.export(project)
            self.assertTrue((project / "docs/notes.md").is_file())
            self.assertEqual(sorted(path.name for path in project.iterdir()), ["docs"])

    # The man page lists each command and describes every option exactly once.
    def test_manual_page_lists_every_command_and_describes_each_option_once(self):
        page = docs.manual_page()
        self.assertTrue(page.startswith(".TH LOAF 1 "))
        for name in cli.COMMAND_HELP:
            self.assertIn(f"\\fB{docs.roff(name)}\\fR {docs.roff(cli.command_arguments(name))}", page)
        sections = ("NAME", "SYNOPSIS", "DESCRIPTION", "COMMANDS", "OPTIONS", "GLOBAL OPTIONS", "FILES", "SEE ALSO")
        self.assertEqual(re.findall(r"^\.SH (.+)$", page, re.MULTILINE), list(sections))
        commands = page[page.index(".SH COMMANDS"):page.index(".SH OPTIONS")]
        # Commands name their options; the option sections describe each one once.
        self.assertIn("Options: \\fB\\-\\-config\\-dir\\fR, \\fB\\-\\-namespace\\fR", commands)
        self.assertNotIn("Use PATH for settings", commands)
        parser = argparse.ArgumentParser(add_help=False)
        cli.add_options(parser)
        for action in parser._actions:
            if action.help != argparse.SUPPRESS:
                with self.subTest(option=action.option_strings[-1]):
                    self.assertEqual(page.count(f".TP\n\\fB{docs.roff(', '.join(action.option_strings))}\\fR"), 1)
                    self.assertEqual(page.count(docs.roff(action.help)), 1)
        globals_section = page[page.index(".SH GLOBAL OPTIONS"):page.index(".SH FILES")]
        self.assertIn("\\-\\-system", globals_section)
        self.assertNotIn("\\-\\-config\\-dir", globals_section)


