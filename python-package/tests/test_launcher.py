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

from loaf import cli, config, transfer, websearch
from tests import DATA, ROOT, StockDefaultsTestCase, git_fixture_environment


# --- Model-list grammar and Windows-compatible text encodings ---
# Model list parsing and the encodings editors produce.
class ModelListTests(unittest.TestCase):
    # Parse one in-memory model list through a temporary file.
    def read(self, data, filename="models.ini"):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / filename
            path.write_bytes(data)
            return cli.read_models(path)

    # A plain text model list is refused with a pointer to the INI format.
    def test_plain_text_lists_are_rejected(self):
        with self.assertRaisesRegex(cli.ModelFileError, "use a model INI"):
            self.read(b"hf.co/test/chat\n", "models.txt")

    # A list with no models fails.
    def test_empty_file_fails(self):
        with self.assertRaisesRegex(cli.ModelFileError, 'no models selected'):
            self.read(b'# only a comment\n\n')

    # Bytes that are not UTF-8 fail instead of being guessed.
    def test_non_utf8_file_fails(self):
        with self.assertRaises(cli.ModelFileError):
            self.read(b'\xff\xfe')

    # A missing model file names the read failure.
    def test_missing_file_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(cli.ModelFileError, 'Cannot read'):
                cli.read_models(Path(folder) / 'missing.ini')

    # The default list accepts a UTF-8 BOM and CRLF line endings.
    def test_ini_default_accepts_utf8_bom_and_crlf(self):
        data = b"\xef\xbb\xbf# Windows editor\r\n[models.default]\r\nmodel_gguf = hf.co/test/default:Q4_K_M\r\n"

        self.assertEqual(self.read(data, "models.ini"), [cli.Model("hf.co/test/default:Q4_K_M")])

    # Named models replace the default and the first occurrence wins.
    def test_named_models_replace_default_and_keep_first_occurrence(self):
        data = (
            b"[models.default]\nmodel_gguf = hf.co/test/default\n"
            b"[models.chat]\nmodel_gguf = hf.co/test/chat\n"
            b"[models.coder-2.5]\nmodel_gguf = hf.co/test/coder:coder-q4_k_m.gguf\n"
            b"[models.chat-copy]\nmodel_gguf = hf.co/test/chat\n"
        )

        self.assertEqual(self.read(data, "models.ini"), [cli.Model("hf.co/test/chat"), cli.Model("hf.co/test/coder:coder-q4_k_m.gguf")])

    # Invalid entries are reported with a message that names the problem.
    def test_invalid_ini_entries_are_reported(self):
        for data, message in (
            (b"# no entries\n", "no models selected"),
            (b"[DEFAULT]\nmodel_gguf = hf.co/test/implicit\n[models.chat]\n", r"use \[models\.default\]"),
            (b"[model.chat]\nmodel_gguf = hf.co/test/chat\n", "invalid section"),
            (b"[models.chat]\nref = hf.co/test/chat\n", "unknown key ref"),
            (b"[models.chat]\nmodel_gguf = https://hf.co/test/chat\n", r"\[models.chat\]: invalid model specifier"),
            (b"[models.chat]\nmodel_gguf = hf.co/test/chat\nmodel_gguf = hf.co/test/again\n", "already exists"),
        ):
            with self.subTest(data=data), self.assertRaisesRegex(cli.ModelFileError, message):
                self.read(data, "models.ini")

    # Every shipped model list parses.
    def test_all_supplied_lists_parse(self):
        lists = [DATA / 'config/models.ini', *ROOT.glob('docs/examples/models/*.ini')]

        for path in lists:
            with self.subTest(path=path):
                self.assertTrue(cli.read_models(path))

    # An alias downloads under its source name and is then renamed.
    def test_alias_is_exported_under_its_ollama_name(self):
        source = "hf.co/test/chat:Q4_K_M"
        model, = self.read(f"[models.chat]\nmodel_gguf = {source}\nname = Friendly-Chat\n".encode())
        self.assertEqual(model.name, "Friendly-Chat:latest")
        # Only the display name stays visible after download.

        self.assertEqual([step.arguments[-4:] for step in cli.plan("download", [model])[2:]], [
            ("ollama-download", "ollama", "pull", source),
            ("ollama", "cp", source, model.name),
            ("ollama-download", "ollama", "rm", source),
        ])
        self.assertEqual([step.arguments[-2:] for step in cli.plan("download", [model], export_definitions=True)[2:]],
                         [("export-modelfiles", model.name)])

    # A source also selected unnamed keeps its long name.
    def test_a_source_also_selected_unnamed_keeps_its_long_name(self):
        source = "hf.co/test/chat:Q4_K_M"
        models = [cli.Model(source), cli.Model(source, "Friendly-Chat:latest")]
        steps = cli.plan("download", models)

        self.assertFalse(any("rm" in step.arguments for step in steps))
        self.assertEqual([step.arguments[-4:] for step in steps[2:]], [
            ("ollama-download", "ollama", "pull", source), ("ollama", "cp", source, "Friendly-Chat:latest"),
        ])

        exported = [step.arguments[-4:] for step in cli.plan("download", models, export_definitions=True)[2:]]
        self.assertEqual(exported, [
            ("-T", "ollama-download", "export-modelfiles", source), ("ollama", "cp", source, "Friendly-Chat:latest"),
            ("-T", "ollama-download", "export-modelfiles", "Friendly-Chat:latest"),
        ])

    # Alias collisions are rejected case-insensitively.
    def test_alias_collision_is_rejected_case_insensitively(self):
        with self.assertRaisesRegex(cli.ModelFileError, "duplicate model name"):
            self.read(b"[models.a]\nmodel_gguf = hf.co/test/a\nname = Chat\n"
                      b"[models.b]\nmodel_gguf = hf.co/test/b\nname = chat:latest\n")

