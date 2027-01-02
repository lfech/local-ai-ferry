# test_launcher.py - Offline regression tests for parsing and mode transitions.
# Use stdlib unittest and mocks for Docker; only lock/CLI checks spawn real Python.
# Temporary directories isolate every fixture from the user's lists and volumes.

from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import shlex
import shutil
import unittest
from unittest.mock import patch

from loaf import cli, config, models, transfer, websearch
from tests import DATA, ROOT, StockDefaultsTestCase, git_fixture_environment

PINNED = '[models.chat.example]\nmodel_gguf = hf.co/owner/example:Q4_K_M\nrevision_gguf = ' + 'a' * 40 + '\n'


# --- Ordering, failure boundaries and explicit Compose arguments ---
# Plan construction for mode transitions, ordering and failure boundaries (SYS-4, LCH-3, LCH-4, LCH-6, SRV-1, SRV-2, SRV-3, IMG-1, IMG-2, OLL-3).
class PlanTests(unittest.TestCase):
    models = [models.ChatModel('one', 'one:latest'), models.ChatModel('two', 'two:latest')]

    # Download starts only the downloader to export Modelfiles, after stopping the other services.

    # Offline has no download, export or build step.

    # Online switches to the connected pair without downloading models.

    # The plans only serve: loaf import replays no Modelfiles itself, 'loaf run offline' does.
    def test_no_plan_starts_ollama_alone_to_import_modelfiles(self):
        with self.assertRaises(TypeError):
            cli.plan('offline', import_definitions=True)
        for steps in (cli.plan('offline', wait_timeout=123), cli.plan('online')):
            startup = steps[1].arguments
            self.assertIn('open-webui', ' '.join(startup))
            self.assertEqual(startup[startup.index('--pull')+1], 'never')

    # Build and upgrade build each image once without switching mode.

    # Invalid modes, timeouts and empty model lists fail early.

    # Stop selects one serving profile and can keep the terminal server.

    # Restart stops the profile and starts it like run.

    # Compose paths are absolute and do not depend on the shell's cwd.
    def test_compose_paths_are_absolute_and_not_dependent_on_shell_cwd(self):
        # Spaces catch accidental shell splitting; absolute paths catch cwd leaks.
        with tempfile.TemporaryDirectory(prefix='project with spaces ') as folder:
            compose = cli.Compose(Path(folder))
            command = compose.command(cli.plan('offline')[0])

            self.assertEqual(command[command.index('--project-directory')+1], str(Path(folder).resolve()))
            self.assertEqual(command[command.index('--file')+1], str(cli.assets.DATA_DIR / 'compose.yml'))
            self.assertEqual(command[command.index('--project-name')+1], 'loaf')

    # Subprocesses receive an argument list and never a shell string.

    # A failed command points at Docker access when the daemon is unreachable.
    def test_failed_compose_command_points_to_docker_access_if_the_daemon_is_unreachable(self):
        compose = cli.Compose()
        step = cli.Step(('offline',), ('stop', 'ollama-offline'))
        failure = subprocess.CalledProcessError(1, 'docker')

        for status, hint in ((1, True), (0, False)):
            daemon = subprocess.CompletedProcess('docker version', status, '', '')
            with self.subTest(status=status), patch('loaf.cli.subprocess.run', side_effect=[failure, daemon]) as run, \
                    redirect_stderr(io.StringIO()) as stderr, self.assertRaises(subprocess.CalledProcessError):
                compose.execute(step)
            self.assertEqual('docs/loaf/debian.md' in stderr.getvalue(), hint)
            self.assertEqual(run.call_args.args[0][:2], ['docker', 'version'])

    # A failed command prevents all later commands.

    # A failed build does not reach the stop/up boundary.

    # A failed export does not attempt the next model.

    # A dry run neither runs Docker nor creates the lock.
    def test_dry_run_does_not_run_docker_or_create_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder)

            with patch('loaf.cli.subprocess.run') as mocked, redirect_stdout(io.StringIO()) as output:
                cli.execute_plan(cli.Compose(), cli.plan('offline'), lock=lock, dry_run=True)

            mocked.assert_not_called()
            self.assertEqual(list(lock.iterdir()), [])
            self.assertIn('Start offline Ollama and Open WebUI', output.getvalue())
            self.assertNotIn('+ ', output.getvalue())

    # A busy project lock prevents every Docker step.
    def test_busy_project_lock_prevents_every_docker_step(self):
        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder)
            compose = cli.Compose()

            with cli.project_lock(lock), patch.object(compose, 'execute') as mocked:
                with self.assertRaises(cli.AlreadyRunningError):
                    cli.execute_plan(compose, cli.plan('offline'), lock=lock)

                mocked.assert_not_called()

    # An interruption stops steps and releases the lock.
    def test_interruption_stops_steps_and_releases_lock(self):
        # Reacquisition after KeyboardInterrupt checks the context manager's finally.
        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder)
            compose = cli.Compose()

            with patch.object(compose, 'execute', side_effect=KeyboardInterrupt) as mocked:
                with self.assertRaises(KeyboardInterrupt):
                    cli.execute_plan(compose, cli.plan('offline'), lock=lock)

                self.assertEqual(mocked.call_count,1)
            with cli.project_lock(lock):
                pass


