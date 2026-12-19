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

    # Render a verbose dry-run plan for the fixture project.
    def plan(self, *arguments):
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            code = cli.main(["--project-dir", str(self.project), "-vv", *arguments, "run", "offline", "--dry-run"])
        return code, output.getvalue(), errors.getvalue()

    # A project's settings trigger its deployment; its own compose.yml is ignored.
    def test_a_project_with_settings_uses_this_loafs_files_and_ignores_its_own(self):
        (self.project / "config").mkdir()
        (self.project / "config/config.ini").touch()
        # A Compose file in the project does not change the deployment files.
        (self.project / "compose.yml").write_text("services: {}\n", encoding="utf-8")
        code, output, _ = self.plan()
        self.assertEqual(code, 0)
        self.assertIn(f"--file {assets.DATA_DIR / 'compose.yml'}", output)
        self.assertNotIn(f"--file {self.project / 'compose.yml'}", output)

    # Without config.ini a directory is not a project; --config-dir can supply settings.
    def test_a_directory_without_settings_is_no_project(self):
        (self.project / "compose.yml").write_text("services: {}\n", encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.plan()
        settings = self.project / "settings"
        settings.mkdir()
        (settings / "config.ini").touch()
        # The settings of --config-dir count as well.
        self.assertEqual(self.plan("--config-dir", str(settings))[0], 0)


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
class SettingsLayerTests(unittest.TestCase):
    # Isolate system and project settings layers in a temporary root.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-layers-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.system = self.root / "etc-loaf"
        self.system.mkdir()
        self.project = self.root / "project"
        (self.project / "config").mkdir(parents=True)
        (self.project / "config/config.ini").touch()
        environment = patch.dict(os.environ, {"LOAF_SYSTEM_CONFIG_DIR": str(self.system)})
        environment.start()
        self.addCleanup(environment.stop)

    # Write config content into one settings layer.
    def write(self, directory, text, name="config.ini"):
        (directory / name).write_text(text, encoding="utf-8")

    # Precedence is project over system over packaged defaults.
    def test_project_settings_override_system_settings_which_override_defaults(self):
        self.write(self.system, "[webui]\nport = 3100\nauth = false\n"
                                 "[launcher]\nwait_timeout = 400\n")
        self.write(self.project / "config", "[webui]\nport = 3200\n")
        layers = config.layers(assets.DATA_DIR / "config", self.project / "config")
        self.assertEqual(layers, (assets.DATA_DIR / "config", self.system, self.project / "config"))
        settings = config.load(*layers)
        self.assertEqual((settings.port, settings.auth, settings.wait_timeout), (3200, False, 400))

    # Only a project may move the system layer or drop it entirely.
    def test_only_the_project_can_move_or_skip_the_system_settings(self):
        other = self.root / "other"
        other.mkdir()
        self.write(other, "[webui]\nport = 3300\n")
        self.write(self.system, "[webui]\nport = 3100\n")
        defaults = assets.DATA_DIR / "config"
        self.write(self.project / "config", f"[launcher]\nsystem_config = {other}\n")
        self.assertEqual(config.load(*config.layers(defaults, self.project / "config")).port, 3300)
        self.write(self.project / "config", "[launcher]\nsystem_config =\n")
        self.assertEqual(config.layers(defaults, self.project / "config"), (defaults, self.project / "config"))
        self.write(self.project / "config", "[launcher]\nsystem_config = relative\n")
        with self.assertRaisesRegex(config.ConfigError, "absolute directory"):
            config.layers(defaults, self.project / "config")
        self.write(self.project / "config", "")
        self.write(self.system, f"[launcher]\nsystem_config = {other}\n")
        with self.assertRaisesRegex(config.ConfigError, "only in a project"):
            config.layers(defaults, self.project / "config")

    # The highest layer that provides models.ini wins.
    def test_models_come_from_the_highest_layer_with_a_list(self):
        layers = config.layers(assets.DATA_DIR / "config", self.project / "config")
        self.assertEqual(cli.select_models_file(layers, None, None), assets.DATA_DIR / "config/models.ini")
        self.write(self.system, "", "models.ini")
        self.assertEqual(cli.select_models_file(layers, None, None), self.system / "models.ini")
        self.write(self.project / "config", "", "models.ini")
        self.assertEqual(cli.select_models_file(layers, None, None), self.project / "config/models.ini")

    # Each layer's config.local.ini and models.local.ini belong to that layer: the local file wins within its layer only.
    def test_local_files_belong_to_their_layer(self):
        defaults = assets.DATA_DIR / "config"
        self.write(self.system, "[webui]\nport = 3100\n")
        self.write(self.system, "[webui]\nport = 3150\n", "config.local.ini")
        layers = config.layers(defaults, self.project / "config")
        self.assertEqual(config.load(*layers).port, 3150)
        self.write(self.project / "config", "[webui]\nport = 3200\n")
        self.assertEqual(config.load(*layers).port, 3200)
        self.write(self.project / "config", "[webui]\nport = 3250\n", "config.local.ini")
        self.assertEqual(config.load(*layers).port, 3250)
        # The list of the highest layer is read with its own local list, not with a lower layer's.
        self.write(self.system, "[models.chat.a]\nmodel_gguf = hf.co/o/r:Q4_K_M\nrevision_gguf = " + "a" * 40 + "\n", "models.ini")
        self.write(self.system, "[models.chat.b]\nmodel_gguf = hf.co/o/r:Q8_0\nrevision_gguf = " + "b" * 40 + "\n",
                   "models.local.ini")
        selected = cli.select_models_file(layers, None, None)
        self.assertEqual(selected, self.system / "models.ini")
        self.assertEqual([model.section for model in cli.models.read(selected).chat], ["a", "b"])
        # A local list with no list beside it would be ignored, so it is refused.
        self.write(self.project / "config", "[models.chat.c]\n", "models.local.ini")
        with self.assertRaisesRegex(cli.models.ModelFileError, "has no .*models.ini to append to"):
            cli.select_models_file(layers, None, None)

    # Status names every settings file in use, the local ones too.
    def test_status_names_the_local_settings_files(self):
        self.write(self.system, "[webui]\nport = 3100\n", "config.local.ini")
        self.write(self.project / "config", "[webui]\nport = 3200\n", "config.local.ini")
        with (
            patch.object(cli.readiness, "check", return_value=True), patch.object(cli.Compose, "execute"),
            redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(cli.main(["--project-dir", str(self.project), "status"]), 0)
        self.assertIn(f"packaged defaults, {self.system / 'config.local.ini'}, {self.project / 'config/config.ini'}, "
                      f"{self.project / 'config/config.local.ini'}", output.getvalue())

    # Status and setup must not warn about a missing namespace.
    def test_status_names_the_settings_without_namespace_warnings(self):
        self.write(self.system, "[webui]\nport = 3100\n")
        with (
            patch.object(cli.readiness, "check", return_value=True), patch.object(cli.Compose, "execute"),
            redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(cli.main(["--project-dir", str(self.project), "status"]), 0)
            self.assertIn(f"packaged defaults, {self.system / 'config.ini'}", output.getvalue())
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
        (self.system_config / "config.ini").write_text("[webui]\nport = 3111\n", encoding="utf-8")
        status, execute, _, _ = self.run_cli("--system", "run", "offline")
        self.assertEqual(status, 0)
        compose = execute.call_args.args[0]
        self.assertEqual(compose.project_dir, self.state)
        self.assertEqual(compose.files[0], assets.DATA_DIR / "compose.yml")
        self.assertEqual(compose.settings.port, 3111)
        self.assertEqual(execute.call_args.kwargs["lock_path"], self.state / ".run.lock")

    # A Debian install defaults to system mode unless a project is named explicitly.
    def test_debian_defaults_to_system_and_accepts_explicit_project_selection(self):
        (self.system_config / "config.ini").write_text("[webui]\nport = 3111\n", encoding="utf-8")
        project = self.root / "portable"
        (project / "config").mkdir(parents=True)
        (project / "config/config.ini").write_text("[webui]\nport = 3222\n", encoding="utf-8")
        (project / "compose.yml").touch()
        with patch.object(assets, "debian_package", return_value=True):
            for cwd, arguments, expected_project, port in (
                (self.root, ("status", "--dry-run"), self.state, 3111),
                (project, ("status", "--dry-run"), self.state, 3111),
                (project, ("download", "--dry-run"), self.state, 3111),
                (project, ("run", "offline", "--dry-run"), self.state, 3111),
                (project, ("--system", "run", "offline"), self.state, 3111),
                (self.root, ("--project-dir", str(project), "run", "offline"), project, 3222),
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
        (checkout / "config/config.ini").touch()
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
        (self.root / "config/config.ini").touch()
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

            (self.system_config / "config.ini").write_text("[tests]\nlog_file = reports/run.log\n", encoding="utf-8")
            self.assertEqual(self.run_cli("test")[0], 0)
            self.assertEqual(run.call_args.args[0][-1], str(self.state / "reports/run.log"))

    # Debian setup uses the installed test environment rather than the checkout's.
    def test_debian_setup_tests_uses_the_installed_environment_inside_a_checkout(self):
        (self.root / cli.TESTS_DIR).mkdir(parents=True)
        (self.root / setup.TEST_REQUIREMENTS).touch()
        (self.root / "config").mkdir()
        (self.root / "config/config.ini").touch()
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
        self.assertIn("for example: loaf setup terminal-server-key --force", errors.getvalue())
        status, _, output, _ = self.run_cli("--system", "setup", "test-packages", "--dry-run")
        self.assertEqual(status, 0)
        self.assertIn("Try to install python3-aiohttp python3-httpx python3-yarl with APT.", output)
        self.assertIn(str(setup.system_test_environment(self.state)), output)
        self.state.rmdir()
        status, _, _, errors = self.run_cli("--system", "status")
        self.assertEqual(status, 1)
        self.assertIn("system deployment directory", errors)

    # The system terminal key is group-readable by the deployment group.
    def test_system_setup_creates_a_group_readable_key(self):
        group = grp.getgrgid(os.getgid()).gr_name
        (self.system_config / "config.ini").write_text(
            "[terminal_server]\n# secret_file = config/secrets/terminal-server.secret\n", encoding="utf-8",
        )
        key = self.system_config / "secrets/terminal-server.secret"
        with patch.object(setup, "SYSTEM_GROUP", group):
            # Plain setup prepares the host and test environment; with the terminal server disabled, no key.
            status, _, output, _ = self.run_cli("--system", "setup")
            self.assertEqual(status, 0)
            self.assertFalse(key.exists())
            self.assertIn("prepared the system deployment", output)
            self.assertIn("Create the terminal server key: [skip]", output)
            for name in ("prepare_docker", "install_toolkit", "prepare_system_test_environment",
                         "install_test_packages"):
                getattr(setup, name).assert_called_once()
            setup.install_test_packages.assert_called_once_with(self.state, system=True, allow_downloads=True)
            status, _, output, _ = self.run_cli("--system", "setup", "terminal-server-key")
        self.assertEqual(status, 0)
        self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o640)
        self.assertEqual(key.stat().st_gid, os.getgid())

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