# --- Ordering, failure boundaries and explicit Compose arguments ---
# Plan construction for mode transitions, ordering and failure boundaries.
class PlanTests(unittest.TestCase):
    models = ['hf.co/a/one:Q4_K_M', 'hf.co/b/two:Q8_0']

    # Download stops both serving profiles, then pulls in file order.
    def test_download_stops_both_serving_profiles_then_pulls_in_file_order(self):
        steps = cli.plan('download', [cli.Model(model) for model in self.models])

        self.assertEqual(steps[0].arguments,
                         ('stop', 'ollama-connected', 'open-webui-online', 'ollama-offline', 'open-webui'))
        self.assertEqual(steps[1].profiles, ('download',))
        self.assertEqual(steps[1].arguments[-1], 'ollama-download')
        self.assertEqual([s.arguments[-1] for s in steps[2:]], self.models)
        self.assertTrue(all(s.arguments[3:5] == ('ollama', 'pull') for s in steps[2:]))

    # Export only exports the selected models, without pulls or builds.
    def test_export_only_exports_selected_models_without_pulls_or_builds(self):
        steps = cli.plan('download', [cli.Model(model) for model in self.models], export_definitions=True)

        self.assertTrue(all(s.arguments[0] != 'build' for s in steps))
        self.assertEqual([s.arguments[3:] for s in steps[2:]], [('export-modelfiles', m) for m in self.models])

    # Offline has no download, export or build step.
    def test_offline_has_no_download_export_or_build_step(self):
        steps = cli.plan('offline')

        self.assertEqual(len(steps), 3)
        self.assertEqual(steps[0].arguments, ('stop', 'ollama-download', 'ollama-connected', 'open-webui-online'))
        self.assertEqual(steps[1].arguments[-2:], ('ollama-offline', 'open-webui'))
        self.assertIn('--no-build', steps[1].arguments)
        self.assertEqual(steps[1].arguments[steps[1].arguments.index('--pull')+1], 'never')
        self.assertTrue(all(s.arguments[0] not in ('build', 'pull', 'exec') for s in steps[:-1]))
        # The last step applies loaf's settings to the running WebUI, which Compose may have kept unchanged.
        self.assertEqual(steps[-1].arguments, ('exec', '-T', 'open-webui', 'python3', '-c', cli.WEBUI_SYNC))

    # Online switches to the connected pair without downloading models.
    def test_online_switches_to_the_connected_pair_without_downloading_models(self):
        steps = cli.plan('online')

        self.assertEqual(steps[0].arguments, ('stop', 'ollama-download', 'ollama-offline', 'open-webui'))
        self.assertEqual(steps[1].profiles, ('online',))
        self.assertEqual(steps[1].arguments[-2:], ('ollama-connected', 'open-webui-online'))
        self.assertEqual([step.arguments[0] for step in steps], ['stop', 'up', 'exec'])
        # No separate config call: the first command loads every profile, so Compose rejects a broken
        # configuration before it stops anything.
        self.assertTrue(set(cli.PROFILES) <= set(steps[0].profiles))
        self.assertEqual(steps[-1].arguments, ('exec', '-T', 'open-webui-online', 'python3', '-c', cli.WEBUI_SYNC))

    # Import restarts the backend with a health wait and leaves WebUI stopped.
    def test_import_restarts_backend_with_health_wait_and_leaves_webui_stopped(self):
        # Import must rerun the existing startup wrapper, not `up` an already
        # healthy backend unchanged or accidentally start WebUI through its profile.
        steps = cli.plan('offline', wait_timeout=123, import_definitions=True)
        self.assertEqual(steps[0], cli.Step(cli.PROFILES, ('stop',)))
        startup = steps[1].arguments

        self.assertEqual(startup[-1], 'ollama-offline')
        self.assertNotIn('open-webui', startup)
        self.assertIn('--no-build', startup)
        self.assertEqual(startup[startup.index('--pull')+1], 'never')
        self.assertIn('--wait', startup)
        self.assertEqual(startup[startup.index('--wait-timeout')+1], '123')
        self.assertTrue(all(s.arguments[0] not in ('build', 'pull', 'exec') for s in steps))

    # Build and upgrade build each image once without switching mode.
    def test_build_and_upgrade_build_each_image_once_without_switching_mode(self):
        for mode, options in (('build', ()), ('upgrade', ('--pull',))):
            with self.subTest(mode=mode):
                steps = cli.plan(mode)
                self.assertEqual(len(steps), 1)
                self.assertEqual(steps[0].arguments, ('build', *options, 'ollama-download', 'ollama-offline', 'open-webui'))

    # Invalid modes, timeouts and empty model lists fail early.
    def test_invalid_modes_timeouts_and_empty_model_lists_fail(self):
        for args in [('bad', self.models), ('download', []), ('export', [])]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                cli.plan(*args)
        for mode in cli.MODES:
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                cli.plan(mode, self.models, wait_timeout=-1)

    # Stop selects one serving profile and can keep the terminal server.
    def test_stop_selects_one_serving_profile_and_keeps_the_terminal_on_request(self):
        stopped = cli.plan('stop', serving='offline', terminal_server=True)

        self.assertEqual([step.arguments for step in stopped],
                         [('down', 'ollama-offline', 'open-webui', 'terminal-server')])
        kept = cli.plan('stop', serving='online', terminal_server=True, stop_terminal=False, remove_containers=False)
        self.assertEqual([step.arguments for step in kept], [('stop', 'ollama-connected', 'open-webui-online')])
        self.assertEqual(cli.plan('stop', serving='offline')[0].arguments,
                         ('down', 'ollama-offline', 'open-webui'))
        with self.assertRaises(ValueError):
            cli.plan('stop', serving='download')

    # Restart stops the profile and starts it like run.
    def test_restart_stops_the_profile_and_starts_it_like_run(self):
        steps = cli.plan('restart', serving='offline', terminal_server=True, wait_timeout=60)

        self.assertEqual(steps[0].arguments, ('stop', 'ollama-download', 'ollama-connected', 'open-webui-online'))
        self.assertIn('--force-recreate', steps[1].arguments)
        self.assertIn('ollama-offline', steps[1].arguments)
        self.assertIn('terminal-server', steps[1].arguments)
        # Restart is the run plan with forced recreation.
        self.assertEqual(steps, cli.plan('offline', terminal_server=True, wait_timeout=60, recreate=True))
        kept = cli.plan('restart', serving='online', terminal_server=True, stop_terminal=False, cpu=True)
        self.assertNotIn('terminal-server', kept[-2].arguments)
        self.assertIn('Ollama on CPU', kept[-2].description)
        self.assertEqual(kept[-1].arguments[:3], ('exec', '-T', 'open-webui-online'))
        with self.assertRaises(ValueError):
            cli.plan('restart', serving=None)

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
    def test_subprocess_uses_argument_list_without_shell(self):
        compose = cli.Compose()
        step = cli.plan('download', [cli.Model(model) for model in self.models])[-1]

        with patch('loaf.cli.subprocess.run') as mocked, redirect_stderr(io.StringIO()):
            compose.execute(step)

        args, kwargs = mocked.call_args
        self.assertEqual(args[0][-1], self.models[-1])
        self.assertFalse(kwargs['shell'])
        self.assertTrue(kwargs['check'])
        self.assertEqual(kwargs['env']['LOAF_NAMESPACE'], '')

    # A failed command points at Docker access when the daemon is unreachable.
    def test_failed_compose_command_points_to_docker_access_if_the_daemon_is_unreachable(self):
        compose = cli.Compose()
        step = cli.Step(('offline',), ('stop', 'ollama-offline'))
        failure = subprocess.CalledProcessError(1, 'docker')

        for status, hint in ((1, True), (0, False)):
            daemon = subprocess.CompletedProcess('docker version', status)
            with self.subTest(status=status), patch('loaf.cli.subprocess.run', side_effect=[failure, daemon]) as run, \
                    redirect_stderr(io.StringIO()) as stderr, self.assertRaises(subprocess.CalledProcessError):
                compose.execute(step)
            self.assertEqual('docs/debian.md' in stderr.getvalue(), hint)
            self.assertEqual(run.call_args.args[0][:2], ['docker', 'version'])

    # A failed command prevents all later commands.
    def test_failed_command_prevents_all_later_commands(self):
        # Fail the second planned operation, then prove no later operation ran.
        with tempfile.TemporaryDirectory() as folder:
            compose = cli.Compose()
            with patch.object(compose, 'execute', side_effect=[None, subprocess.CalledProcessError(5, 'docker')]) as mocked:
                with self.assertRaises(subprocess.CalledProcessError):
                    cli.execute_plan(compose, cli.plan('download', [cli.Model(model) for model in self.models]), lock_path=Path(folder)/'lock')

                self.assertEqual(mocked.call_count, 2)

    # A failed build does not reach the stop/up boundary.
    def test_failed_build_does_not_stop_running_services(self):
        # The build fails: the stop/up boundary must remain unreached.
        with tempfile.TemporaryDirectory() as folder:
            compose = cli.Compose()
            with patch.object(compose, 'execute', side_effect=[subprocess.CalledProcessError(3, 'docker')]) as mocked:
                with self.assertRaises(subprocess.CalledProcessError):
                    cli.execute_plan(compose, cli.plan('build'), lock_path=Path(folder)/'lock')

                self.assertEqual([call.args[0].arguments[0] for call in mocked.call_args_list], ['build'])

    # A failed pull does not attempt the next model.
    def test_failed_pull_does_not_attempt_the_next_model(self):
        with tempfile.TemporaryDirectory() as folder:
            compose = cli.Compose()
            with patch.object(compose, 'execute', side_effect=[None, None, subprocess.CalledProcessError(4, 'docker')]) as mocked:
                with self.assertRaises(subprocess.CalledProcessError):
                    cli.execute_plan(compose, cli.plan('download', [cli.Model(model) for model in self.models]), lock_path=Path(folder)/'lock')

                self.assertEqual(mocked.call_count, 3)
                self.assertEqual(mocked.call_args.args[0].arguments[-1], self.models[0])

    # A dry run neither runs Docker nor creates the lock.
    def test_dry_run_does_not_run_docker_or_create_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder)/'lock'

            with patch('loaf.cli.subprocess.run') as mocked, redirect_stdout(io.StringIO()) as output:
                cli.execute_plan(cli.Compose(), cli.plan('offline'), lock_path=lock, dry_run=True)

            mocked.assert_not_called()
            self.assertFalse(lock.exists())
            self.assertIn('Start offline Ollama and Open WebUI', output.getvalue())
            self.assertNotIn('+ ', output.getvalue())

    # A busy project lock prevents every Docker step.
    def test_busy_project_lock_prevents_every_docker_step(self):
        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder)/'lock'
            compose = cli.Compose()

            with cli.project_lock(lock), patch.object(compose, 'execute') as mocked:
                with self.assertRaises(cli.AlreadyRunningError):
                    cli.execute_plan(compose, cli.plan('offline'), lock_path=lock)

                mocked.assert_not_called()

    # An interruption stops steps and releases the lock.
    def test_interruption_stops_steps_and_releases_lock(self):
        # Reacquisition after KeyboardInterrupt checks the context manager's finally.
        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder)/'lock'
            compose = cli.Compose()

            with patch.object(compose, 'execute', side_effect=KeyboardInterrupt) as mocked:
                with self.assertRaises(KeyboardInterrupt):
                    cli.execute_plan(compose, cli.plan('offline'), lock_path=lock)

                self.assertEqual(mocked.call_count,1)
            with cli.project_lock(lock):
                pass