# --- Copyable commands are shell-specific; execution still uses argument lists ---
# Copyable commands are shell-specific; execution still uses argument lists (LCH-5).
class CommandDisplayTests(unittest.TestCase):
    # PowerShell quotes apostrophes and literal special characters.
    def test_powershell_quotes_apostrophes_and_literal_special_characters(self):
        # Patch sys.platform, not os.name: Path must retain the real host's flavor.
        arguments = ['python', "C:/O'Brien/cli.py", 'export', '$literal;still-an-argument']

        with patch('loaf.cli.sys.platform','win32'):
            displayed = cli.display_command(arguments)

        self.assertEqual(displayed, "& 'python' 'C:/O''Brien/cli.py' 'export' '$literal;still-an-argument'")

    # POSIX display round-trips through shell splitting.
    def test_posix_display_round_trips_arguments(self):
        arguments = ['python3', '/folder with spaces/cli.py', 'export', "O'Brien"]

        with patch('loaf.cli.sys.platform','linux'):
            self.assertEqual(shlex.split(cli.display_command(arguments)),arguments)

    # Follow-up commands use the active virtualenv when there is one.
    def test_follow_up_commands_use_the_active_virtualenv(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder).resolve()
            entry = project / "data/.venv/bin/loaf"
            entry.parent.mkdir(parents=True)
            entry.touch(mode=0o700)
            short_form = shlex.join([sys.executable, "-m", "loaf", "run", "offline"])
            long_form = shlex.join([sys.executable, "-m", "loaf", "--project-dir", str(project), "run", "offline"])

            with (patch("loaf.cli.sys.platform", "linux"), patch("loaf.cli.assets.debian_package", return_value=False),
                  patch.dict("os.environ", {"VIRTUAL_ENV": ""})):
                with patch.object(Path, "cwd", return_value=project):
                    self.assertEqual(cli.next_command(project, None, None, "run", "offline"), short_form)

                    (project / "loaf").symlink_to("data/.venv/bin/loaf")
                    self.assertEqual(cli.next_command(project, None, None, "run", "offline"), short_form)

                    # The Debian package would select the system deployment without the project.
                    with patch("loaf.cli.assets.debian_package", return_value=True):
                        self.assertIn(f"--project-dir {project} run", cli.next_command(project, None, None, "run"))

                # From another folder, a command needs the project.
                self.assertEqual(cli.next_command(project, None, None, "run", "offline"), long_form)
                (project / "python-package").mkdir()
                (project / "python-package/pyproject.toml").touch()
                self.assertEqual(cli.next_command(project, None, None, "run", "offline"),
                                 f"{entry} --project-dir {project} run offline")
                with patch.dict("os.environ", {"VIRTUAL_ENV": sys.prefix}):
                    self.assertEqual(cli.next_command(project, None, None, "run", "offline"),
                                     f"loaf --project-dir {project} run offline")
                with patch.object(Path, "cwd", return_value=project):
                    self.assertEqual(cli.next_command(project, None, None, "run", "offline"), "data/.venv/bin/loaf run offline")


    # Without --project-dir, the current folder comes first, then the project of the activated virtualenv.
    def test_default_project_is_the_current_folder_then_the_active_virtualenvs_project(self):
        with tempfile.TemporaryDirectory() as folder:
            project, elsewhere = Path(folder).resolve() / "project", Path(folder).resolve() / "elsewhere"
            (project / "data/.venv").mkdir(parents=True)
            elsewhere.mkdir()
            with (patch.object(Path, "cwd", return_value=elsewhere), patch("loaf.cli.sys.prefix", str(project / "data/.venv")),
                  patch("loaf.cli.sys.platform", "linux"), patch("loaf.cli.assets.debian_package", return_value=False)):
                with patch.dict("os.environ", {"VIRTUAL_ENV": str(project / "data/.venv")}):
                    # A virtualenv outside a project selects nothing.
                    self.assertEqual(cli.default_project(), elsewhere)
                    (project / "config").mkdir()
                    (project / "config/luntu.ini").touch()
                    self.assertEqual(cli.default_project(), project)
                    with patch("loaf.cli.sys.prefix", str(project / "env")), patch.dict("os.environ", {"VIRTUAL_ENV": str(project / "env")}):
                        self.assertEqual(cli.default_project(), project)
                    self.assertEqual(cli.next_command(project, None, None, "run"), "loaf run")
                    self.assertEqual(cli.next_command(elsewhere, None, None, "run"),
                                     f"loaf --project-dir {elsewhere} run")
                    # Setup makes the current folder a project; import adopts the export folder that it runs in.
                    self.assertEqual(cli.default_project("setup"), elsewhere)
                    self.assertEqual(cli.default_project("import"), project)
                    with patch("loaf.cli.transfer.is_bundle", return_value=True):
                        self.assertEqual(cli.default_project("import"), elsewhere)
                with patch.dict("os.environ", {"VIRTUAL_ENV": ""}):
                    self.assertEqual(cli.default_project(), elsewhere)
                # A project in the current folder comes before the virtualenv's.
                (elsewhere / "config").mkdir()
                (elsewhere / "config/luntu.ini").touch()
                with patch.dict("os.environ", {"VIRTUAL_ENV": str(project / "data/.venv")}):
                    self.assertEqual(cli.default_project(), elsewhere)
                    self.assertEqual(cli.next_command(elsewhere, None, None, "run"), "loaf run")


