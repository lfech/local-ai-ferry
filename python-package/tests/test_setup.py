"""Host setup probes and package selection without modifying the host."""

from contextlib import ExitStack, contextmanager, redirect_stderr, redirect_stdout
from csv import reader
from hashlib import sha256
from io import BytesIO, StringIO
import grp
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from loaf import cli, setup, statusline
from tests import ROOT, StockDefaultsTestCase


# The setup parts that prepare the host, the checkout's Python or the test repository.
HOST_ACTIONS = ("prepare_docker", "install_toolkit", "install_venv", "prepare_python_wheels", "install_editable",
                "install_test_packages", "create_test_repository")


@contextmanager
def host_actions(**effects):
    """Replace the host-changing setup functions with mocks, in the order the setup parts run them."""
    with ExitStack() as stack:
        mocks = {name: stack.enter_context(patch.object(setup, name, side_effect=effects.get(name)))
                 for name in HOST_ACTIONS}
        stack.enter_context(patch.object(setup, "check_checkout"))
        yield mocks


# Host setup probes and setup-part selection with every host change mocked out (SET-1, SET-2, SET-3, CFG-5, GEN-4).
class SetupTests(StockDefaultsTestCase):
    def quick_setup_project(self, directory):
        """A source checkout: setup prepares its virtualenv instead of a standalone deployment."""
        project = Path(directory).resolve()
        (project / setup.PYTHON_PACKAGE_DIR).mkdir()
        (project / setup.PYTHON_PACKAGE_DIR / "pyproject.toml").touch()
        return project

    # A full checkout setup prepares everything in dependency order under one lock.
    def test_setup_prepares_the_installation_under_one_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            project = self.quick_setup_project(directory)
            (project / "config").mkdir()
            (project / "config/config.ini").write_text("[terminal_server]\nenabled = true\n", encoding="utf-8")

            order = []

            # Record the run order and assert the lock is still held.
            def step(name):
                def run(*args, **kwargs):
                    order.append(name)
                    with self.assertRaises(cli.AlreadyRunningError), cli.project_lock(project / ".run.lock"):
                        self.fail("setup released its checkout lock")
                return run

            with (
                patch("loaf.cli.subprocess.run") as run,
                host_actions(**{name: step(name) for name in HOST_ACTIONS}) as actions,
                patch.object(cli, "Compose") as compose,
                redirect_stdout(StringIO()) as output, redirect_stderr(StringIO()),
            ):
                self.assertEqual(cli.main(["--project-dir", directory, "setup"]), 0)

            # Every part of a checkout runs in the order of the list; apt-repository comes last.
            self.assertEqual(order, list(HOST_ACTIONS))
            actions["prepare_docker"].assert_called_once_with(project, allow_downloads=True)
            actions["install_test_packages"].assert_called_once_with(project, system=False, allow_downloads=True)
            self.assertEqual(actions["create_test_repository"].call_args.args[1],
                             setup.data_path(project, setup.TEST_REPOSITORY_DIR))
            self.assertEqual((project / cli.config.TERMINAL_SECRET).stat().st_mode & 0o777, 0o600)
            self.assertEqual((project / "config/models.ini").read_bytes(),
                             (cli.assets.config_dir() / "models.ini").read_bytes())
            self.assertIn("source .venv/bin/activate", output.getvalue().replace(str(project) + "/", ""))
            run.assert_not_called()
            compose.assert_not_called()

    # Default setup skips unavailable parts with a reason; naming one makes it fail.
    def test_default_setup_skips_parts_the_host_cannot_use_but_named_parts_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            project = self.quick_setup_project(directory)
            unavailable = setup.PartUnavailable("The Docker packages need Debian 12 (bookworm) or 13 (trixie).")
            with (
                host_actions(prepare_docker=unavailable) as actions,
                redirect_stdout(StringIO()) as output, redirect_stderr(StringIO()) as errors,
            ):
                self.assertEqual(cli.main(["--project-dir", directory, "setup", "-apt-repository"]), 0)
                # Without --verbose, each part is one bare status line; the log keeps the skip reasons.
                self.assertIn("Cache and install Docker: [skip]\n", output.getvalue())
                self.assertIn("Create the terminal server key: [skip]\n", output.getvalue())
                self.assertIn("Create the terminal server key: [skip]\nCreate the insight secrets: [skip]\n", output.getvalue())
                self.assertIn("Cache and install the NVIDIA toolkit: [ok]\n", output.getvalue())
                self.assertNotIn("Debian 12", output.getvalue())
                self.assertIn("Skip: The Docker packages need Debian 12",
                              setup.data_path(project, cli.SETUP_LOG).read_text())
                self.assertIn("Skipped docker, terminal-server-key, insight-key. Run loaf setup "
                              "docker terminal-server-key insight-key after resolving the reasons "
                              "that loaf --verbose setup shows.", output.getvalue())
                actions["install_toolkit"].assert_called_once()
                actions["create_test_repository"].assert_not_called()

                self.assertEqual(cli.main(["--project-dir", directory, "setup", "docker", "toolkit"]), 1)

            self.assertIn("Error: The Docker packages need Debian 12", errors.getvalue())
            self.assertEqual(actions["install_toolkit"].call_count, 1)

    # Renamed setup parts still name their replacement.
    def test_renamed_parts_name_their_replacement(self):
        for old, new in cli.RENAMED_PARTS.items():
            with (self.subTest(old=old), redirect_stderr(StringIO()) as errors, self.assertRaises(SystemExit)):
                cli.main(["setup", old])
            self.assertIn(f"setup part {old} is now {new}.", errors.getvalue())

    # The key part touches only the configured path and keeps an existing key.
    def test_key_only_uses_the_configured_path_and_preserves_existing_key(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            config_dir = project / "settings"
            config_dir.mkdir()
            (config_dir / "config.ini").write_text("[terminal_server]\nsecret_file=private/terminal.key\n")
            key = project / "private/terminal.key"
            command = ["--project-dir", directory, "setup", "--config-dir", str(config_dir), "terminal-server-key"]

            with (
                host_actions() as actions,
                patch.object(setup, "prepare_configuration") as configuration,
                redirect_stdout(StringIO()) as log,
            ):
                self.assertEqual(cli.main([*command, "--dry-run"]), 0)
                self.assertFalse(key.parent.exists())
                self.assertEqual(cli.main(command), 0)
                original = key.read_bytes()
                self.assertEqual(cli.main(command), 0)
                self.assertEqual(key.read_bytes(), original)
                self.assertIn("Create the terminal server key: [kept]\n", log.getvalue())
                self.assertEqual(cli.main([*command, "--force"]), 0)

            self.assertNotEqual(key.read_bytes(), original)
            self.assertIn("Create the terminal server key: [ok]\n"
                          "  Note: The next Open WebUI start updates its terminal connection to the new key.\n",
                          log.getvalue())
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(original.decode(), log.getvalue())
            self.assertEqual(list(key.parent.iterdir()), [key])
            self.assertFalse((project / "config").exists())

            for action in actions.values():
                action.assert_not_called()
            configuration.assert_not_called()

    # A part owned by the other installation channel is refused.
    def test_parts_that_belong_to_the_other_installation_are_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            self.quick_setup_project(directory)
            for arguments, bundled, message in (
                (("setup", "docs"), None, "setup docs does not apply to a source checkout. It carries its own guides"),
                (("setup", "venv"), Path(directory) / "runtime",
                 "setup venv does not apply to a standalone or wheel deployment. Its parts are docker, toolkit, "
                 "test-packages, config, terminal-server-key, insight-key, apt-repository, signature-key."),
            ):
                with (self.subTest(arguments=arguments), patch.object(setup, "bundled_release", return_value=bundled),
                      redirect_stderr(StringIO()) as errors, self.assertRaises(SystemExit)):
                    cli.main(["--project-dir", directory, *arguments])
                self.assertIn(message, errors.getvalue())
            self.assertFalse((Path(directory) / "docs").exists())

    # A setup dry run neither runs host actions nor takes the lock.
    def test_setup_dry_run_does_not_execute_or_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            project = self.quick_setup_project(directory)
            with host_actions() as actions, patch("loaf.cli.subprocess.run") as run:
                with redirect_stdout(StringIO()) as output:
                    self.assertEqual(cli.main(["--project-dir", directory, "setup", "--dry-run"]), 0)

            for action in actions.values():
                action.assert_not_called()
            run.assert_not_called()
            self.assertIn("Cache the launcher wheel and its build requirements", output.getvalue())
            self.assertIn(f"in editable mode", output.getvalue())
            self.assertIn(f"into {setup.data_path(project, setup.TEST_REPOSITORY_DIR)} if missing.", output.getvalue())
            self.assertFalse((project / ".run.lock").exists())

    # An installer failure keeps its exit status and points at the Debian guide.
    def test_setup_preserves_installer_failure_and_links_to_guidance(self):
        with tempfile.TemporaryDirectory() as directory:
            self.quick_setup_project(directory)
            with (
                host_actions(install_toolkit=subprocess.CalledProcessError(7, ["apt-get"])) as actions,
                patch.object(cli, "Compose") as compose,
                redirect_stderr(StringIO()) as errors,
            ):
                self.assertEqual(cli.main(["--project-dir", directory, "setup"]), 7)

            compose.assert_not_called()
            actions["install_venv"].assert_not_called()
            self.assertIn("apt-get failed (exit 7)", errors.getvalue())
            self.assertIn("docs/debian.md", errors.getvalue())

    # An install dry run creates no virtualenv, files or lock.
    def test_install_dry_run_creates_no_environment_or_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            project = self.quick_setup_project(directory)
            with host_actions() as actions, redirect_stdout(StringIO()) as log:
                self.assertEqual(cli.main(["--project-dir", directory, "install", "--dry-run"]), 0)

            self.assertIn(".venv", log.getvalue())
            self.assertEqual(set(project.iterdir()), {project / setup.PYTHON_PACKAGE_DIR})

        actions["install_venv"].assert_not_called()

    # A pip-installed loaf outside a checkout prepares a deployment.
    def test_wheel_installed_setup_outside_a_checkout_prepares_a_deployment(self):
        # A pip-installed loaf has no bundled release; outside a checkout it sets up like the executable.
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory).resolve()
            with (
                patch.object(setup, "bundled_release", return_value=None),
                host_actions() as actions,
                redirect_stdout(StringIO()) as log,
                redirect_stderr(StringIO()),
            ):
                self.assertEqual(cli.main(["--project-dir", directory, "setup"]), 0)

            for name in ("install_venv", "prepare_python_wheels", "install_editable"):
                actions[name].assert_not_called()
            for name in ("prepare_docker", "install_toolkit", "install_test_packages"):
                actions[name].assert_called_once()
            # The fixture defaults disable the terminal server, so its key and repository wait until it is enabled.
            actions["create_test_repository"].assert_not_called()
            self.assertIn("Skipped terminal-server-key, insight-key, apt-repository.", log.getvalue())
            self.assertIn("Deployment ready", log.getvalue())
            self.assertTrue((project / "config/config.ini").is_file())
            self.assertTrue((project / "config/models.ini").is_file())
            self.assertTrue((project / "docs/README.md").is_file())
            self.assertFalse((project / cli.config.TERMINAL_SECRET).exists())
            self.assertFalse((project / "docker-project").exists())

    # Root in another user's project needs --allow-root for state-changing commands.
    def test_root_needs_allow_root_in_another_users_project(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            owner = project.stat().st_uid or None
            self.assertIsNone(cli.foreign_owner(project) if os.geteuid() else None)
            with patch.object(cli.os, "geteuid", return_value=0):
                self.assertEqual(cli.foreign_owner(project), owner)
                # A new project belongs to the folder that will hold it.
                self.assertEqual(cli.foreign_owner(project / "new/project"), owner)
            if owner is None:
                return

            for arguments, refused in ((("export",), True), (("export", "--allow-root"), False),
                                       (("export", "--dry-run"), False), (("status",), False)):
                with (self.subTest(arguments=arguments), patch.object(cli, "foreign_owner", return_value=owner),
                      patch("loaf.cli.execute_plan"), patch("loaf.cli.readiness.check", return_value=True),
                      patch.object(cli.transfer, "backup", return_value=None),
                      redirect_stdout(StringIO()), redirect_stderr(StringIO()) as errors):
                    try:
                        cli.main(["--project-dir", directory, *arguments])
                    except (SystemExit, OSError, ValueError):
                        pass
                self.assertEqual(f"belongs to UID {owner}" in errors.getvalue(), refused)

    # A virtualenv owned by another user is refused with the repair command.
    def test_a_virtualenv_owned_by_another_user_names_the_fix(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            (project / ".venv").mkdir()
            (project / ".venv/pyvenv.cfg").touch()
            other = project.stat().st_uid + 1

            with patch.object(setup.os, "geteuid", return_value=other):
                with self.assertRaisesRegex(setup.SetupError, "sudo rm -rf"):
                    setup.install_venv(project)

    # Only the test-packages part installs, under the project lock.
    def test_setup_test_packages_installs_only_the_test_packages_under_the_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory).resolve()

            # Install only when the lock is held, and record the call.
            def install(path, *, system, allow_downloads):
                self.assertEqual((path, system, allow_downloads), (project, False, True))
                with self.assertRaises(cli.AlreadyRunningError), cli.project_lock(project / ".run.lock"):
                    self.fail("setup test-packages released its checkout lock")

            with (
                host_actions(install_test_packages=install) as actions,
                redirect_stdout(StringIO()) as output,
            ):
                self.assertEqual(cli.main(["--project-dir", directory, "setup", "test-packages", "--dry-run"]), 0)
                self.assertFalse((project / ".run.lock").exists())
                actions["install_test_packages"].assert_not_called()
                self.assertEqual(cli.main(["--project-dir", directory, "install", "test-packages"]), 0)

            actions["install_test_packages"].assert_called_once()
            for name in HOST_ACTIONS[:-2]:
                actions[name].assert_not_called()
            self.assertIn(str(setup.data_path(project, setup.PYTHON_WHEEL_DIR)), output.getvalue())
            self.assertFalse((project / cli.config.TERMINAL_SECRET).exists())

    # Test-package setup reports unusable environments instead of guessing a fix.
    def test_setup_test_packages_reports_unusable_environments(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)

            with redirect_stderr(StringIO()) as errors:
                self.assertEqual(cli.main(["--project-dir", directory, "setup", "test-packages"]), 1)
            self.assertIn("No test requirements", errors.getvalue())
            with self.assertRaises(setup.PartUnavailable):
                setup.install_test_packages(project)

            requirements = project / setup.TEST_REQUIREMENTS
            requirements.parent.mkdir(parents=True)
            requirements.write_text("httpx==1\n", encoding="utf-8")
            with (
                patch.object(sys, "base_prefix", sys.prefix), patch.object(setup.subprocess, "run") as run,
                self.assertRaisesRegex(setup.SetupError, "virtualenv that runs loaf test"),
            ):
                setup.install_test_packages(project)

            (project / setup.PYTHON_PACKAGE_DIR / "pyproject.toml").touch()
            with (
                patch.object(sys, "base_prefix", sys.prefix),
                self.assertRaisesRegex(setup.SetupError, "Create it first with loaf setup venv"),
            ):
                setup.install_test_packages(project)

            python = setup.venv_python(project / ".venv")
            python.parent.mkdir(parents=True)
            python.touch()
            identity = json.dumps(["3.10.14", "cpython", "linux-x86_64", "x", ["glibc", "2.36"], [3, 10]])

            with (
                patch.object(sys, "base_prefix", sys.prefix),
                patch.object(setup.subprocess, "check_output", return_value=identity),
                self.assertRaisesRegex(setup.PartUnavailable, "need Python 3.11 or newer"),
            ):
                setup.install_test_packages(project)
            run.assert_not_called()

    # Test wheels are cached once and then installed offline from the cache.
    @unittest.skipIf(sys.version_info < (3, 11), "setup test-packages requires Python 3.11 or newer.")
    def test_setup_tests_caches_wheels_and_installs_only_from_the_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            requirements = project / setup.TEST_REQUIREMENTS
            requirements.parent.mkdir(parents=True)
            requirements.write_text("aiohttp==1\n", encoding="utf-8")
            wheels = setup.data_path(project, setup.PYTHON_WHEEL_DIR)
            calls = []

            # Emulate pip: record the mode and materialize wheels into the staging dir.
            def pip(command, **kwargs):
                action = "install" if "install" in command else "wheel"
                offline = "--no-index" in command
                calls.append((action, offline))
                self.assertEqual(command[command.index("--find-links") + 1], str(wheels))
                if action == "install":
                    self.assertTrue(offline)
                    self.assertEqual(kwargs["env"]["PIP_CONFIG_FILE"], os.devnull)
                elif offline and not (wheels / "aiohttp-1-py3-none-any.whl").is_file():
                    return subprocess.CompletedProcess(command, 1, stdout="No matching distribution")
                else:
                    stage = Path(command[command.index("--wheel-dir") + 1])
                    for name in ("aiohttp-1-py3-none-any.whl", "yarl-1-py3-none-any.whl"):
                        (stage / name).write_bytes(requirements.read_bytes())
                return subprocess.CompletedProcess(command, 0, stdout="pip log\n")

            with (
                patch.object(setup, "test_python", return_value=(Path("/project/.venv/bin/python"), None)),
                patch.object(setup.subprocess, "check_output", return_value=json.dumps(["3.13.5", "cpython", "linux-x86_64", "cpython-313-x86_64-linux-gnu", ["glibc", "2.41"], [3, 13]])),
                patch.object(setup.subprocess, "run", side_effect=pip),
                redirect_stdout(StringIO()), redirect_stderr(StringIO()) as status,
            ):
                with self.assertRaisesRegex(setup.PartUnavailable, "export lacks compatible test wheels"):
                    setup.install_test_packages(project, allow_downloads=False)
                self.assertEqual(calls, [("wheel", True)])
                calls.clear()
                setup.install_test_packages(project)
                self.assertEqual(calls, [("wheel", True), ("wheel", False), ("install", True)])
                self.assertEqual(sorted(path.name for path in wheels.iterdir()), [
                    setup.TEST_WHEEL_RECORD, "aiohttp-1-py3-none-any.whl", "yarl-1-py3-none-any.whl",
                ])

                calls.clear()
                setup.install_test_packages(project)
                self.assertEqual(calls, [("install", True)])
                self.assertIn("Reuse the cached test package wheels", status.getvalue())

                calls.clear()
                (wheels / "yarl-1-py3-none-any.whl").write_bytes(b"damaged")
                setup.install_test_packages(project)
                self.assertEqual(calls, [("wheel", True), ("install", True)])

                self.assertTrue(setup.wheels_are_current(
                    wheels, json.loads((wheels / setup.TEST_WHEEL_RECORD).read_text())["inputs"],
                    setup.TEST_WHEEL_RECORD,
                ))
                self.assertFalse(setup.wheels_are_current(wheels, {}, setup.WHEEL_CACHE_RECORD))

            self.assertFalse([path for path in wheels.iterdir() if path.name.startswith(".loaf-wheels-")])

    # APT source parsing handles one-line list files and deb822 stanzas.
    def test_apt_source_hosts_parses_list_and_deb822_sources(self):
        self.assertEqual(
            setup.apt_source_hosts(
                "deb [arch=amd64] https://download.docker.com/linux/debian trixie stable\n"
                "deb https://user:pass@mirror.invalid/debian trixie main\n", ".list"),
            {"download.docker.com", "mirror.invalid"})

        self.assertEqual(
            setup.apt_source_hosts(
                "Types: deb\nURIs: https://download.docker.com/linux/debian https://cache.invalid/debian\n",
                ".sources"),
            {"download.docker.com", "cache.invalid"})

        self.assertEqual(setup.apt_source_hosts("# deb https://download.docker.com/x\n", ".list"), set())

    # A standalone deployment installs test packages into a private target.
    @unittest.skipIf(sys.version_info < (3, 11), "setup test-packages requires Python 3.11 or newer.")
    def test_standalone_setup_tests_install_into_a_private_target(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            requirements = project / setup.TEST_REQUIREMENTS
            requirements.parent.mkdir(parents=True)
            requirements.write_text("aiohttp==1\n", encoding="utf-8")
            target = setup.data_path(project, Path("dist/tests")) / "packages"
            target.mkdir(parents=True)
            (target / "stale-package.py").write_text("", encoding="utf-8")
            calls = []

            # Record the pip command; this fixture only needs the target.
            def pip(command, **kwargs):
                calls.append(command)
                return subprocess.CompletedProcess(command, 0, stdout="")

            with (
                patch.object(sys, "base_prefix", "/usr"), patch.object(sys, "prefix", "/usr"),
                patch.object(setup.assets, "standalone_executable", return_value=Path("/opt/loaf")),
                patch.object(setup, "wheels_are_current", return_value=True),
                patch.object(setup.subprocess, "check_output", return_value=json.dumps(["3.13.5", "cpython", "linux-x86_64", "cpython-313-x86_64-linux-gnu", ["glibc", "2.41"], [3, 13]])),
                patch.object(setup.subprocess, "run", side_effect=pip),
                redirect_stdout(StringIO()), redirect_stderr(StringIO()),
            ):
                setup.install_test_packages(project)

            install = next(command for command in calls if "install" in command)
            self.assertEqual(install[install.index("--target") + 1], str(target))
            self.assertIn("--no-index", install)
            self.assertTrue(target.is_dir())
            self.assertFalse((target / "stale-package.py").exists())

    # Test requirements pin the Open Terminal version shipped in the image.
    def test_test_requirements_pin_the_bundled_open_terminal_version(self):
        pins = dict(
            line.split("==") for line in (ROOT / setup.TEST_REQUIREMENTS).read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")
        )

        self.assertEqual(set(pins), {"aiohttp", "yarl", "httpx", "open-terminal"})
        self.assertEqual(pins["open-terminal"], cli.config.OPEN_TERMINAL_IMAGE.split("@")[0].rsplit(":", 1)[1].removesuffix("-slim"))

    # System test setup tries APT, then installs the pinned wheels offline.
    @unittest.skipIf(sys.version_info < (3, 11), "setup test-packages requires Python 3.11 or newer.")
    def test_system_setup_tests_attempts_apt_and_installs_the_pinned_wheels(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            environment = setup.system_test_environment(project)
            python = setup.venv_python(environment)
            python.parent.mkdir(parents=True)
            python.touch()
            (environment / "pyvenv.cfg").touch()

            with (
                patch.object(setup, "trusted_system_test_environment", return_value=environment),
                patch.object(setup.subprocess, "run") as run, redirect_stdout(StringIO()) as output,
            ):
                setup.prepare_system_test_environment(project)

            run.assert_not_called()
            self.assertIn(f"Keep the test virtualenv {environment}.", output.getvalue())
            apt_args = ("install", "--no-install-recommends", "python3-aiohttp", "python3-httpx", "python3-yarl")

            for error in (None, subprocess.CalledProcessError(100, "apt-get"), FileNotFoundError("sudo")):
                with (
                    self.subTest(error=error),
                    patch.object(setup, "trusted_system_test_environment", return_value=environment),
                    patch.object(setup.assets, "SYSTEM_TEST_SOURCE", ROOT),
                    patch.object(setup, "apt", side_effect=error) as apt,
                    patch.object(setup, "wheels_are_current", return_value=True),
                    patch.object(setup.subprocess, "check_output", return_value=json.dumps(["3.13.5", "cpython", "linux-x86_64", "cpython-313-x86_64-linux-gnu", ["glibc", "2.41"], [3, 13]])),
                    redirect_stdout(StringIO()) as status, redirect_stderr(StringIO()),
                ):
                    # Assert the APT fallback contract while standing in for pip.
                    def pip(command, **kwargs):
                        apt.assert_called_once_with(*apt_args)
                        self.assertEqual(command[0], str(python))
                        self.assertIn("--no-index", command)
                        self.assertEqual(command[-1], str(ROOT / setup.TEST_REQUIREMENTS))
                        return subprocess.CompletedProcess(command, 0)

                    with patch.object(setup, "run_python_step", side_effect=pip) as install:
                        setup.install_test_packages(project, system=True)

                    install.assert_called_once()
                    self.assertEqual("APT install failed" in status.getvalue(), error is not None)

    # Naming a setup part runs only that part and no others.
    def test_setup_runs_only_named_parts(self):
        with tempfile.TemporaryDirectory() as directory:
            project = self.quick_setup_project(directory)
            with host_actions() as actions, redirect_stdout(StringIO()) as output:
                command = ["--project-dir", directory, "setup", "docker"]
                self.assertEqual(cli.main([*command, "--dry-run"]), 0)
                actions["prepare_docker"].assert_not_called()
                self.assertIn("Debian Docker", output.getvalue())

                self.assertEqual(cli.main(command), 0)

            actions["prepare_docker"].assert_called_once_with(project, allow_downloads=True)
            for name in HOST_ACTIONS[1:]:
                actions[name].assert_not_called()
            self.assertFalse((project / "config/config.ini").exists())
            self.assertFalse((project / cli.config.TERMINAL_SECRET).exists())

    # Release setup creates a project once and keeps local changes.
    def test_release_setup_creates_a_project_and_reuses_it(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as scratch:
            project = Path(directory)
            (project / "loaf").touch()
            command = ["--project-dir", str(project), "setup"]

            with (
                patch.object(setup, "bundled_release", return_value=project / "runtime"),
                host_actions() as actions,
                redirect_stdout(StringIO()) as log,
                redirect_stderr(StringIO()),
            ):
                defaults = [*command, "-docker", "-toolkit", "-test-packages", "-apt-repository"]
                self.assertEqual(cli.main([*defaults, "--dry-run"]), 0)
                self.assertIn(f"Create {project.resolve() / 'config/config.ini'}", log.getvalue())
                self.assertEqual(list(project.iterdir()), [project / "loaf"])

                self.assertEqual(cli.main(defaults), 0)

                configuration = project / "config/config.ini"
                # Every key is commented so that system settings and packaged defaults stay in effect.
                self.assertEqual(cli.config.load(project / "config"), cli.config.Settings())
                self.assertIn("# ollama_mode = ", configuration.read_text(encoding="utf-8"))
                # Setup copies the model list in effect; a later setup keeps the project's changes.
                self.assertEqual((project / "config/models.ini").read_bytes(),
                                 (cli.assets.config_dir() / "models.ini").read_bytes())
                self.assertFalse((project / cli.config.TERMINAL_SECRET).exists())
                # The project uses this loaf's Docker project without a docker-project link.
                self.assertFalse((project / "docker-project").exists())

                with redirect_stdout(StringIO()) as plan:
                    self.assertEqual(cli.main(["--project-dir", str(project), "-vv", "run", "offline", "--dry-run"]), 0)
                self.assertIn(f"--file {cli.assets.DATA_DIR / 'compose.yml'}", plan.getvalue())
                self.assertEqual((project / "docs/.loaf-docs").read_text().strip(), cli.assets.release_version())
                self.assertTrue((project / "docs/README.md").is_file())

                configuration.write_text("# local changes\n", encoding="utf-8")
                self.assertEqual(cli.main(defaults), 0)
                self.assertEqual(configuration.read_text(encoding="utf-8"), "# local changes\n")
                self.assertIn("Create the settings: [kept]\n", log.getvalue())

                with patch("tempfile.tempdir", scratch):
                    self.assertEqual(cli.main([*command, "config", "--force"]), 0)

            self.assertIn("# ollama_mode = ", configuration.read_text(encoding="utf-8"))
            previous, = Path(scratch).glob("loaf-config-*/config.ini.old")
            self.assertEqual(previous.read_text(encoding="utf-8"), "# local changes\n")
            self.assertEqual(previous.parent.stat().st_mode & 0o777, 0o700)
            self.assertIn(f"Replaced {configuration}. The previous file is {previous}.", log.getvalue())
            self.assertFalse(list(configuration.parent.glob("*.old")))
            self.assertFalse((project / ".venv").exists())
            self.assertFalse((project / ".git").exists())
            self.assertFalse((project / setup.PYTHON_PACKAGE_DIR).exists())

            for action in actions.values():
                action.assert_not_called()

    # --force replaces only named parts and preserves the replaced files.
    def test_force_replaces_only_named_parts_and_keeps_replaced_settings(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as scratch:
            project = Path(directory)
            config_dir = project / "config"
            config_dir.mkdir()
            (config_dir / "config.ini").write_text("[launcher]\nnamespace = prod\n", encoding="utf-8")
            (config_dir / "models.ini").write_text("# my models\n", encoding="utf-8")
            (project / "docs").mkdir()
            (project / "docs/notes.txt").write_text("mine\n", encoding="utf-8")
            command = ["--project-dir", directory, "setup"]
            with patch.object(setup, "bundled_release", return_value=project / "runtime"):
                # Without named parts, --force would replace the settings and guides of a whole deployment.
                for parts in ((), ("all",), ("all", "terminal-server-key")):
                    with self.subTest(parts=parts), redirect_stderr(StringIO()) as errors, \
                            self.assertRaises(SystemExit) as raised:
                        cli.main([*command, *parts, "--force"])
                    self.assertEqual(raised.exception.code, 2)
                    self.assertIn("--force replaces only what the parts named on the command line would keep",
                                  errors.getvalue())
                    self.assertIn("loaf setup config --force", errors.getvalue())
                self.assertEqual((config_dir / "config.ini").read_text(encoding="utf-8"),
                                 "[launcher]\nnamespace = prod\n")
                self.assertTrue((project / "docs/notes.txt").is_file())

                with redirect_stdout(StringIO()) as log:
                    self.assertEqual(cli.main([*command, "config", "--force", "--dry-run"]), 0)
                    self.assertIn("saving NAME.old in a private temporary directory", log.getvalue())
                    self.assertFalse(list(Path(scratch).iterdir()))
                    self.assertFalse((config_dir / "config.ini.old").exists())

                    outside = project / "outside.ini"
                    outside.write_text("keep\n", encoding="utf-8")
                    legacy = config_dir / "config.ini.old"
                    legacy.symlink_to(outside)

                    with patch("tempfile.tempdir", scratch):
                        self.assertEqual(cli.main([*command, "config", "--force"]), 0)

            previous_config, = Path(scratch).glob("loaf-config-*/config.ini.old")
            previous_models, = Path(scratch).glob("loaf-config-*/models.ini.old")
            self.assertEqual(previous_config.read_text(encoding="utf-8"), "[launcher]\nnamespace = prod\n")
            self.assertEqual(previous_models.read_text(encoding="utf-8"), "# my models\n")
            self.assertEqual(cli.config.load(config_dir), cli.config.Settings())
            # The guides were not named, so they stay.
            self.assertTrue((project / "docs/notes.txt").is_file())
            self.assertTrue(legacy.is_symlink())
            self.assertEqual(outside.read_text(encoding="utf-8"), "keep\n")
            self.assertFalse((config_dir / "models.ini.old").exists())
            self.assertIn("# ollama_mode = ", (config_dir / "config.ini").read_text(encoding="utf-8"))

    # Setup writes defaults into the chosen directory and keeps later local edits.
    def test_setup_writes_the_default_configuration_into_the_selected_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            settings = Path(directory) / "settings"
            system = Path(directory) / "etc loaf"
            project.mkdir()
            system.mkdir()
            # The model list in effect comes from the system layer when it has one.
            (system / "models.ini").write_text("[models.chat.selected]\nmodel_gguf = hf.co/system/selected:Q4_K_M\nrevision_gguf = " + "a" * 40 + "\n")
            command = ["--project-dir", str(project), "setup", "--config-dir", str(settings)]
            with (
                patch.dict(os.environ, LOAF_SYSTEM_CONFIG_DIR=str(system)),
                patch.object(setup, "bundled_release", return_value=project / "runtime"),
                # The default parts would also cache Docker and toolkit packages on the test host.
                host_actions(),
                redirect_stdout(StringIO()) as log,
                redirect_stderr(StringIO()),
            ):
                self.assertEqual(cli.main([*command, "--dry-run"]), 0)
                self.assertFalse(settings.exists())

                self.assertEqual(cli.main(command), 0)
                self.assertIn("Create the settings: [ok]\n", log.getvalue())
                self.assertTrue((settings / "config.ini").is_file())
                self.assertEqual((settings / "models.ini").read_text(), (system / "models.ini").read_text())
                self.assertFalse((project / "config").exists())

                (settings / "models.ini").write_text("# local selection\n")
                (settings / "config.ini").write_text("# local settings\n")
                self.assertEqual(cli.main(command), 0)

            self.assertEqual((settings / "models.ini").read_text(), "# local selection\n")
            self.assertEqual((settings / "config.ini").read_text(), "# local settings\n")

    # The template comments every setting and marks packaged defaults.
    def test_template_comments_every_setting_and_marks_the_default_among_alternatives(self):
        with tempfile.TemporaryDirectory() as directory:
            defaults = Path(directory)
            (defaults / "config.ini").write_text(
                "# Top comment outside sections\n[images]\n# Small recipe.\n# ollama_image = loaf-ollama-cpu\n"
                "# Default recipe.\nollama_image = loaf-ollama-cuda12\n[terminal_server]\nsecret_file = config/x.key\n"
                "apt_repository_dir =\n", encoding="utf-8")

            with patch.object(setup.assets, "config_dir", return_value=defaults):
                text = setup.config_template("# Header\n", {("terminal_server", "secret_file"): "/etc/loaf/x.key"})

        self.assertEqual(text, (
            "# Header\n[images]\n# Small recipe.\n# ollama_image = loaf-ollama-cpu\n# Default recipe.\n"
            "# Packaged default; the other ollama_image lines are alternatives:\n# ollama_image = loaf-ollama-cuda12\n"
            "[terminal_server]\n# secret_file = /etc/loaf/x.key\n# apt_repository_dir =\n"))

        # Every setting that loaf reads appears in the packaged defaults, so the template lists new ones too.
        shipped = (ROOT / "config/config.ini").read_text(encoding="utf-8")
        listed, section = set(), None

        for line in shipped.splitlines():
            if heading := cli.config.SECTION_LINE.fullmatch(line):
                section = heading["name"].strip()
            elif section and (setting := cli.config.KEY_LINE.match(line.lstrip("# "))):
                listed.add((section, setting["key"].lower()))
        known = {(section, key) for section, keys in cli.config.SECTIONS.items() for key in keys}
        # system_config belongs only in a project's config.ini, which its header explains.
        self.assertEqual(known - listed, {("launcher", "system_config")})

    # Setup refuses to write configuration through a symlinked directory.
    def test_release_setup_does_not_write_through_a_config_link(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = base / "project"
            outside = base / "outside"
            project.mkdir()
            outside.mkdir()
            (project / "config").symlink_to(outside, target_is_directory=True)

            with self.assertRaisesRegex(setup.SetupError, "local configuration directory"):
                setup.prepare_configuration(project / "config", (cli.assets.DATA_DIR / "config",))

            self.assertEqual(list(outside.iterdir()), [])
            self.assertFalse((project / "docker-project").is_symlink())

    # Cached Docker packages install from the local repository only.
    def test_prepared_docker_packages_install_with_only_the_local_source(self):
        for suite in ("trixie", "bookworm"):
            with self.subTest(suite=suite), tempfile.TemporaryDirectory(prefix="checkout with spaces ") as directory:
                project = Path(directory)
                cache = setup.data_path(project, setup.DOCKER_DEB_DIR) / f"{suite}-amd64"
                cache.mkdir(parents=True)
                (cache / "Packages").touch()

                # Check the local-only apt invocation without touching the host.
                def apt(mode, *args):
                    source = next(arg.split("=", 1)[1] for arg in args if arg.startswith("Dir::Etc::sourcelist="))
                    self.assertEqual(Path(source).read_text(encoding="utf-8"), f"deb [trusted=yes] {cache.as_uri()} ./\n")
                    self.assertIn("Dir::Etc::sourceparts=-", args)
                    if mode == "install":
                        self.assertEqual(args[-len(setup.DOCKER_PACKAGES[suite]):], setup.DOCKER_PACKAGES[suite])

                with (
                    patch.object(setup, "docker_release", return_value=suite),
                    patch.object(setup, "docker_cache", return_value=cache),
                    patch.object(setup.shutil, "which", return_value=None),
                    patch.object(setup, "installed_docker", return_value={}),
                    patch.object(setup, "download_docker_packages") as download,
                    patch.object(setup, "apt", side_effect=apt) as apt_calls,
                    redirect_stdout(StringIO()), redirect_stderr(StringIO()),
                ):
                    setup.prepare_docker(project)

                download.assert_not_called()
                self.assertEqual([call.args[0] for call in apt_calls.call_args_list], ["update", "install"])

    # Docker downloads use private apt state and verify the pinned key.
    def test_docker_downloads_use_a_private_state_and_the_pinned_repository_key(self):
        key = b"-----BEGIN PGP PUBLIC KEY BLOCK-----\nfixture\n"
        for suite in ("trixie", "bookworm"):
            with self.subTest(suite=suite), tempfile.TemporaryDirectory() as directory:
                cache = setup.data_path(Path(directory), setup.DOCKER_DEB_DIR) / f"{suite}-amd64"
                calls = []

                # Emulate apt-get and record the options it receives.
                def run(command, **kwargs):
                    options = dict(arg.split("=", 1) for arg in command if "=" in arg and "::" in arg)
                    parts = Path(options["Dir::Etc::sourceparts"])
                    docker_list = parts / "loaf-docker.list"
                    calls.append((command[-1] if command[-1] == "update" else "install", options, docker_list.is_file()
                                  and docker_list.read_text(encoding="utf-8")))
                    if command[-1] != "update":
                        self.assertEqual(command[command.index("install") + 1:],
                                         [f"{name}=5:{suite}" for name in setup.DOCKER_PACKAGES[suite]])
                        for name in setup.DOCKER_PACKAGES[suite]:
                            (Path(options["Dir::Cache::archives"]) / f"{name}_1_amd64.deb").write_bytes(b"deb")
                    return subprocess.CompletedProcess(command, 0)

                # Report a package stanza for each downloaded deb.
                def control(command, **kwargs):
                    return f"Package: {Path(command[-1]).name.split('_')[0]}\nVersion: 1\n"

                with (
                    patch.object(setup.subprocess, "run", side_effect=run),
                    patch.object(setup.subprocess, "check_output", side_effect=control),
                    patch.object(setup, "installed_docker",
                                 return_value={name: f"5:{suite}" for name in setup.DOCKER_PACKAGES[suite]}),
                    patch.object(setup, "package_architecture", return_value="amd64"),
                    patch.object(setup, "urlopen", return_value=BytesIO(key)),
                    patch.object(setup, "DOCKER_KEY_SHA256", sha256(key).hexdigest()),
                ):
                    setup.download_docker_packages(cache, suite)

                self.assertEqual([call[0] for call in calls], ["update", "install"])
                for _, options, docker_list in calls:
                    self.assertEqual(options["Dir::Cache::pkgcache"], "")
                    self.assertFalse(options["Dir::State::lists"].startswith("/var/lib/apt"))
                    if suite == "bookworm":
                        self.assertIn(f"signed-by=", docker_list)
                        self.assertIn(f"] {setup.DOCKER_REPOSITORY} bookworm stable", docker_list)
                    else:
                        self.assertFalse(docker_list)

                index = (cache / "Packages").read_text(encoding="utf-8")
                for name in setup.DOCKER_PACKAGES[suite]:
                    self.assertIn(f"Package: {name}\n", index)

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(setup.subprocess, "run") as run,
            patch.object(setup, "installed_docker", return_value={}),
            patch.object(setup, "package_architecture", return_value="amd64"),
            patch.object(setup, "urlopen", return_value=BytesIO(b"replaced key")),
            self.assertRaisesRegex(setup.SetupError, "does not match the pinned SHA-256"),
        ):
            setup.download_docker_packages(Path(directory) / "bookworm-amd64", "bookworm")

        run.assert_not_called()

    # The host's installed Docker selects the packages and versions of the cache.
    def test_docker_cache_follows_the_installed_docker(self):
        listing = "".join(f"installed {name} 5:29.1\n" for name in setup.DOCKER_CE) + "not-installed docker.io \n"
        debian = "".join(f"installed {name} 26.1\n" for name in setup.DEBIAN_DOCKER)
        for suite, output, expected in (("trixie", listing, setup.DOCKER_CE), ("trixie", debian, setup.DEBIAN_DOCKER),
                                        ("bookworm", listing, setup.DOCKER_CE), ("bookworm", debian, ()),
                                        ("trixie", "", ())):
            with self.subTest(suite=suite, output=output), patch.object(
                    setup.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, stdout=output)):
                installed = setup.installed_docker(suite)
                self.assertEqual(tuple(installed), expected)
                self.assertEqual(setup.docker_package_set(suite, installed), expected or setup.DOCKER_PACKAGES[suite])

        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "trixie-amd64"
            cache.mkdir()
            (cache / "Packages").write_text("".join(
                f"Package: {name}\nVersion: 26.1\nFilename: ./{name}.deb\n\n" for name in setup.DEBIAN_DOCKER))
            self.assertEqual(setup.cached_package_set(cache, "trixie"), setup.DEBIAN_DOCKER)
            installed = {"docker.io": "26.1"}

            with (
                patch.object(setup, "docker_release", return_value="trixie"),
                patch.object(setup, "docker_cache", return_value=cache),
                patch.object(setup.shutil, "which", return_value="/usr/sbin/dockerd"),
                patch.object(setup, "command_works", return_value=True),
                patch.object(setup, "installed_docker", side_effect=lambda _: installed),
                patch.object(setup, "download_docker_packages", side_effect=setup.SetupError("offline")) as download,
                redirect_stdout(StringIO()), redirect_stderr(StringIO()) as errors,
            ):
                setup.prepare_docker(Path(directory))
                download.assert_not_called()

                # Another installed version refreshes the cache; a disconnected host keeps the cached packages.
                installed = {"docker.io": "29.1"}
                setup.prepare_docker(Path(directory), allow_downloads=False)
                download.assert_not_called()
                setup.prepare_docker(Path(directory))
                download.assert_called_once()
                self.assertIn("offline", errors.getvalue())

    # Docker dependencies are supported on Debian 12 and 13 only.
    def test_docker_dependencies_support_debian_12_and_13_only(self):
        for release, supported in (({"ID": "debian", "VERSION_CODENAME": "bookworm"}, True),
                                   ({"ID": "debian", "VERSION_CODENAME": "trixie"}, True),
                                   ({"ID": "debian", "VERSION_CODENAME": "bullseye"}, False),
                                   ({"ID": "ubuntu", "VERSION_CODENAME": "noble"}, False)):
            with self.subTest(release=release), patch.object(setup, "freedesktop_os_release", return_value=release):
                if supported:
                    self.assertEqual(setup.docker_release(), release["VERSION_CODENAME"])
                else:
                    with self.assertRaisesRegex(setup.SetupError, "Debian 12 .bookworm. or 13 .trixie."):
                        setup.docker_release()

    # A system Python installs its matching venv package when dpkg lacks it.
    def test_apt_python_installs_matching_venv_package(self):
        python = Path("/usr/bin/python3.13")
        with (
            patch.object(setup.shutil, "which", return_value="/usr/bin/dpkg-query"),
            patch.object(setup.subprocess, "run", side_effect=[
                subprocess.CompletedProcess([], 1), subprocess.CompletedProcess([], 0),
            ]),
            patch.object(setup.subprocess, "check_output", return_value="3.13\n"),
            patch.object(setup, "apt") as apt,
        ):
            setup.ensure_venv_support(python)

        apt.assert_called_once_with("install", "python3.13-venv")

    # A pyenv Python with ensurepip never invokes APT.
    def test_pyenv_with_ensurepip_never_runs_apt(self):
        with (
            patch.object(setup.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run,
            patch.object(setup, "apt") as apt,
        ):
            setup.ensure_venv_support(Path("/home/test/.pyenv/versions/3.12.7/bin/python"))

        self.assertEqual(run.call_count, 1)
        apt.assert_not_called()

    # A broken pyenv Python fails instead of installing an unrelated package.
    def test_broken_pyenv_does_not_install_an_unrelated_system_package(self):
        with (
            patch.object(setup.shutil, "which", return_value="/usr/bin/dpkg-query"),
            patch.object(setup.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)),
            patch.object(setup, "apt") as apt,
        ):
            with self.assertRaisesRegex(setup.SetupError, "ensurepip"):
                setup.ensure_venv_support(Path("/home/test/.pyenv/versions/3.12.7/bin/python"))

        apt.assert_not_called()

    # Toolkit selection keeps only cached packages matching installed versions.
    def test_toolkit_backup_matches_installed_versions(self):
        packages = {name: ("1.20.1-1", "amd64") for name in setup.TOOLKIT_PACKAGES}
        expected = [(name, *metadata) for name, metadata in packages.items()]
        newer = [(name, "1.20.2-1", "amd64") for name in packages]
        candidates = [(key, Path("_".join(key) + ".deb")) for key in [*expected, *newer]]

        with (
            patch.object(setup.shutil, "which", return_value="/usr/bin/dpkg-deb"),
            patch.object(setup, "installed_toolkit", return_value=packages),
            patch.object(setup, "deb_packages", return_value=candidates),
        ):
            self.assertEqual(setup.toolkit_files(Path("/project")), [path for _, path in candidates[:4]])

    # Cached toolkit packages install with package sources disabled.
    def test_setup_installs_cached_debs_with_package_sources_disabled(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            cache = setup.data_path(project, setup.TOOLKIT_DIR)
            cache.mkdir(parents=True)
            packages = [cache / f"{name}_1.20.1-1_amd64.deb" for name in setup.TOOLKIT_PACKAGES]
            for package in packages:
                package.write_bytes(b"fixture installer")

            # Assert the local-only install invocation.
            def install(mode, recommends, source_option, source, parts_option, parts, *files):
                self.assertEqual((mode, recommends), ("install", "--no-install-recommends"))
                self.assertEqual((source_option, parts_option), ("-o", "-o"))
                source_path = Path(source.removeprefix("Dir::Etc::sourcelist="))
                self.assertEqual(source_path.read_bytes(), b"")
                self.assertEqual(parts, f"Dir::Etc::sourceparts={source_path.parent}")
                self.assertEqual(files, tuple(str(path) for path in packages))

            with (
                patch.object(setup, "installed_toolkit", return_value={}),
                patch.object(setup, "staged_toolkit", return_value=packages) as staged,
                patch.object(setup, "toolkit_files", return_value=packages),
                patch.object(setup, "apt", side_effect=install) as apt,
                redirect_stdout(StringIO()), redirect_stderr(StringIO()),
            ):
                setup.install_toolkit(project)

            self.assertEqual(staged.call_args.args[0][0], cache)
            apt.assert_called_once()
            self.assertEqual(sorted(cache.iterdir()), sorted(packages))

    # Missing toolkit packages are downloaded once and reused on retry.
    def test_setup_downloads_missing_debs_and_reuses_them_on_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            cache = setup.data_path(project, setup.TOOLKIT_DIR)
            version, arch = "1.20.1-1", "amd64"
            installed = dict.fromkeys(setup.TOOLKIT_PACKAGES, (version, arch))
            names = {name: f"{name}_{version}_{arch}.deb" for name in installed}

            # Yield only the debs that exist in the given directories.
            def deb_packages(directories):
                for folder in directories:
                    for name, filename in names.items():
                        if (path := folder / filename).is_file():
                            yield (name, version, arch), path

            # Emulate apt-get download into the requested directory.
            def download(command, *, cwd, check):
                self.assertTrue(check)
                self.assertEqual(command, ["apt-get", "download", *(f"{name}:{arch}={version}" for name in names)])
                for filename in names.values():
                    (cwd / filename).write_bytes(b"downloaded installer")

            with (
                patch.object(setup, "APT_CACHE", project / "apt-cache"),
                patch.object(setup.shutil, "which", return_value="/usr/bin/tool"),
                patch.object(setup, "installed_toolkit", return_value=installed),
                patch.object(setup, "deb_packages", side_effect=deb_packages),
                patch.object(setup.subprocess, "run", side_effect=download) as run,
                redirect_stdout(StringIO()),
            ):
                setup.install_toolkit(project)
                setup.install_toolkit(project)

            run.assert_called_once()
            self.assertEqual({path.name for path in cache.iterdir()}, set(names.values()))

    # The editable install uses only the wheel cache and skips a current install.
    def test_editable_install_uses_only_the_wheel_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            python = setup.venv_python(project / ".venv")
            package = project / setup.PYTHON_PACKAGE_DIR
            package.mkdir()
            (package / "pyproject.toml").touch()
            wheels = setup.data_path(project, setup.PYTHON_WHEEL_DIR)
            entry = python.with_name("loaf")
            entry.parent.mkdir(parents=True)
            entry.touch(mode=0o755)
            (project / ".venv/pyvenv.cfg").touch()

            with (
                patch.object(setup, "interpreter_works", return_value=True),
                patch.object(setup, "command_works", return_value=True),
                patch.object(setup.subprocess, "run", return_value=subprocess.CompletedProcess(
                    [], 0, stdout="successful pip install log\n",
                )) as run,
                redirect_stdout(StringIO()) as output,
                redirect_stderr(StringIO()) as status,
            ):
                setup.install_editable(project)
                command = run.call_args.args[0]
                setup.install_editable(project)
                run.assert_called_once()

            self.assertEqual(command[-6:], ["install", "--no-index", "--find-links", str(wheels), "-e", str(package)])
            self.assertNotIn("--no-deps", command)
            self.assertIn("already installed", status.getvalue())
            self.assertNotIn("successful pip install log", output.getvalue() + status.getvalue())

            with patch.object(setup, "interpreter_works", return_value=False), \
                    self.assertRaisesRegex(setup.SetupError, "Create it first with loaf setup venv"):
                setup.install_editable(project)

    # A failed pip install shows the captured log and leaves no success marker.
    def test_failed_pip_install_displays_the_captured_log(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            package = project / setup.PYTHON_PACKAGE_DIR
            package.mkdir()
            (package / "pyproject.toml").touch()
            with (
                patch.object(setup, "interpreter_works", return_value=True),
                patch.object(setup, "command_works", return_value=True),
                patch.object(setup.subprocess, "run", return_value=subprocess.CompletedProcess(
                    ["pip"], 7, stdout="specific pip failure\n",
                )),
                redirect_stderr(StringIO()) as errors,
            ):
                with self.assertRaisesRegex(setup.SetupError, "Refresh the cache with loaf setup wheels"):
                    setup.install_editable(project)

            self.assertIn("specific pip failure", errors.getvalue())
            self.assertFalse((project / ".venv/.loaf-editable").exists())

    # The venv part caches Debian venv packages for later offline repair.
    def test_venv_part_keeps_the_debian_venv_packages_for_offline_setup(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "deb/python"
            names = ("python3.13-venv", "python3-pip-whl", "python3-setuptools-whl")
            installed = "".join(f"{name}\t1.0\tamd64\tinstalled\n" for name in names)
            calls = []

            # Emulate dpkg-query and apt-get download.
            def run(command, **kwargs):
                calls.append(command)
                if command[:2] == ["dpkg-query", "-W"]:
                    return subprocess.CompletedProcess(command, 0, stdout=installed)
                if command[:2] == ["apt-get", "download"]:
                    for name in names:
                        (cache / f"{name}_1.0_amd64.deb").touch()
                return subprocess.CompletedProcess(command, 0)

            # Yield package metadata and paths from cached debs.
            def packages(directories, wanted):
                for directory in directories:
                    for path in sorted(directory.glob("*.deb")):
                        yield tuple(path.stem.split("_")), path

            with (
                patch.object(setup, "debian_python", return_value=True),
                patch.object(setup, "venv_packages", return_value=names),
                patch.object(setup.shutil, "which", return_value="/usr/bin/dpkg-deb"),
                patch.object(setup, "deb_packages", side_effect=packages),
                patch.object(setup, "APT_CACHE", Path(directory) / "apt"),
                patch.object(setup.subprocess, "run", side_effect=run),
                redirect_stdout(StringIO()) as output,
            ):
                setup.cache_venv_packages(Path("/usr/bin/python3"), cache)

                self.assertEqual(calls[-1][:2], ["apt-get", "download"])
                self.assertEqual(calls[-1][2:], [f"{name}:amd64=1.0" for name in names])
                calls.clear()
                setup.cache_venv_packages(Path("/usr/bin/python3"), cache)
                self.assertEqual(len(calls), 1)
            self.assertIn(f"Python venv packages ready in {cache}", output.getvalue())

            # A host without the packages installs them from the cache, with the package sources disabled.
            with (
                patch.object(setup.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)),
                patch.object(setup, "debian_python", return_value=True),
                patch.object(setup, "venv_packages", return_value=names),
                patch.object(setup, "deb_packages", side_effect=packages),
                patch.object(setup, "install_local_debs") as local, patch.object(setup, "apt") as apt,
                redirect_stderr(StringIO()),
            ):
                setup.ensure_venv_support(Path("/usr/bin/python3"), cache)

            local.assert_called_once_with([cache / f"{name}_1.0_amd64.deb" for name in names])
            apt.assert_not_called()

    # Only an install retries resolution with downloads.
    def test_only_install_retries_wheel_resolution_with_downloads(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            package = project / setup.PYTHON_PACKAGE_DIR
            package.mkdir()
            (package / "pyproject.toml").touch()
            wheel_dir = setup.data_path(project, setup.PYTHON_WHEEL_DIR)
            wheel_dir.mkdir(parents=True)

            # Build a backend wheel offline first, then the launcher wheel.
            def run_wheel(command, **kwargs):
                stage = Path(command[command.index("--wheel-dir") + 1])
                backend = stage / "backend-1-py3-none-any.whl"
                if command[-1] == "backend>=1":
                    if "--no-index" in command:
                        return subprocess.CompletedProcess(command, 1, stdout="Missing build backend")
                    backend.write_bytes(b"build wheel")
                else:
                    self.assertTrue(backend.is_file())
                    (stage / "launcher-1-py3-none-any.whl").write_bytes(b"new launcher wheel")
                return subprocess.CompletedProcess(command, 0, stdout="successful pip build log\n")

            with (
                patch.object(setup.subprocess, "check_output", return_value=b'[["backend>=1"], "3.13"]'),
                patch.object(setup.subprocess, "run", side_effect=run_wheel) as run,
                redirect_stderr(StringIO()) as status,
            ):
                with self.assertRaisesRegex(setup.SetupError, "Missing build backend"):
                    setup.prepare_python_wheels(project, Path(sys.executable))

                run.assert_called_once()
                self.assertIn("--no-index", run.call_args.args[0])
                self.assertFalse(list(wheel_dir.iterdir()))

                run.reset_mock()
                self.assertEqual(setup.prepare_python_wheels(project, Path(sys.executable), allow_downloads=True), wheel_dir)

            self.assertEqual(["--no-index" in call.args[0] for call in run.call_args_list], [True, False, True])
            self.assertIn("Fetch missing Python requirements", status.getvalue())
            self.assertNotIn("Missing build backend", status.getvalue())
            self.assertNotIn("successful pip build log", status.getvalue())

            self.assertEqual(sorted(path.name for path in wheel_dir.iterdir()), [
                setup.WHEEL_CACHE_RECORD, "backend-1-py3-none-any.whl", "launcher-1-py3-none-any.whl",
            ])

    # Current wheels are reused and rebuilt after source changes or damage.
    def test_reuses_current_wheels_and_refreshes_after_changes_or_damage(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            package = project / setup.PYTHON_PACKAGE_DIR
            package.mkdir()
            metadata = package / "pyproject.toml"
            metadata.touch()
            wheels = setup.data_path(project, setup.PYTHON_WHEEL_DIR)
            module = package / "launcher.py"
            module.write_text("before", encoding="utf-8")
            wheel = wheels / "launcher-1-py3-none-any.whl"

            # Build the wheel from the current module bytes.
            def build(command, **kwargs):
                target = Path(command[command.index("--wheel-dir") + 1])
                (target / wheel.name).write_bytes(module.read_bytes())
                return subprocess.CompletedProcess(command, 0, stdout="build log")

            with (
                patch.object(setup.subprocess, "check_output", return_value=b'[[], "3.13"]'),
                patch.object(setup.subprocess, "run", side_effect=build) as run,
                redirect_stderr(StringIO()) as status,
            ):
                setup.prepare_python_wheels(project, Path(sys.executable), allow_downloads=True)

                tests = package / "tests"
                tests.mkdir()
                (tests / "test_launcher.py").touch()
                deb_cache = setup.data_path(project, setup.TOOLKIT_DIR)
                deb_cache.mkdir(parents=True)
                (deb_cache / "nvidia-container-toolkit_example.deb").touch()
                setup.prepare_python_wheels(project, Path(sys.executable))

                run.assert_called_once()

                module.write_text("after!", encoding="utf-8")
                setup.prepare_python_wheels(project, Path(sys.executable))
                self.assertEqual(wheel.read_bytes(), b"after!")

                wheel.write_bytes(b"broken")
                setup.prepare_python_wheels(project, Path(sys.executable))
                self.assertEqual(run.call_count, 3)
                self.assertEqual(wheel.read_bytes(), b"after!")

            self.assertIn("Reuse the cached Python wheels", status.getvalue())

    # A failed rebuild restores the previous virtualenv.
    def test_unsuccessful_rebuild_restores_previous_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            environment = project / ".venv"
            environment.mkdir()
            config = environment / "pyvenv.cfg"
            config.write_text("command = /usr/bin/python3 -m venv /previous/.venv\n", encoding="utf-8")

            with (
                patch.object(setup, "interpreter_works", return_value=False),
                patch.object(setup, "ensure_venv_support"),
                patch.object(setup.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "venv")),
            ):
                with self.assertRaises(subprocess.CalledProcessError):
                    setup.install_venv(project)

            self.assertIn("/previous/.venv", config.read_text(encoding="utf-8"))
            self.assertEqual(list(project.iterdir()), [environment])

    # A Python 3.10 activate script still reveals a relocated environment.
    def test_python_310_activation_script_detects_relocation_without_command_metadata(self):
        with tempfile.TemporaryDirectory(prefix="checkout with spaces ") as directory:
            environment = Path(directory).resolve() / ".venv"
            (environment / "bin").mkdir(parents=True)
            (environment / "pyvenv.cfg").write_text("version = 3.10.12\n", encoding="utf-8")
            activate = environment / "bin/activate"
            previous = environment.parent / "previous checkout" / ".venv"
            activate.write_text(f'VIRTUAL_ENV="{previous.as_posix()}"\n', encoding="utf-8")

            self.assertTrue(setup.environment_relocated(environment))

            activate.write_text(f'VIRTUAL_ENV="{environment.as_posix()}"\n', encoding="utf-8")
            self.assertFalse(setup.environment_relocated(environment))

    # A virtualenv whose recorded base home is missing needs repair.
    def test_venv_with_an_unavailable_base_home_needs_repair(self):
        with tempfile.TemporaryDirectory() as directory:
            environment = Path(directory).resolve() / ".venv"
            base = getattr(sys, "_base_executable", sys.executable)
            subprocess.run([base, "-m", "venv", "--without-pip", str(environment)], check=True)
            python = setup.venv_python(environment)
            self.assertTrue(setup.interpreter_works(python, environment))
            config = environment / "pyvenv.cfg"
            lines = config.read_text(encoding="utf-8").splitlines()
            missing = environment.parent / "missing Python home"
            config.write_text("\n".join(
                f"home = {missing}" if line.startswith("home = ") else line for line in lines
            ) + "\n", encoding="utf-8")

            self.assertFalse(setup.interpreter_works(python, environment))


# One status line per setup part, with child output kept in a private log (OUT-1, OUT-2, OUT-3, OUT-4).
class StatusLineTests(StockDefaultsTestCase):
    """Setup parts behind one status line each, with the output of loaf and its child processes in a log."""

    # A StringIO that pretends to be an interactive terminal.
    class Terminal(StringIO):
        def isatty(self):
            return True

    # Run a child process that writes to both streams, as setup parts do.
    def child(self, text):
        subprocess.run([sys.executable, "-c", f"import sys; print({text!r}); print('child error', file=sys.stderr)"],
                       check=True)

    # Only notes follow a status line; all other output goes to the private log.
    def test_output_goes_to_the_log_and_only_notes_follow_the_status_line(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "logs/setup.log"

            # A part that writes to both streams and returns a note.
            def work():
                self.child("child output")
                print("Progress for the log", file=sys.stderr)
                print("Created the key.")
                print("Note: Restart serving to use it.")

            # A part that reports itself unavailable so the runner may skip it.
            def unavailable():
                raise setup.PartUnavailable("The service is disabled.")

            with redirect_stdout(StringIO()) as output, redirect_stderr(StringIO()) as errors, \
                    statusline.Steps(log) as runner:
                self.assertEqual(runner.run("Create the key", work), "ok")
                self.assertEqual(runner.run("Create the other key", unavailable,
                                            skip=lambda exc: isinstance(exc, setup.PartUnavailable)), "skip")
                self.assertEqual(runner.run("Keep the third key", lambda: "kept"), "kept")

            self.assertEqual(output.getvalue(), "Create the key: [ok]\n  Note: Restart serving to use it.\n"
                                                "Create the other key: [skip]\nKeep the third key: [kept]\n")
            self.assertEqual(errors.getvalue(), "")

            text = log.read_text()
            for line in ("== Create the key", "child output", "child error", "Progress for the log",
                         "Created the key.", "== Create the other key", "Skip: The service is disabled."):
                self.assertIn(line, text)
            self.assertEqual(log.stat().st_mode & 0o777, 0o600)

    # A failed step shows its output and the log path on stderr.
    def test_a_failed_step_shows_its_output_and_the_log(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "setup.log"

            # A part that prints progress, then fails.
            def broken():
                self.child("the reason")
                print("Created a part.")
                raise setup.SetupError("broken")

            with redirect_stdout(self.Terminal()) as output, redirect_stderr(StringIO()) as errors, \
                    patch.dict(os.environ, {"NO_COLOR": "1"}), statusline.Steps(log) as runner:
                with self.assertRaisesRegex(setup.SetupError, "broken"):
                    # A step that skip does not accept fails, like a named part.
                    runner.run("Build it", broken, skip=lambda exc: isinstance(exc, setup.PartUnavailable))
                with self.assertRaises(FileNotFoundError):
                    runner.run("Read it", lambda: Path(folder, "absent").read_text())

            self.assertEqual(output.getvalue(), "Build it: [working]\r\x1b[KBuild it: [fail]\n  Created a part.\n"
                                                "Read it: [working]\r\x1b[KRead it: [error]\n")
            self.assertIn("  | the reason\n", errors.getvalue())
            self.assertIn(f"Full output: {log}\n", errors.getvalue())

    # Paths under the working directory are shortened without touching lookalikes.
    def test_paths_below_the_working_directory_are_shown_relative_to_it(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            with patch.object(statusline.os, "getcwd", return_value=str(base)):
                self.assertEqual(statusline.shorten(f"Created {base}/config/login.env and {base}x/other."),
                                 f"Created config/login.env and {base}x/other.")

                # Only whole paths change, never a path that merely contains the directory's name.
                self.assertEqual(statusline.shorten(f"/mnt{base}/file {base}"), f"/mnt{base}/file {base}")

    # Verbose mode streams output and writes no log.
    def test_verbose_shows_the_output_and_writes_no_log(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "setup.log"
            with redirect_stdout(self.Terminal()) as output, patch.dict(os.environ, {"NO_COLOR": "1"}), \
                    statusline.Steps(log, verbose=True) as runner:
                runner.run("Create the key", lambda: print("Created the key."))

            self.assertEqual(output.getvalue(), "Create the key: [working]\nCreated the key.\nCreate the key: [ok]\n")
            self.assertFalse(log.exists())
            self.assertIsNone(runner.path)

    # A long step shows a rough bar and ETA, then learns its duration for the next run.
    def test_a_long_step_shows_an_estimate_and_learns_its_duration(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "setup.log"
            statusline.save_timings(statusline.Steps(log).timings_path, {"Build it": 20.0})
            steps = statusline.Steps(log)
            self.assertEqual(steps.timings["Build it"], 20.0)

            read_fd, write_fd = os.pipe()
            stream = os.fdopen(write_fd, "w")
            try:
                timer = statusline._Timer("Build it", stream, 20.0)
                timer.started = 100.0
                with patch.object(statusline, "monotonic", return_value=110.0):
                    timer.draw()
                os.close(timer.descriptor)
                text = os.read(read_fd, 4096).decode()
            finally:
                os.close(read_fd)
                stream.close()
            self.assertIn("[#####-----] 50% ETA 0:10", text)

            with redirect_stdout(StringIO()), statusline.Steps(log) as runner:
                self.assertEqual(runner.run("Build it", lambda: None), "ok")
            self.assertGreater(statusline.Steps(log).timings["Build it"], 0)

    # A download or build shows its latest progress behind [working], cleaned of terminal control and bars.
    def test_a_step_with_progress_shows_its_latest_output_line(self):
        redraw = ("\x1b[?2026h\x1b[?25l\x1b[1Gpulling manifest \x1b[K\npulling 65b8fcd92af6:  45% "
                  "▕████      ▏ 2.1 GB/4.7 GB  50 MB/s  52s\x1b[K\x1b[?25h\x1b[?2026l\x1b[?2")
        self.assertEqual(statusline.progress(redraw), "45% 2.1GB/4.7GB 50MB/s 52s")
        # BuildKit's output shows how many build steps finished, not the output lines of a command within a step.
        build = statusline.BuildSteps()
        for line in ("#5 [open-webui 1/4] FROM ghcr.io/open-webui/open-webui", "#5 CACHED", "#6 [mcpo stage-2 2/6] COPY",
                     "#7 [open-webui 2/4] COPY start-webui.py /usr/local/lib/loaf/", "#7 DONE 0.1s", "#9 DONE 0.2s",
                     "#8 [open-webui 3/4] RUN apt-get update", "#8 1.25 Get:1 http://deb", "#6 ERROR: failed"):
            build.feed(line)
        self.assertEqual(statusline.progress("#8 1.25 Get:1 http://deb\n", build), "2/10 steps done")
        self.assertIsNone(statusline.progress("#8 1.25 Get:1 http://deb\n"))
        self.assertIsNone(statusline.progress("#1 [internal] load build definition\n", statusline.BuildSteps()))
        # A step that two images share appears once; the other image's steps finish with its export.
        for line in ("#10 [web-copy 1/4] FROM ghcr.io/open-webui/open-webui", "#10 CACHED",
                     "#11 [web-copy] exporting to image", "#11 DONE 0.3s"):
            build.feed(line)
        self.assertEqual(build.describe(), "6/14 steps done")
        self.assertEqual(statusline.progress("done\x07\x1b]0;title\x07\n"), "done")

        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "download.log"
            log.write_bytes(b"== earlier step\nold output\n== Download\n" + redraw.encode())
            read_fd, write_fd = os.pipe()
            stream = os.fdopen(write_fd, "w")
            try:
                timer = statusline._Timer("Download it", stream, None, (log, len(b"== earlier step\nold output\n")))
                timer.started = 100.0
                with patch.object(statusline, "monotonic", return_value=112.0), \
                        patch.object(statusline.os, "get_terminal_size", return_value=os.terminal_size((50, 24))):
                    timer.draw()
                # Nothing new since the step started keeps the previous progress.
                log.write_bytes(b"")
                timer.source = (log, 0)
                with patch.object(statusline, "monotonic", return_value=113.0):
                    timer.draw()
                os.close(timer.descriptor)
                text = os.read(read_fd, 4096).decode()
            finally:
                os.close(read_fd)
                stream.close()
            first, second = text.split("\r\x1b[K")[1:]
            self.assertEqual(first, "Download it: [working 0:12] 45% 2.1GB/4.7GB 50MB…")
            self.assertTrue(second.startswith("Download it: [working 0:13] 45% 2.1GB"))

    # A description longer than the terminal is cut, so the redrawn line never wraps and the bar stays visible.
    def test_a_long_status_line_fits_the_terminal(self):
        read_fd, write_fd = os.pipe()
        stream = os.fdopen(write_fd, "w")
        try:
            description = "Start Ollama and Open WebUI with internet access and wait up to 300s for readiness"
            timer = statusline._Timer(description, stream, 60.0)
            timer.started = 100.0
            for columns in (100, 60, 20):
                with patch.object(statusline, "monotonic", return_value=106.0), \
                        patch.object(statusline.os, "get_terminal_size", return_value=os.terminal_size((columns, 24))):
                    timer.draw()
            os.close(timer.descriptor)
            lines = os.read(read_fd, 4096).decode().split("\r\x1b[K")[1:]
        finally:
            os.close(read_fd)
            stream.close()
        self.assertEqual([len(line) <= columns - 1 for line, columns in zip(lines, (100, 60, 20))], [True] * 3)
        self.assertTrue(lines[0].endswith(": [#---------] 10% ETA 0:54"), lines[0])
        self.assertTrue(lines[1].startswith("Start Ollama and Open"), lines[1])
        self.assertIn("…: [#---------] 10% ETA 0:54", lines[1])

    # The build step count reads only the log's new output each second, also a line that was still being written.
    def test_the_build_step_count_follows_the_log(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "build.log"
            log.write_bytes(b"== earlier step\n#1 [old 1/1] RUN true\n#1 DONE 0.1s\n")
            start = log.stat().st_size
            timer = statusline._Timer("Build it", StringIO(), None, (log, start))
            with log.open("ab") as output:
                output.write(b"#1 [web 1/2] FROM base\n#1 CACHED\n#2 [web 2/2] RUN make\n#2 DO")
            self.assertEqual(timer.latest(), "1/2 steps done")
            with log.open("ab") as output:
                output.write(b"NE 3.0s\n#3 [web] exporting to image\n")
            self.assertEqual(timer.latest(), "2/2 steps done")

    # An unwritable log location falls back to a private temporary file.
    def test_an_unwritable_log_location_falls_back_to_a_private_temporary_file(self):
        with tempfile.TemporaryDirectory() as folder:
            blocked = Path(folder) / "file"
            blocked.write_text("")
            with redirect_stdout(StringIO()), statusline.Steps(blocked / "setup.log") as runner:
                runner.run("Create the key", lambda: print("Created the key."))

            self.addCleanup(runner.path.unlink)
            self.assertNotEqual(runner.path.parent, blocked)
            self.assertIn("Created the key.", runner.path.read_text())


# Building the test APT repository from the terminal image.
class TestRepositoryTests(StockDefaultsTestCase):
    # The repository holds the packages and replaces only its own directory.
    def test_create_file_repository_holds_the_packages_and_replaces_only_its_own_directory(self):
        calls = []

        # Emulate docker: inspect images and fill the mounted repository.
        def docker(command, **kwargs):
            calls.append(command)
            if command[1:3] == ["image", "inspect"]:
                return subprocess.CompletedProcess(command, 1 if "missing" in command[-1] else 0)
            mount = command[command.index("--mount") + 1]
            _, source, _ = next(reader([mount]))
            repository = Path(source.removeprefix("source="))
            self.assertEqual(command[command.index("--user") + 1], "0:0")
            self.assertNotIn("--network", command)
            self.assertEqual(command[-len(setup.TEST_REPOSITORY_PACKAGES):], list(setup.TEST_REPOSITORY_PACKAGES))
            (repository / "vim_9.1_amd64.deb").write_bytes(b"package")
            (repository / "fzf_0.60_amd64.deb").write_bytes(b"package")
            (repository / "Packages.xz").write_bytes(b"index")
            return subprocess.CompletedProcess(command, 0)

        with tempfile.TemporaryDirectory(prefix="loaf repository ") as folder:
            project = Path(folder)
            settings = project / "settings/config.ini"
            settings.parent.mkdir()
            settings.write_text("[terminal_server]\nnetwork = isolated\n")
            original = settings.read_bytes()
            scratch = project / "tmp"
            scratch.mkdir()
            command = ["setup", "apt-repository", "--project-dir", folder,
                       "--config-dir", str(settings.parent)]

            with (
                patch.object(setup.subprocess, "run", side_effect=docker),
                patch("tempfile.tempdir", str(scratch)),
                redirect_stdout(StringIO()) as output, redirect_stderr(StringIO()) as progress,
            ):
                self.assertEqual(cli.main([*command, "--dry-run"]), 0)
                self.assertFalse(list(scratch.iterdir()))
                self.assertFalse(calls)
                self.assertEqual(cli.main(command), 0)

                # Each setup replaces the log of the previous one.
                first_log = setup.data_path(project, cli.SETUP_LOG).read_text(encoding="utf-8")
                repository = setup.data_path(project, setup.TEST_REPOSITORY_DIR)
                selected = project / "with, comma" / "test repository"
                self.assertEqual(cli.main([*command, "--repository-dir", str(selected)]), 0)
                self.assertEqual(cli.main([*command, "--repository-dir", str(selected)]), 0)

            self.assertEqual(len(calls), 4)
            self.assertEqual(settings.read_bytes(), original)
            self.assertTrue((selected / "Packages.xz").is_file())
            self.assertEqual(sorted(path.name for path in repository.iterdir()),
                             ["Packages.xz", setup.TEST_REPOSITORY_SOURCE, "fzf_0.60_amd64.deb",
                              setup.TEST_REPOSITORY_LIST, "vim_9.1_amd64.deb"])
            self.assertEqual((repository / setup.TEST_REPOSITORY_LIST).read_text().split(),
                             ["dnsutils", "vim", "fzf", "python3-venv", "python3-setuptools", "python3-pip"])
            self.assertEqual((repository / setup.TEST_REPOSITORY_SOURCE).read_text(),
                             "deb [trusted=yes] file:/run/loaf-apt/repository ./\n")
            # The progress goes to the setup log; the results follow the part's status line.
            self.assertIn("Download dnsutils vim fzf python3-venv python3-setuptools python3-pip and the dependencies "
                          "that loaf/open-terminal:latest lacks", first_log)
            self.assertEqual(progress.getvalue(), "")
            self.assertIn("Build the test APT repository: [ok]\n", output.getvalue())
            self.assertIn(f"Build the test APT repository: [ok]\n  Note: To use it, see {setup.TEST_REPOSITORY_GUIDE}.\n",
                          output.getvalue())
            self.assertIn(f"Created {repository}: 2 packages, 14 B.", first_log)
            # A second run keeps the repository: [kept] says that it was not downloaded again.
            self.assertIn("Build the test APT repository: [kept]\n", output.getvalue())
            self.assertEqual(list(scratch.iterdir()), [])
            self.assertEqual(sorted(path.name for path in repository.parent.iterdir()), [repository.name])

            with patch.object(setup.subprocess, "run", side_effect=docker), self.assertRaisesRegex(
                setup.PartUnavailable, "terminal image loaf/missing:latest is missing",
            ):
                setup.create_test_repository("loaf/missing:latest", directory=repository, force=True)

            (repository / setup.TEST_REPOSITORY_LIST).unlink()
            calls.clear()
            with patch.object(setup.subprocess, "run", side_effect=docker), self.assertRaisesRegex(
                setup.SetupError, "is not a loaf test repository",
            ):
                setup.create_test_repository("loaf/open-terminal:latest", directory=repository)
            self.assertEqual(calls, [])

    # The repository script downloads every requested package.
    def test_repository_script_downloads_every_requested_package(self):
        # --reinstall also downloads a requested package that the terminal image already has.
        self.assertIn('install -y --download-only --reinstall "$@"', setup.TEST_REPOSITORY_SCRIPT)
        subprocess.run(["sh", "-n", "-c", setup.TEST_REPOSITORY_SCRIPT], check=True)


# CFG-5: the secrets folder is owner-only in a project and shared with the group in the system deployment.
class SecretsDirectoryTests(unittest.TestCase):
    def test_a_project_folder_is_owner_only_and_an_existing_folder_keeps_its_mode(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            old = os.umask(0o022)
            try:
                made = setup.make_secrets_directory(root / "config/secrets")
                self.assertEqual((made.stat().st_mode & 0o7777, (root / "config").stat().st_mode & 0o7777),
                                 (0o700, 0o755))
                key = root / "config/secrets/terminal-server.secret"
                setup.ensure_terminal_key(key)
                self.assertEqual(key.stat().st_mode & 0o777, 0o600)
                # A folder that exists is not changed, nor is the directory that holds a custom key.
                (root / "own").mkdir()
                setup.make_secrets_directory(root / "own")
                setup.make_secrets_directory(root)
                self.assertEqual((root / "own").stat().st_mode & 0o7777, 0o755)
                self.assertEqual(root.stat().st_mode & 0o7777, 0o700)
            finally:
                os.umask(old)

    def test_the_system_folder_is_setgid_for_the_group(self):
        with tempfile.TemporaryDirectory() as folder:
            group = grp.getgrgid(os.getgid()).gr_name
            etc = Path(folder) / "etc"
            etc.mkdir(mode=0o750)
            made = setup.make_secrets_directory(etc / "secrets", group)
            self.assertEqual((made.stat().st_mode & 0o7777, made.stat().st_gid), (0o2770, os.getgid()))
            # Every secret below it is group-readable only.
            insight_file = made / "insight-openlit.secret"
            with redirect_stdout(StringIO()):
                setup.ensure_insight_secrets(insight_file, "A=1\n", "OpenLIT", group=group)
            self.assertEqual((insight_file.stat().st_mode & 0o777, insight_file.stat().st_gid), (0o640, os.getgid()))