# --- Copyable commands are shell-specific; execution still uses argument lists ---
# Copyable commands are shell-specific; execution still uses argument lists.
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
            entry = project / ".venv/bin/loaf"
            entry.parent.mkdir(parents=True)
            entry.touch(mode=0o700)
            long_form = shlex.join([sys.executable, "-m", "loaf", "--project-dir", str(project), "run", "offline"])

            with (patch("loaf.cli.sys.platform", "linux"), patch("loaf.cli.assets.debian_package", return_value=False),
                  patch.dict("os.environ", {"VIRTUAL_ENV": ""})):
                with patch.object(Path, "cwd", return_value=project):
                    self.assertEqual(cli.next_command(project, None, None, "run", "offline"), long_form)

                    (project / "loaf").symlink_to(".venv/bin/loaf")
                    self.assertEqual(cli.next_command(project, None, None, "run", "offline"), long_form)

                # Elsewhere, the activated virtualenv's loaf is on PATH.
                self.assertEqual(cli.next_command(project, None, None, "run", "offline"), long_form)
                (project / "python-package").mkdir()
                (project / "python-package/pyproject.toml").touch()
                self.assertEqual(cli.next_command(project, None, None, "run", "offline"),
                                 f"{entry} --project-dir {project} run offline")
                with patch.dict("os.environ", {"VIRTUAL_ENV": sys.prefix}):
                    self.assertEqual(cli.next_command(project, None, None, "run", "offline"),
                                     f"loaf --project-dir {project} run offline")