# --- Real OS locking: contention, exceptions and a separate interpreter ---
# Real OS locking: contention, exceptions and a separate interpreter (LCH-1).
class LockTests(unittest.TestCase):
    # Overlapping launches are rejected and the lock is reusable afterwards.
    def test_overlapping_launches_are_rejected_and_release_allows_reuse(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)

            with cli.project_lock(path):
                with self.assertRaises(cli.AlreadyRunningError):
                    with cli.project_lock(path):
                        self.fail('Second lock acquired')
            with cli.project_lock(path):
                pass

    # An exception releases the lock.
    def test_exception_releases_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)

            with self.assertRaises(RuntimeError):
                with cli.project_lock(path):
                    raise RuntimeError('test failure')
            with cli.project_lock(path):
                pass

    # The lock is enforced between processes, not only in memory.
    def test_lock_is_enforced_between_processes(self):
        # Exit 9 is a test sentinel for AlreadyRunningError, not a launcher exit
        # contract. A child process proves the lock is more than in-memory state.
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            code = 'from pathlib import Path; from loaf import cli; import sys;\ntry:\n with cli.project_lock(Path(sys.argv[1])): pass\nexcept cli.AlreadyRunningError: sys.exit(9)\n'

            with cli.project_lock(path):
                child = subprocess.run([sys.executable, '-c', code, str(path)], cwd=ROOT, capture_output=True)

                self.assertEqual(child.returncode, 9, child.stderr.decode())


# --- Public help and CLI diagnostics ---
# Public help and CLI diagnostics (LCH-7, DOC-1).
class HelpTests(unittest.TestCase):
    # Read one help screen and prove it does not load config or run Docker.
    def read_help(self, *arguments):
        with (
            redirect_stdout(io.StringIO()) as output,
            patch("loaf.cli.config.load") as load,
            patch("loaf.cli.subprocess.run") as run,
            self.assertRaises(SystemExit) as raised,
        ):
            cli.main(arguments)

        self.assertEqual(raised.exception.code, 0)
        load.assert_not_called()
        run.assert_not_called()
        return output.getvalue()

    # The help word is the same as --help, alone and with a command.
    def test_help_word_matches_the_help_option(self):
        self.assertEqual(self.read_help("help"), self.read_help("--help"))
        self.assertEqual(self.read_help("help", "model", "import"), self.read_help("model", "import", "--help"))
        self.assertEqual(self.read_help("help", "backup"), self.read_help("backup", "--help"))

    # Top-level help lists commands before global options.
    def test_top_level_lists_commands_before_global_options(self):
        output = self.read_help("--help")

        self.assertTrue(output.startswith("usage: loaf [GLOBAL OPTIONS] COMMAND [OPTIONS]"))
        commands, global_options = output.split("\nGlobal options:\n", 1)
        self.assertEqual(
            [line.split()[0] for line in commands.split("\nCommands\n", 1)[1].splitlines() if line.strip()],
            list(cli.COMMAND_HELP),
        )
        for flag in ("-h, --help", "--project-dir PATH", "-v, --verbose"):
            self.assertIn(flag, global_options)
        for flag in ("--cpu", "--archive", "--wait-timeout", "--namespace"):
            self.assertNotIn(flag, output)

    # Each command has help before project validation.
    def test_each_command_has_help_before_project_validation(self):
        for command in cli.COMMAND_HELP:
            with self.subTest(command=command):
                output = self.read_help("--project-dir", "status", command, "-h")
                self.assertTrue(output.startswith(f"usage: loaf {command} "))
                self.assertIn("\nGlobal options:\n", output)

    # Command help shows the relevant flags and aliases.
    def test_command_help_shows_relevant_flags_and_aliases(self):
        flags = {
            "install": ("--force", "--archive PATH", "docker", "test-packages", "apt-repository"),
            "clean": ("--full", "--dry-run", "--force"),
            "setup": ("--repository-dir DIR",),
            "run": ("--cpu", "--wait-timeout SECONDS"),
            "export": ("--verify", "--no-terminal-server", "--yes", "--archive PATH"),
            "import": ("--yes", "--archive PATH", "--delete"),
            "model import": ("--as NAME", "--models-file PATH"),
            "stop": ("--no-remove-containers",),
            "test": ("--config-dir PATH", "--badges", "--check-deps", "--dry-run", "--full", "--max-runtime DURATION",
                     "--max-total-runtime DURATION", "last|failed|PART|GROUP|TEST"),
        }

        for command, expected in flags.items():
            with self.subTest(command=command):
                output = self.read_help(*command.split(), "--help")
                options = output.split("\nGlobal options:\n", 1)[0]
                for flag in expected:
                    self.assertIn(flag, output if not flag.startswith("-") else options)
                for flag in ("--cpu", "--full", "--verify", "--no-terminal-server", "--yes", "--badges",
                     "--check-deps"):
                    self.assertEqual(flag in options, flag in expected, flag)

    # The backup and restore aliases name themselves in their help and share the export/import options.
    def test_transfer_aliases_run_and_document_the_same_commands(self):
        for alias, canonical in (("backup", "export"), ("restore", "import")):
            with self.subTest(alias=alias):
                output = self.read_help(alias, "--help")
                self.assertTrue(output.startswith(f"usage: loaf {alias} [OPTIONS] [TYPE ...]"))
                self.assertEqual(cli.TRANSFER_ALIASES[alias], canonical)
                self.assertIn(f"Alias: loaf {alias}", output)

    # Help lists arguments, then command options, then global options.
    def test_help_lists_arguments_then_command_options_then_global_options(self):
        run = self.read_help("run", "--help")

        self.assertLess(run.index("Start Luntu, where the deployment is operated"), run.index("\nOptions:\n"))
        self.assertLess(run.index("\nOptions:\n"), run.index("\nGlobal options:\n"))
        # The help wraps to the terminal width, so check the last option rather than its last line.
        global_options = run.split("\nGlobal options:\n", 1)[1]
        self.assertTrue([line for line in global_options.splitlines() if line.startswith("  -")][-1]
                        .startswith("  --allow-root"))

        research = self.read_help("research", "--help")
        self.assertLess(research.index("\nCommands\n"), research.index("\nGlobal options:\n"))
        # A subcommand that needs an operand still shows its help without one.

        export = self.read_help("research", "export", "--help")
        self.assertLess(export.index("CHECKPOINT is a checkpoint folder"), export.index("\nOptions:\n"))

    # Integration help lists names and each integration has its own flags.
    def test_integration_help_lists_names_and_each_integration_has_its_own_flags(self):
        output = self.read_help("integration", "--help")

        for integration in cli.INTEGRATION_HELP:
            with self.subTest(integration=integration):
                self.assertIn(f"\n  {integration}", output)
                self.assertTrue(self.read_help("integration", integration, "--help").startswith(
                    f"usage: loaf integration {integration} ",
                ))

        systemd = self.read_help("integration", "systemd", "--help")
        self.assertIn("--namespace NAME", systemd)
        self.assertNotIn("--models-file", systemd)

        continuation = self.read_help("integration", "continue", "--help")
        self.assertIn("--models-file PATH", continuation)
        self.assertNotIn("--namespace", continuation)
        self.assertNotIn("\nOptions:\n", self.read_help("integration", "tether", "--help"))