# --- Real OS locking: contention, exceptions and a separate interpreter ---
# Real OS locking: contention, exceptions and a separate interpreter.
class LockTests(unittest.TestCase):
    # Overlapping launches are rejected and the lock is reusable afterwards.
    def test_overlapping_launches_are_rejected_and_release_allows_reuse(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'lock'

            with cli.project_lock(path):
                with self.assertRaises(cli.AlreadyRunningError):
                    with cli.project_lock(path):
                        self.fail('Second lock acquired')
            with cli.project_lock(path):
                pass

    # An exception releases the lock.
    def test_exception_releases_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'lock'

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
            path = Path(folder)/'lock'
            code = 'from pathlib import Path; from loaf import cli; import sys;\ntry:\n with cli.project_lock(Path(sys.argv[1])): pass\nexcept cli.AlreadyRunningError: sys.exit(9)\n'

            with cli.project_lock(path):
                child = subprocess.run([sys.executable, '-c', code, str(path)], cwd=ROOT, capture_output=True)

                self.assertEqual(child.returncode, 9, child.stderr.decode())


# --- Public help and CLI diagnostics ---
# Public help and CLI diagnostics.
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
            "backup": ("--verify", "--no-terminal-server", "--export", "--no-export"),
            "restore": ("--import", "--no-import", "--archive PATH", "--cpu"),
            "stop": ("--no-remove-containers",),
            "test": ("--config-dir PATH", "--badges", "--cpu", "--check-deps"),
        }

        for command, expected in flags.items():
            with self.subTest(command=command):
                output = self.read_help(command, "--help")
                options = output.split("\nGlobal options:\n", 1)[0]
                for flag in expected:
                    self.assertIn(flag, output if not flag.startswith("-") else options)
                for flag in ("--cpu", "--full", "--verify", "--no-terminal-server", "--no-import", "--badges",
                     "--check-deps"):
                    self.assertEqual(flag in options, flag in expected, flag)

    # Help lists arguments, then command options, then global options.
    def test_help_lists_arguments_then_command_options_then_global_options(self):
        run = self.read_help("run", "--help")

        self.assertLess(run.index("Profiles are offline and online"), run.index("\nOptions:\n"))
        self.assertLess(run.index("\nOptions:\n"), run.index("\nGlobal options:\n"))
        # The help wraps to the terminal width, so check the last option rather than its last line.
        global_options = run.split("\nGlobal options:\n", 1)[1]
        self.assertTrue([line for line in global_options.splitlines() if line.startswith("  -")][-1]
                        .startswith("  --allow-root"))

        research = self.read_help("research", "--help")
        self.assertLess(research.index("\nCommands\n"), research.index("\nGlobal options:\n"))
        # A subcommand that needs an operand still shows its help without one.

        submit = self.read_help("research", "submit", "--help")
        self.assertLess(submit.index("With --wait"), submit.index("\nOptions:\n"))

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