# CLI behavior against a minimal project directory (LCH-2, LCH-4, LCH-5, LCH-7, OUT-4, SRV-2, SRV-3, CFG-4, GEN-4, OLL-3).
class CliTests(StockDefaultsTestCase):
    # Give each test its own project directory with a settings file.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-cli-test-")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        # setup's settings make a directory a project.
        (self.project / "config").mkdir(exist_ok=True)
        (self.project / "config/luntu.ini").touch()
        (self.project / "config/cli.ini").write_text("[launcher]\nnamespace = fixture\n", encoding="utf-8")
        stored = patch("loaf.cli.luntu.stored_settings", return_value=None)
        stored.start()
        self.addCleanup(stored.stop)

    # Invoke the CLI against this test's project.
    def invoke(self, *arguments):
        return cli.main(["--project-dir", str(self.project), *arguments])

    # Create the files a source checkout needs for packaging.
    def make_source_directory(self):
        (self.project / "scripts").mkdir()
        (self.project / cli.PACKAGE_SCRIPT).touch()
        package = self.project / "python-package"
        package.mkdir()
        (package / "pyproject.toml").touch()
        for name in ("luntu.ini", "models.ini", "mcpo.json"):
            (self.project / "config" / name).touch()
        (self.project / "config/cli.ini").write_text("[launcher]\nnamespace = fixture\n", encoding="utf-8")

    # Package binary previews and builds the selected source directory.
    def test_package_binary_previews_and_builds_the_selected_source_directory(self):
        self.make_source_directory()
        script = self.project / "scripts/build-release.sh"

        with patch("loaf.cli.subprocess.run") as run, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("package", "binary", "--dry-run"), 0)
            run.assert_not_called()
            self.assertIn(str(self.project / "data/dist/loaf"), output.getvalue())
            self.assertFalse((self.project / "data/dist").exists())

            run.return_value.returncode = 0
            self.assertEqual(self.invoke("package", "binary"), 0)

        self.assertEqual(run.call_args.args[0], ["bash", str(script), "--binary-only", str(self.project / "data/dist")])
        self.assertEqual(run.call_args.kwargs["cwd"], self.project)
        self.assertEqual(run.call_args.kwargs["env"]["LOAF_BUILD_PYTHON"], sys.executable)

    # Package reset previews without building and resets the version counter.
    def test_package_reset_previews_without_building_and_resets_the_checkout_counter(self):
        self.make_source_directory()
        (self.project / cli.PACKAGE_SCRIPT).write_bytes((ROOT / cli.PACKAGE_SCRIPT).read_bytes())
        counter = self.project / "data/package-version-counter"
        counter.parent.mkdir()
        counter.write_text("19\n", encoding="ascii")

        with patch("loaf.cli.subprocess.run") as run, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("package", "--reset-version-counter", "--dry-run"), 0)
            run.assert_not_called()

        self.assertIn("The next local build will use build number 1.", output.getvalue())
        self.assertEqual(counter.read_text(encoding="ascii"), "19\n")

        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.invoke("package", "binary", "--reset-version-counter")

        result = subprocess.run([
            sys.executable, "-m", "loaf", "--project-dir", str(self.project), "package", "--reset-version-counter",
        ], capture_output=True, text=True, timeout=30)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Package version counter reset.", result.stdout)
        self.assertFalse(counter.exists())
        self.assertFalse((self.project / "data/dist").exists())

    # Package passes the full-license option to the combined build.
    def test_package_passes_full_license_option_to_the_combined_build(self):
        self.make_source_directory()

        with (
            patch("loaf.cli.subprocess.run") as run,
            patch("loaf.cli.shutil.which", return_value="/usr/bin/dpkg-deb"),
        ):
            run.return_value.returncode = 0
            self.assertEqual(self.invoke("package", "binary", "debian", "--full-licenses"), 0)

        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][-3:], ["--packages", str(self.project / "data/dist"), "--full-licenses"])

    # Package debian builds the package and its executable.
    def test_package_debian_builds_the_package_and_its_executable_from_the_working_files(self):
        self.make_source_directory()
        script = self.project / "scripts/build-release.sh"

        with (
            patch("loaf.cli.subprocess.run") as run,
            patch("loaf.cli.shutil.which", return_value="/usr/bin/dpkg-deb"), redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(self.invoke("package", "debian", "--dry-run"), 0)
            run.assert_not_called()
            self.assertIn(f"Debian package in {self.project / 'data/dist'}", output.getvalue())

            run.return_value.returncode = 0
            self.assertEqual(self.invoke("package", "debian"), 0)

        self.assertEqual(run.call_args.args[0], ["bash", str(script), "--debian-only", str(self.project / "data/dist")])
        self.assertEqual(run.call_args.kwargs["cwd"], self.project)
        self.assertEqual(run.call_args.kwargs["env"]["LOAF_BUILD_PYTHON"], sys.executable)

    # Package debian requires dpkg-deb before building.
    def test_package_debian_requires_dpkg_deb_before_building(self):
        self.make_source_directory()

        with (
            patch("loaf.cli.subprocess.run") as run,
            patch("loaf.cli.shutil.which", return_value=None), redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(self.invoke("package", "debian"), 1)

        run.assert_not_called()
        self.assertIn("requires dpkg-deb", errors.getvalue())

    # Package accepts the default and an explicit settings directory.
    def test_package_accepts_default_and_explicit_settings_directories(self):
        self.make_source_directory()
        for target, options, directory in (
            ("debian", (), "config"),
            ("binary", ("--default-config-dir", "custom settings"), "custom settings"),
        ):
            with self.subTest(target=target, directory=directory):
                settings = self.project / directory
                settings.mkdir(exist_ok=True)
                for name in ("luntu.ini", "cli.ini", "models.ini", "mcpo.json"):
                    (settings / name).touch()

                with (
                    patch("loaf.cli.subprocess.run") as run,
                    patch("loaf.cli.shutil.which", return_value="/usr/bin/dpkg-deb"),
                    redirect_stdout(io.StringIO()) as output,
                ):
                    self.assertEqual(self.invoke("package", target, *options, "--dry-run"), 0)
                    self.assertIn(str(settings), output.getvalue())
                    run.assert_not_called()
                    run.return_value.returncode = 0
                    self.assertEqual(self.invoke("package", target, *options), 0)

                expected = f"--default-config-dir={settings}" if options else str(self.project / "data/dist")
                self.assertEqual(run.call_args.args[0][-1], expected)

    # Package embeds the working config/ defaults, including uncommitted edits.
    def test_package_embeds_the_working_defaults_including_local_edits(self):
        if not shutil.which("git"):
            self.skipTest("Git is required.")
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "config").mkdir()
            for name in ("luntu.ini", "cli.ini", "models.ini", "mcpo.json"):
                (project / "config" / name).write_text(f"committed {name}\n", encoding="utf-8")
            git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-C", folder]
            for arguments in (("init", "-q"), ("add", "config"), ("commit", "-qm", "defaults")):
                subprocess.run([*git, *arguments], check=True, env={**os.environ, **git_fixture_environment()})
            (project / "config/luntu.ini").write_text("local experiment\n", encoding="utf-8")

            with tempfile.TemporaryDirectory() as staging:
                directory, label = cli.package_defaults(project, None, Path(staging))

                self.assertEqual(directory, (project / "config").resolve())
                self.assertEqual((directory / "luntu.ini").read_text(encoding="utf-8"), "local experiment\n")
                self.assertEqual(label, str((project / "config").resolve()))
                self.assertEqual(cli.package_defaults(project, Path("config"), Path(staging)),
                                 ((project / "config").resolve(), str((project / "config").resolve())))

    # Package defaults to both targets and propagates failure.
    def test_package_defaults_to_both_targets_and_propagates_failure(self):
        self.make_source_directory()

        with (patch("loaf.cli.subprocess.run") as run,
              patch("loaf.cli.shutil.which", return_value="/usr/bin/dpkg-deb"),
              redirect_stdout(io.StringIO()) as output):
            self.assertEqual(self.invoke("package", "--dry-run"), 0)
            lines = output.getvalue().splitlines()
            self.assertIn("standalone executable", lines[0])
            self.assertIn("Debian package", lines[1])

            run.return_value.returncode = 3
            self.assertEqual(self.invoke("package"), 3)

        run.assert_called_once()

    # The live command trace requires verbose.

    # Attach previews the matching services without running Compose.

    # run without a profile is run offline.

    # Stopping one profile keeps the terminal server while the other serves.

    # Restart without a profile restarts the one that serves.

    # Restart keeps the CPU inference that serves.

    # Restart and stop ask Docker under the project lock.

    # An unreachable Docker daemon is reported as such.

    # The CPU override sets the environment that restart reads.

    # Serving state reads the running services and their CPU environment.

    # Download names the namespace only when the settings select another.

    # Download suggests offline with the project path and version.

    # A missing Docker executable is reported without a traceback.

    # An interrupted CLI returns 130.

    # A signal exit is normalized to one.

    # A negative or non-numeric wait timeout is rejected before Docker.
    def test_negative_wait_timeout_is_rejected_before_docker(self):
        for value in ('-1', 'soon'):
            with self.subTest(value=value), patch('loaf.cli.execute_plan') as mocked, \
                    redirect_stderr(io.StringIO()) as errors:
                with self.assertRaises(SystemExit) as raised:
                    self.invoke('run', 'offline', '--wait-timeout', value)
                self.assertEqual(raised.exception.code,2)
                self.assertIn('expected 0 to wait without a limit', errors.getvalue())
                mocked.assert_not_called()

    # A zero wait timeout waits without a limit.

    # An invalid model file is rejected before Docker.
    def test_invalid_file_is_rejected_before_docker(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'invalid.ini'
            path.write_text('[models.chat.bad]\nmodel_gguf = hf.co/../invalid:Q4\nrevision_gguf = ' + 'a' * 40 + '\n')

            with patch('loaf.cli.models_command') as mocked, redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    self.invoke('download', '--models-file', str(path))

            self.assertEqual(exc.exception.code, 2)
            mocked.assert_not_called()

    # Offline with an outbound terminal network notes the access.

    # Compose reads the project .env file only when enabled.
    def test_compose_reads_the_project_env_file_only_when_enabled(self):
        (self.project / '.env').write_text('OLLAMA_IMAGE=other\n', encoding='utf-8')
        settings = self.project / 'config/luntu.ini'

        for content, ignored in (('', True), ('[launcher]\ndocker_env_enable = true\n', False)):
            settings.write_text(content, encoding='utf-8')

            with self.subTest(ignored=ignored), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(self.invoke('-vv', 'run', 'offline', '--dry-run'), 0)

                command = cli.Compose(self.project, settings=cli.config.load(self.project / 'config')).command(cli.STOP_ALL)
                self.assertEqual(f'--env-file {os.devnull}' in output.getvalue(), ignored)
                self.assertEqual(command[6:8] == ['--env-file', os.devnull], ignored)

                # status lists the .env among the settings files only when Compose reads it.
                output.truncate(0)
                with patch.object(cli.readiness, 'check', return_value=True), patch.object(cli.Compose, 'execute'):
                    self.assertEqual(self.invoke('status'), 0)
                settings_line, = [line for line in output.getvalue().splitlines() if line.startswith('Settings    ')]
                self.assertEqual(str(self.project / '.env') in settings_line, not ignored)

    # Offline does not require a model list.

    # Web search starts with serving and can be omitted.

    # Stop keeps the shared web search while the other profile serves.

    # Stop removes containers by default and allows keeping them.
    def test_stop_removes_containers_by_default_and_allows_keeping_them(self):
        for flags, removes in (([], True), (["--no-remove-containers"], False)):
            with self.subTest(flags=flags), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.main(["stop", "--dry-run", "--project-dir", str(ROOT), *flags]), 0)
                self.assertIn("Stop and remove all deployment services" if removes else "Stop all deployment services",
                              output.getvalue())
                self.assertNotIn("Remove stopped deployment containers", output.getvalue())

        step = cli.plan("stop", terminal_server=True)[-1]

        self.assertIn("terminal", step.profiles)
        self.assertEqual(step.arguments, ("down",))

        # -n and --remove-containers are gone: removal is the default and -n means dry run elsewhere.
        for flag in ("-n", "--remove-containers"):
            with self.subTest(flag=flag), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cli.main(["stop", "--dry-run", "--project-dir", str(ROOT), flag])

    # CPU serving uses the override only when requested.

    # Misplaced arguments and options name the supported commands.

    # The CPU option is rejected when creating a backup.
    def test_cpu_option_is_rejected_when_creating_a_backup(self):
        with redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit) as raised:
            self.invoke("export", "--cpu")

        self.assertEqual(raised.exception.code, 2)
        self.assertIn("--cpu is only supported", errors.getvalue())

    # --no-terminal-server only applies when creating a backup.
    def test_no_terminal_server_only_applies_when_creating_a_backup(self):
        for arguments in (("import",), ("export", "--verify")):
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()) as errors:
                with self.assertRaises(SystemExit) as raised:
                    self.invoke(*arguments, "--no-terminal-server")
                self.assertEqual(raised.exception.code, 2)
                self.assertIn("--no-terminal-server is only supported when creating an export", errors.getvalue())

    # A restore dry run reports a missing backup like a real run.
    def test_restore_dry_run_reports_a_missing_backup_like_a_real_run(self):
        with tempfile.TemporaryDirectory() as folder:
            child = subprocess.run([
                sys.executable, '-m', 'loaf', '--project-dir', str(self.project), 'import', 'models',
                '--backup-dir', 'archives', '--dry-run',
            ], cwd=folder, capture_output=True, text=True)

        self.assertEqual(child.returncode, 1, child.stdout)
        self.assertIn(f'No export found in {Path(folder).resolve() / "archives"}', child.stderr)
        self.assertNotIn('+ ', child.stdout)

    # Online rejects previous download options before Docker.
    def test_online_rejects_previous_download_options_before_docker(self):
        for options in (['--build'], ['--models-file', 'models.txt']):
            with self.subTest(options=options), patch('loaf.cli.execute_plan') as execute, redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
                self.invoke('run', 'online', *options)
            self.assertEqual(raised.exception.code, 2)
            execute.assert_not_called()

    # A Docker failure is a clean nonzero exit.

    # Help and dry run work from another directory.
    def test_help_and_dry_run_work_from_another_directory(self):
        (self.project / "config").mkdir(exist_ok=True)
        (self.project / "config/models.ini").write_text(
            "[models.chat.default]\nmodel_gguf = hf.co/example/default:Q4_K_M\nrevision_gguf = " + "a" * 40 + "\n",
            encoding="utf-8")

        with tempfile.TemporaryDirectory() as folder:
            child = subprocess.run([
                sys.executable, '-m', 'loaf', '--project-dir', str(self.project), 'download', '--dry-run',
            ], cwd=folder, capture_output=True, text=True)

        self.assertEqual(child.returncode, 0, child.stderr)
        self.assertIn('hf.co/example/default:Q4_K_M', child.stdout)


if __name__ == '__main__':
    unittest.main()