# CLI behavior against a minimal project directory.
class CliTests(StockDefaultsTestCase):
    # Give each test its own project directory with a settings file.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-cli-test-")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        # setup's settings make a directory a project.
        (self.project / "config").mkdir(exist_ok=True)
        (self.project / "config/config.ini").touch()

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
        for name in ("models.ini", "mcpo.json"):
            (self.project / "config" / name).touch()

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
                for name in ("config.ini", "models.ini", "mcpo.json"):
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

    # Package embeds committed defaults, not local edits.
    def test_package_embeds_the_committed_defaults_not_local_edits(self):
        if not shutil.which("git"):
            self.skipTest("Git is required.")
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "config").mkdir()
            for name in ("config.ini", "models.ini", "mcpo.json"):
                (project / "config" / name).write_text(f"committed {name}\n", encoding="utf-8")
            # Commit the defaults so packaging can read them from Git.
            git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-C", folder]
            for arguments in (("init", "-q"), ("add", "config"), ("commit", "-qm", "defaults")):
                subprocess.run([*git, *arguments], check=True, env={**os.environ, **git_fixture_environment()})
            (project / "config/config.ini").write_text("local experiment\n", encoding="utf-8")

            with tempfile.TemporaryDirectory() as staging:
                directory, label = cli.package_defaults(project, None, Path(staging))

                self.assertEqual((directory / "config.ini").read_text(), "committed config.ini\n")
                self.assertRegex(label, r"^config/ at Git commit \w+; uncommitted changes in config/ are not packaged$")
                # An explicit directory is used as it is.

                self.assertEqual(cli.package_defaults(project, Path("config"), Path(staging)),
                                 ((project / "config").resolve(), str((project / "config").resolve())))

            # Without Git tracking, the working config/ remains the source.
            shutil.rmtree(project / ".git")
            directory, label = cli.package_defaults(project, None, project)
            self.assertEqual((directory, label), ((project / "config").resolve(),
                                                  f"{(project / 'config').resolve()} (not tracked by Git)"))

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
    def test_live_command_trace_requires_verbose(self):
        for verbose in ((), ('-vv',)):
            with (
                self.subTest(verbose=verbose),
                patch('loaf.cli.subprocess.run') as run,
                redirect_stdout(io.StringIO()) as output,
                redirect_stderr(io.StringIO()) as status,
            ):
                self.assertEqual(self.invoke(*verbose, 'run', 'offline'), 0)
                self.assertEqual(run.call_count, 3)
                commands = [line for line in output.getvalue().splitlines() if line.startswith('+ ')]
                self.assertEqual(len(commands), 3 if verbose else 0)
                self.assertIn('Open WebUI are ready:\n  Open WebUI  http://localhost:3000\n', output.getvalue())
                self.assertIn('Stop services from other profiles: [ok]\n', output.getvalue())
                self.assertIn('Start offline Ollama and Open WebUI', output.getvalue())

    # Attach follows the downloader after models and releases the lock.
    def test_attach_follows_the_downloader_after_models_and_releases_the_lock(self):
        output = io.StringIO()

        # Emulate the follow-up logs call and interrupt the attach.
        def run(arguments, **kwargs):
            if 'logs' in arguments:
                with cli.project_lock(self.project / '.run.lock'):
                    self.assertIn('Downloads complete.', output.getvalue())
                raise KeyboardInterrupt

        with (
            patch('loaf.cli.subprocess.run', side_effect=run) as mocked,
            redirect_stdout(output), redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(self.invoke('-a', 'download'), 130)

        self.assertIn('pull', mocked.call_args_list[2].args[0])
        self.assertEqual(mocked.call_args.args[0][-7:], [
            '--profile', 'download', 'logs', '--follow', '--tail', '0', 'ollama-download',
        ])

    # Attach previews the matching services without running Compose.
    def test_attach_previews_the_matching_services_without_running_compose(self):
        scopes = {
            'offline': ('ollama-offline', 'open-webui'), 'online': ('ollama-connected', 'open-webui-online'),
            'download': ('ollama-download',),
        }
        # Restore previews need a backup; the transfer tests cover them. Backup needs a deployment and the
        # standalone executable that its folder carries.
        (self.project / 'config').mkdir(exist_ok=True)
        (self.project / 'loaf').write_bytes(transfer.EXECUTABLE_HEADER + b"\n__LOAF_PAYLOAD__\n\x1f\x8bfixture")

        forms = [(mode,) for mode in cli.COMPOSE_COMMANDS if mode not in ("run", "restart")]

        for form in (*forms, ("run", "offline"), ("run", "online"), ("restart", "online"), ("backup",)):
            with (
                self.subTest(form=form), patch('loaf.cli.subprocess.run') as run,
                redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(self.invoke(*form, '-vv', '--attach', '--dry-run'), 0)
            run.assert_not_called()
            suffix = ' '.join(('logs', '--follow', '--tail', '0', *scopes.get(form[-1], ())))
            self.assertTrue(output.getvalue().splitlines()[-1].endswith(suffix))

        self.assertFalse((self.project / '.run.lock').exists())

    # Stopping one profile keeps the terminal server while the other serves.
    def test_stopping_one_profile_keeps_the_terminal_server_while_the_other_serves(self):
        (self.project / 'config').mkdir(exist_ok=True)
        (self.project / 'config/config.ini').write_text('[terminal_server]\nenabled = true\n', encoding='utf-8')
        (self.project / 'docker/terminal-server').mkdir(parents=True)
        (self.project / 'docker/terminal-server/Dockerfile').touch()

        for other_serving, stopped in ((True, False), (False, True)):
            state = cli.ServingState(('offline', 'online') if other_serving else ('offline',), False)
            with self.subTest(other_serving=other_serving), \
                    patch('loaf.cli.serving_state', return_value=state) as query, \
                    patch('loaf.cli.execute_plan') as execute, redirect_stdout(io.StringIO()) as output:
                self.assertEqual(self.invoke('stop', 'offline'), 0)

            query.assert_called_once()
            self.assertEqual('terminal-server' in execute.call_args.args[1][0].arguments, stopped)
            # The caller holds the project lock from the question to the last step.
            self.assertIsNone(execute.call_args.kwargs['lock_path'])
            self.assertIn("The offline profile's services are stopped", output.getvalue())

        # A dry run cannot ask Docker and says what a real run decides.
        with patch('loaf.cli.serving_state') as query, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke('stop', 'online', '--dry-run'), 0)

        query.assert_not_called()
        self.assertIn('keeps the terminal server running when the offline profile serves', output.getvalue())

        # Without the terminal server, stopping one profile needs no question.
        (self.project / 'config/config.ini').write_text('', encoding='utf-8')
        with patch('loaf.cli.serving_state') as query, patch('loaf.cli.execute_plan') as execute, \
                redirect_stdout(io.StringIO()):
            self.assertEqual(self.invoke('stop', 'offline'), 0)

        query.assert_not_called()
        self.assertEqual(execute.call_args.kwargs['lock_path'], self.project / '.run.lock')

    # Restart without a profile restarts the one that serves.
    def test_restart_without_a_profile_restarts_the_one_that_serves(self):
        for profile in ('offline', 'online'):
            with self.subTest(profile=profile), \
                    patch('loaf.cli.serving_state', return_value=cli.ServingState((profile,), False)), \
                    patch('loaf.cli.execute_plan') as execute, redirect_stdout(io.StringIO()) as output:
                self.assertEqual(self.invoke('restart'), 0)

            up = execute.call_args.args[1][1].arguments
            self.assertIn('--force-recreate', up)
            for service in cli.SERVICES[profile]:
                self.assertIn(service, up)
            self.assertIn(f"{profile.capitalize()} Ollama and Open WebUI are ready", output.getvalue())

        for running, message in (((), 'No serving profile of loaf runs.'),
                                 (('offline', 'online'), 'Both serving profiles have running containers.')):
            with self.subTest(running=running), \
                    patch('loaf.cli.serving_state', return_value=cli.ServingState(running, False)), \
                    patch('loaf.cli.execute_plan') as execute, redirect_stderr(io.StringIO()) as errors, \
                    self.assertRaises(SystemExit):
                self.invoke('restart')

            execute.assert_not_called()
            self.assertIn(message, errors.getvalue())
            self.assertIn('restart offline', errors.getvalue())

        with patch('loaf.cli.serving_state') as query, redirect_stderr(io.StringIO()) as errors, \
                self.assertRaises(SystemExit):
            self.invoke('restart', '--dry-run')

        query.assert_not_called()
        self.assertIn('A dry run cannot ask Docker which profile serves', errors.getvalue())

        with patch('loaf.cli.serving_state') as query, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke('restart', 'online', '--dry-run', '--cpu', '--wait-timeout', '30'), 0)

        query.assert_not_called()
        self.assertIn('Stop services from other profiles', output.getvalue())
        self.assertIn('Start Ollama on CPU and Open WebUI with internet access and wait up to 30s', output.getvalue())
        self.assertNotIn('serves on CPU when Ollama serves on CPU now', output.getvalue())

        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke('restart', 'online', '--dry-run'), 0)

        self.assertIn('A real run serves on CPU when Ollama serves on CPU now.', output.getvalue())

    # Restart keeps the CPU inference that serves.
    def test_restart_keeps_the_cpu_inference_that_serves(self):
        cpu_file = cli.assets.DATA_DIR / 'compose.cpu.yml'

        for profile, on_cpu, flags, expected in (
            ('offline', True, (), True), ('offline', False, (), False), ('online', False, ('--cpu',), True),
        ):
            with self.subTest(on_cpu=on_cpu, flags=flags), \
                    patch('loaf.cli.serving_state', return_value=cli.ServingState((profile,), on_cpu)), \
                    patch('loaf.cli.execute_plan') as execute, redirect_stdout(io.StringIO()) as output:
                self.assertEqual(self.invoke('restart', *flags), 0)
            compose, steps = execute.call_args.args

            self.assertEqual(cpu_file in compose.files, expected)
            self.assertEqual('on CPU' in steps[-2].description, expected)
            self.assertEqual(f'{profile.capitalize()} Ollama on CPU and Open WebUI are ready' in output.getvalue(),
                             expected)

    # Restart and stop ask Docker under the project lock.
    def test_restart_and_stop_ask_docker_under_the_project_lock(self):
        (self.project / 'config/config.ini').write_text('[terminal_server]\nenabled = true\n', encoding='utf-8')
        key = self.project / 'config/terminal-server.key'
        key.write_text('k' * 32, encoding='ascii')

        # Another loaf command cannot take the lock while Docker is asked.
        def locked(compose):
            # Another loaf command cannot take the lock while restart or stop asks Docker.
            with self.assertRaises(cli.AlreadyRunningError), cli.project_lock(self.project / '.run.lock'):
                pass
            return cli.ServingState(('offline',), False)

        for arguments in (('restart',), ('restart', 'offline'), ('stop', 'offline')):
            with self.subTest(arguments=arguments), patch('loaf.cli.serving_state', side_effect=locked) as query, \
                    patch('loaf.cli.Compose.execute') as execute, redirect_stdout(io.StringIO()):
                self.assertEqual(self.invoke(*arguments), 0)

            query.assert_called_once()
            execute.assert_called()

    # An unreachable Docker daemon is reported as such.
    def test_an_unreachable_docker_daemon_is_reported_as_such(self):
        failure = subprocess.CompletedProcess([], 1, '', 'Cannot connect to the Docker daemon at '
                                              'unix:///var/run/docker.sock. Is the docker daemon running?\n')

        with patch('loaf.cli.subprocess.run', return_value=failure) as run, redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke('restart'), 1)

        self.assertEqual(run.call_count, 1)
        message = errors.getvalue()
        self.assertIn('Error: Docker could not report which services of loaf run: Cannot connect to the Docker '
                      'daemon at unix:///var/run/docker.sock. Is the docker daemon running?', message)
        self.assertIn("Check 'docker version'", message)
        self.assertNotIn('No serving profile', message)
        self.assertNotIn('Traceback', message)

    # The CPU override sets the environment that restart reads.
    def test_the_cpu_override_sets_the_environment_that_restart_reads(self):
        # restart recognizes CPU inference by this variable, which compose.cpu.yml gives both Ollama services.

        override = (cli.assets.DATA_DIR / 'compose.cpu.yml').read_text(encoding='utf-8')
        name, value = cli.CPU_ENVIRONMENT.split('=')

        self.assertIn(f'  {name}: {value}\n', override)
        for service in ('ollama-offline', 'ollama-connected'):
            self.assertIn(f'  {service}:\n', override)
        self.assertEqual(override.count('environment: *cpu-environment'), 2)

    # Serving state reads the running services and their CPU environment.
    def test_serving_state_reads_the_running_services_and_their_cpu_environment(self):
        compose = cli.Compose(self.project, namespace='loaf-test')
        listing = 'ollama-offline 1111\nopen-webui 2222\n'

        for environment, cpu in (('["PATH=/bin","NVIDIA_VISIBLE_DEVICES=void"]', True), ('["PATH=/bin"]', False)):
            replies = [subprocess.CompletedProcess([], 0, listing, ''),
                       subprocess.CompletedProcess([], 0, environment + '\n', '')]
            with self.subTest(cpu=cpu), patch('loaf.cli.subprocess.run', side_effect=replies) as run:
                self.assertEqual(cli.serving_state(compose), cli.ServingState(('offline',), cpu))

            ps, inspect = (call.args[0] for call in run.call_args_list)
            self.assertEqual(ps[ps.index('--profile'):], ['--profile', 'offline', '--profile', 'online', 'ps',
                                                         '--status', 'running', '--format', '{{.Service}} {{.ID}}'])
            self.assertEqual(inspect, ['docker', 'inspect', '--format', '{{json .Config.Env}}', '1111'])

        # Without running services, Docker is asked once.
        with patch('loaf.cli.subprocess.run', return_value=subprocess.CompletedProcess([], 0, '', '')) as run:
            self.assertEqual(cli.serving_state(compose), cli.ServingState((), False))

        run.assert_called_once()

        with patch('loaf.cli.subprocess.run', side_effect=FileNotFoundError('docker')), \
                self.assertRaisesRegex(cli.DockerQueryError, "run: docker. Check 'docker version'"):
            cli.serving_state(compose)

    # Download names the namespace only when the settings select another.
    def test_download_names_the_namespace_only_when_the_settings_select_another(self):
        (self.project / 'config').mkdir(exist_ok=True)
        (self.project / 'config/config.ini').write_text('[launcher]\nnamespace = v3\n', encoding='utf-8')
        (self.project / 'config/models.ini').write_text('[models.example]\nmodel_gguf = hf.co/owner/example:Q4_K_M\n',
                                                         encoding='utf-8')

        for options, named in (((), False), (('--namespace', 'v4'), True)):
            with self.subTest(options=options), patch('loaf.cli.execute_plan'), \
                    redirect_stdout(io.StringIO()) as output:
                self.assertEqual(self.invoke('download', *options), 0)

            hint, = [line for line in output.getvalue().splitlines() if line.startswith('Downloads complete. Next: ')]
            self.assertEqual('--namespace' in hint, named, hint)
            self.assertTrue(hint.endswith(' offline'), hint)

    # Download suggests offline with the project path and version.
    def test_download_suggests_offline_with_project_path_and_version(self):
        with tempfile.TemporaryDirectory(prefix='models with spaces ') as folder:
            selected = Path(folder).resolve() / 'my models.ini'
            selected.write_text('[models.example]\nmodel_gguf = hf.co/owner/example:Q4_K_M\n', encoding='utf-8')

            with patch('loaf.cli.execute_plan') as run, redirect_stdout(io.StringIO()) as output:
                self.assertEqual(self.invoke('download', '--namespace', 'v2', '--models-file', str(selected)), 0)

            self.assertEqual(run.call_args.args[0].project_name, 'loaf-v2')
            self.assertIn('--namespace',output.getvalue())
            self.assertIn('v2',output.getvalue())
            self.assertNotIn('--models-file', output.getvalue())
            self.assertTrue(output.getvalue().strip().endswith(' offline'))
            self.assertIn(str(self.project), output.getvalue())
            self.assertIn('loaf',output.getvalue())

    # A missing Docker executable is reported without a traceback.
    def test_missing_docker_is_reported_without_traceback(self):
        with patch('loaf.cli.execute_plan',side_effect=FileNotFoundError('Docker executable not found')), redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke('run', 'offline'), 1)

        self.assertIn('Docker executable not found',errors.getvalue())
        self.assertNotIn('Traceback',errors.getvalue())

    # An interrupted CLI returns 130.
    def test_interrupted_cli_returns_130(self):
        with patch('loaf.cli.execute_plan',side_effect=KeyboardInterrupt), redirect_stderr(io.StringIO()):
            self.assertEqual(self.invoke('run', 'offline'), 130)

    # A signal exit is normalized to one.
    def test_signal_exit_is_normalized_to_one(self):
        with patch('loaf.cli.execute_plan',side_effect=subprocess.CalledProcessError(-9,'docker')), redirect_stderr(io.StringIO()):
            self.assertEqual(self.invoke('run', 'offline'), 1)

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
    def test_zero_wait_timeout_waits_without_a_limit(self):
        with patch('loaf.cli.execute_plan') as execute, redirect_stdout(io.StringIO()):
            self.assertEqual(self.invoke('run', 'offline', '--wait-timeout', '0', '--dry-run'), 0)

        _, steps = execute.call_args.args
        start = steps[1]
        self.assertIn('--wait', start.arguments)
        self.assertNotIn('--wait-timeout', start.arguments)
        self.assertTrue(start.description.endswith('and wait for readiness'))

    # An invalid model file is rejected before Docker.
    def test_invalid_file_is_rejected_before_docker(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'invalid.ini'
            path.write_text('[models.bad]\nmodel_gguf = hf.co/../invalid\n')

            with patch('loaf.cli.execute_plan') as mocked, redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    self.invoke('download', '--models-file', str(path))

            self.assertEqual(exc.exception.code, 2)
            mocked.assert_not_called()

    # Offline with an outbound terminal network notes the access.
    def test_offline_with_an_outbound_terminal_network_notes_the_access(self):
        with tempfile.TemporaryDirectory() as folder:
            # Its own key: run refuses a missing one, and a fresh checkout such as CI's has none.
            key = Path(folder, 'terminal-server.key')
            key.write_text('k' * 32, encoding='ascii')

            for mode, network, noted in (('offline', 'local', True), ('offline', 'host', True),
                                         ('offline', 'isolated', False), ('online', 'local', True)):
                Path(folder, 'config.ini').write_text(
                    f'[terminal_server]\nenabled = true\nnetwork = {network}\nsecret_file = {key}\n', encoding='utf-8')

                with self.subTest(mode=mode, network=network), patch('loaf.cli.execute_plan'), \
                        redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
                    self.assertEqual(cli.main(['--project-dir', str(ROOT), '--config-dir', folder, 'run', mode, '--dry-run']), 0)

                self.assertEqual(f'[terminal_server] network = {network}' in output.getvalue(), noted)
                if network == 'host':
                    self.assertIn('host.docker.internal', output.getvalue())
                self.assertNotIn('Warning', output.getvalue())

    # Compose reads the project .env file only when enabled.
    def test_compose_reads_the_project_env_file_only_when_enabled(self):
        (self.project / '.env').write_text('OLLAMA_IMAGE=other\n', encoding='utf-8')
        settings = self.project / 'config/config.ini'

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
    def test_offline_does_not_require_model_list(self):
        # A transferred cache/config volume is sufficient to boot an offline host.
        with patch('loaf.cli.execute_plan') as mocked, redirect_stdout(io.StringIO()):
            self.assertEqual(self.invoke('run', 'offline', '--dry-run'), 0)

        self.assertEqual(mocked.call_args.args[1], cli.plan('offline', terminal_server=False, mcpo_server=False,
                                                            web_search=False, insight_server=False,
                                                            login_server=False, vllm_server=False))

        # offline reads no model list, so it refuses the option instead of ignoring it.
        with patch('loaf.cli.execute_plan') as mocked, redirect_stderr(io.StringIO()) as errors, \
                self.assertRaises(SystemExit):
            self.invoke('run', 'offline', '--models-file', 'not-present', '--dry-run')

        self.assertIn('--models-file is supported by download', errors.getvalue())
        mocked.assert_not_called()

    # Web search starts with serving and can be omitted.
    def test_web_search_starts_with_serving_and_can_be_omitted(self):
        enabled = cli.plan("offline", web_search=True)
        self.assertTrue(any(websearch.PROFILE in step.profiles for step in enabled))
        self.assertIn(websearch.SERVICE, [argument for step in enabled for argument in step.arguments])

        disabled = cli.plan("offline", web_search=False)
        started = [argument for step in disabled if "up" in step.arguments for argument in step.arguments]
        self.assertNotIn(websearch.SERVICE, started)

        settings = config.Settings(web_search_enabled=True)
        self.assertEqual(cli.Compose(ROOT, settings=settings).variables()["LOAF_WEB_SEARCH_ENABLE"], "true")

    # Stop keeps the shared web search while the other profile serves.
    def test_stop_keeps_shared_web_search_while_the_other_profile_serves(self):
        # Collect the arguments of the stop plan for the given options.
        def arguments(**options):
            return [argument for step in cli.plan("stop", serving="offline", terminal_server=False, mcpo_server=False,
                                                  web_search=True, **options) for argument in step.arguments]

        self.assertNotIn(websearch.SERVICE, arguments(stop_terminal=False))
        self.assertIn(websearch.SERVICE, arguments(stop_terminal=True))
        # A disabled setting still stops a service that was started before.
        self.assertIn(websearch.SERVICE, [
            argument for step in cli.plan("stop", serving="offline", terminal_server=False, mcpo_server=False,
                                          web_search=False) for argument in step.arguments])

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
    def test_cpu_serving_uses_the_override_only_when_requested(self):
        for mode in ("online", "offline"):
            for cpu in (False, True):
                with (
                    self.subTest(mode=mode, cpu=cpu),
                    patch("loaf.cli.execute_plan") as execute,
                    redirect_stdout(io.StringIO()),
                ):
                    options = ["--cpu"] if cpu else []
                    self.assertEqual(self.invoke("run", mode, "--dry-run", *options), 0)

                compose, steps = execute.call_args.args

                files = (cli.assets.DATA_DIR / "compose.yml",)
                self.assertEqual(compose.files, files + ((DATA / "compose.cpu.yml",) if cpu else ()))
                self.assertEqual("Ollama on CPU" in steps[-2].description, cpu)

    # Misplaced arguments and options name the supported commands.
    def test_misplaced_arguments_and_options_name_the_supported_commands(self):
        for arguments, message in (
            ((), "A command is required"),
            (("run", "offline", "extra"), "run takes one profile"),
            (("offline",), "loaf offline is now loaf run offline"),
            (("run",), "run requires a profile"),
            (("status", "systemd"), "Use the integration name with loaf integration"),
            (("integration",), "integration requires a name"),
            (("package", "images"), "invalid package target"),
            (("package", "binary", "binary"), "Specify each package target once"),
            (("package", "debian", "--namespace", "v2"), "Unexpected option for package"),
            (("package", "binary", "--attach"), "--attach is available for Compose"),
            (("package", "debian"), "package requires the loaf source directory"),
            (("backup", "logs"), "Unknown archive type logs"),
            (("backup", "images", "images"), "Specify each archive type once"),
            (("run", "offline", "--no-remove-containers"), "only supported by stop"),
            (("restore", "--verify"), "--verify is only supported by backup"),
            (("backup", "images", "--verify"), "--verify checks the whole archive"),
            (("backup", "terminal", "--no-terminal-server"), "--no-terminal-server leaves out the terminal type"),
            (("restore", "--no-terminal-server"), "only supported when creating a backup"),
            (("clean", "--force"), "--force is only supported by setup, docker rm and clean --full"),
            (("clean", "--full", "-y"), "--yes is now --force"),
            (("run", "offline", "--wait-timeout", "-5"), "expected 0 to wait without a limit"),
            (("backup", "--delete"), "--delete is only supported by restore"),
            (("restore", "config", "--delete"), "--delete applies to the models type"),
            (("build", "--cpu"), "--cpu is only supported by"),
            (("restore", "--models-only"), "unrecognized arguments: --models-only"),
            (("setup", "--all"), "unrecognized arguments: --all"),
            (("run", "offline", "--with-docker-deps"), "--with-docker-deps is now loaf setup docker."),
            (("setup", "--create-file-repository"), "--create-file-repository is now loaf setup apt-repository"),
            (("setup", "--terminal-server-key"), "--terminal-server-key is now loaf setup terminal-server-key"),
            (("setup", "--link-docker-project"), "there is no docker-project link anymore"),
            (("setup", "link-docker-project"), "List the containers with 'loaf docker ps'"),
            (("link-docker-project",), "invalid choice: 'link-docker-project'"),
            (("setup", "config", "config"), "Specify each setup part once"),
            (("setup", "tests", "config"), "setup part tests is now test-packages"),
            (("setup", "create-file-repository"), "setup part create-file-repository is now apt-repository"),
            (("setup", "test-dependencies"), "invalid setup part"),
            (("setup", "config", "--namespace", "v2"), "Omit --namespace"),
            (("run", "offline", "--badges"), "--badges is only supported by test"),
            (("run", "offline", "--check-deps"), "--check-deps is only supported by test"),
            (("test", "--check-deps", "--badges"), "--check-deps does not run tests, so it cannot update badges"),
            (("run", "offline", "--full"), "--full is only supported by clean"),
            (("run", "offline", "--backup-dir", "backup"), "--backup-dir is only supported by backup"),
            (("backup", "--verify", "--attach"), "--attach is available for Compose"),
            (("clean", "--namespace", "v2"), "Unexpected option for clean"),
            (("restore", "--backup-dir", "a", "--archive", "b"), "Use either --backup-dir or --archive"),
            (("run", "offline", "--archive", "a.tar.gz"), "--archive is for standalone setup"),
            (("run", "offline", "--import"), "--import/--no-import are only supported by restore"),
            (("restore", "images", "--import"), "--import requires the models type"),
            (("backup", "images", "--export"), "--export requires the models type"),
            (("build", "--wait-timeout", "5"), "--wait-timeout is only supported by commands that start services"),
            (("setup", "extra"), "invalid setup part. Use all, docker, toolkit, venv, wheels, editable, test-packages"),
            (("setup", "config", "--repository-dir", "repo"), "--repository-dir requires the setup part apt-repository"),
        ):
            with (
                self.subTest(arguments=arguments), redirect_stderr(io.StringIO()) as errors,
                patch("loaf.cli.subprocess.run", side_effect=AssertionError("subprocess")) as run,
                self.assertRaises(SystemExit) as raised,
            ):
                self.invoke(*arguments)

            self.assertEqual(raised.exception.code, 2)
            self.assertIn(message, errors.getvalue())
            run.assert_not_called()

    # The CPU option is rejected when creating a backup.
    def test_cpu_option_is_rejected_when_creating_a_backup(self):
        with redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit) as raised:
            self.invoke("backup", "--cpu")

        self.assertEqual(raised.exception.code, 2)
        self.assertIn("--cpu is only supported", errors.getvalue())

    # --no-terminal-server only applies when creating a backup.
    def test_no_terminal_server_only_applies_when_creating_a_backup(self):
        for arguments in (("restore",), ("backup", "--verify")):
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()) as errors:
                with self.assertRaises(SystemExit) as raised:
                    self.invoke(*arguments, "--no-terminal-server")
                self.assertEqual(raised.exception.code, 2)
                self.assertIn("--no-terminal-server is only supported when creating a backup", errors.getvalue())

    # A restore dry run reports a missing backup like a real run.
    def test_restore_dry_run_reports_a_missing_backup_like_a_real_run(self):
        with tempfile.TemporaryDirectory() as folder:
            child = subprocess.run([
                sys.executable, '-m', 'loaf', '--project-dir', str(self.project), 'restore', 'models',
                '--backup-dir', 'archives', '--dry-run',
            ], cwd=folder, capture_output=True, text=True)

        self.assertEqual(child.returncode, 1, child.stdout)
        self.assertIn(f'No backup found in {Path(folder).resolve() / "archives"}', child.stderr)
        self.assertNotIn('+ ', child.stdout)

    # Online rejects previous download options before Docker.
    def test_online_rejects_previous_download_options_before_docker(self):
        for options in (['--build'], ['--models-file', 'models.txt']):
            with self.subTest(options=options), patch('loaf.cli.execute_plan') as execute, redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
                self.invoke('run', 'online', *options)
            self.assertEqual(raised.exception.code, 2)
            execute.assert_not_called()

    # A Docker failure is a clean nonzero exit.
    def test_docker_failure_is_a_clean_nonzero_exit(self):
        with patch('loaf.cli.execute_plan', side_effect=subprocess.CalledProcessError(7, 'docker')), redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            self.assertEqual(self.invoke('run', 'offline'), 7)

    # Help and dry run work from another directory.
    def test_help_and_dry_run_work_from_another_directory(self):
        (self.project / "config").mkdir(exist_ok=True)
        (self.project / "config/models.ini").write_text("[models.default]\nmodel_gguf = hf.co/example/default:Q4_K_M\n", encoding="utf-8")

        with tempfile.TemporaryDirectory() as folder:
            child = subprocess.run([
                sys.executable, '-m', 'loaf', '--project-dir', str(self.project), 'download', '--dry-run',
            ], cwd=folder, capture_output=True, text=True)

        self.assertEqual(child.returncode, 0, child.stderr)
        self.assertIn('hf.co/example/default:Q4_K_M', child.stdout)


if __name__ == '__main__':
    unittest.main()
