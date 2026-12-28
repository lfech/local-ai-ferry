"""Bash completion: generated words, behavior in Bash, and per-user installation and removal."""

from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from loaf import cli, completion, services


BASH = shutil.which("bash")


# Generated completion lists must mirror the CLI's command and option help (DOC-1).
@unittest.skipUnless(BASH, "Bash is required for completion tests.")
class CompletionScriptTests(unittest.TestCase):
    # Write the completion script and a small project once for all tests.
    @classmethod
    def setUpClass(cls):
        cls.folder = TemporaryDirectory()
        cls.root = Path(cls.folder.name)
        cls.script = cls.root / "loaf.bash"
        cls.script.write_text(completion.script(), encoding="utf-8")
        (cls.root / "project").mkdir()
        (cls.root / "models.ini").touch()

    # Remove the shared fixture directory after the class finishes.
    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    # Ask the generated script for candidates exactly as Bash would split the line.
    def complete(self, *words, line=""):
        """Complete the last word as Bash would; '=' is a word of its own, as Bash splits it."""
        program = (f'source "$1"; compopt() {{ :; }}; COMP_WORDS=(loaf "${{@:3}}"); COMP_CWORD={len(words)}; '
                   'COMP_LINE=$2; COMP_POINT=${#COMP_LINE}; '
                   '_loaf; printf "%s\\n" "${COMPREPLY[@]}"')
        result = subprocess.run([BASH, "--norc", "-c", program, "bash", str(self.script), line, *words],
                                capture_output=True, text=True, cwd=self.root, check=True)
        self.assertEqual(result.stderr, "")
        return [line for line in result.stdout.splitlines() if line]

    # Drop option candidates so only positional words remain.
    def positionals(self, *words):
        """The candidates before the options; an empty word lists the options after them."""
        candidates = self.complete(*words)
        words_only = [candidate for candidate in candidates if not candidate.startswith("-") or words[-1].startswith("-")]
        if not words[-1]:
            self.assertEqual(candidates[:len(words_only)], words_only, "options precede positional words")
        return words_only

    # Candidate order and option sets must match each command's help output.
    def test_candidates_follow_the_help_order(self):
        _, options, _ = completion.words()
        # Subcommands or positional words first, then the command's options, then the global options.
        self.assertEqual(self.complete("run", ""), ["last", "offline", "online", *services.NAMES, *options["run"]])
        self.assertLess(options["run"].index("--cpu"), options["run"].index("--project-dir"))
        self.assertEqual(self.complete("docker", ""), ["ps", "rm", "prune", *options["docker"]])
        self.assertEqual(self.complete(""), [*cli.COMMAND_HELP, *options["."]])
        self.assertIn("compopt -o nosort", completion.script())
        # The options appear as in the command's help.
        from contextlib import redirect_stdout
        import io
        for command in ("run", "export", "research export"):
            with self.subTest(command=command), redirect_stdout(io.StringIO()) as output, \
                    self.assertRaises(SystemExit):
                cli.main([*command.split(), "--help"])
            # Only the option column: on a wide terminal the descriptions beside it name options, too.
            shown = [word.rstrip(",") for line in output.getvalue().splitlines() if line.startswith("  -")
                     for word in line[2:].partition("  ")[0].split() if word.startswith("-")]
            self.assertEqual([flag for flag in options[command] if flag in shown],
                             [flag for flag in shown if flag in options[command]])

    # The script must parse as Bash and advertise its package origin.
    def test_script_is_valid_bash_and_marks_its_origin(self):
        subprocess.run([BASH, "-n", str(self.script)], check=True)
        self.assertTrue(completion.owned(self.script))
        self.assertIn("It is removed with the Debian package.", completion.script(system=True).splitlines()[0])

    # Commands, subcommands and positional types complete as documented.
    def test_commands_subcommands_and_types(self):
        for words, expected in (
            (("",), list(cli.COMMAND_HELP)),
            (("link",), []),
            (("doc",), ["docs", "docker"]),
            (("docker", ""), ["ps", "rm", "prune"]),
            (("docker", "rm", ""), ["all", "containers", "images", "volumes", "networks"]),
            (("integration", "sys"), ["systemd"]),
            (("integration", ""), list(cli.INTEGRATION_HELP)),
            (("completion", ""), ["install", "remove", "print"]),
            (("docs", "rea"), ["readme"]),
            (("package", ""), ["binary", "debian"]),
            (("download", ""), ["models", "mcpo"]),
            (("download", "mcpo", ""), ["models"]),
            (("model", ""), list(cli.MODEL_HELP)),
            (("run", ""), ["last", "offline", "online", *services.NAMES]),
            (("research", ""), list(cli.RESEARCH_HELP)),
            (("setup", ""), ["all", *cli.SETUP_PARTS]),
            (("install", ""), ["all", *cli.SETUP_PARTS]),
            (("setup", "link"), []),
            (("install", "link"), []),
            (("setup", "t"), ["toolkit", "test-packages"]),
            (("setup", "i"), []),
            (("export", "models", "mod"), ["models-research", "models-training"]),
            (("setup", "-do"), ["-docker", "-docs"]),
            (("setup", "tests"), []),
            (("export", "models", "vo"), ["volumes"]),
        ):
            with self.subTest(words=words):
                self.assertEqual(self.positionals(*words), expected)

    # Options follow their command, skip consumed option values, and keep global flags.
    def test_options_follow_the_command_and_skip_option_values(self):
        self.assertEqual(self.complete("--"), ["--help", "--version", "--project-dir", "--system", "--verbose",
                                               "--allow-root"])
        self.assertEqual(self.complete("docker", "rm", "--"),
                         ["--config-dir", "--namespace", "--dry-run", "--force", "--help", "--project-dir", "--system",
                          "--verbose", "--allow-root"])
        self.assertIn("--no-remove-containers", self.complete("stop", "-"))
        self.assertNotIn("-n", self.complete("stop", "-"))
        self.assertIn("--models-file", self.complete("download", "--"))
        self.assertIn("--models-file", self.complete("model", "import", "--"))
        self.assertNotIn("--models-file", self.complete("import", "--"))
        self.assertEqual(self.positionals("run", ""), ["last", "offline", "online", *services.NAMES])
        self.assertEqual(self.complete("stop", "on"), [])
        self.assertEqual(self.positionals("restart", ""), list(services.NAMES))
        self.assertIn("--cpu", self.complete("run", "offline", "--c"))
        self.assertEqual(self.complete("--project-dir", "/tmp", "import", "mo"), ["models", "models-research", "models-training"])
        self.assertEqual(self.complete("export", "--namespace", "=", "v1", "vol"), ["volumes"])
        self.assertEqual(self.complete("frobnicate", "--h"), ["--help"])
        self.assertEqual(self.complete("export", "--ye"), ["--yes"])
        self.assertEqual(self.complete("import", "--no-i"), [])
        self.assertEqual(self.complete("package", "--full"), ["--full-licenses"])
        self.assertEqual(self.complete("package", "debian", "--default"), ["--default-config-dir"])
        self.assertEqual(self.complete("package", "binary", "--default"), ["--default-config-dir"])
        self.assertEqual(self.complete("integration", "nginx", "--c"), ["--config-dir"])
        self.assertIn("-a", self.complete("run", "offline", "-"))
        self.assertNotIn("--project-dir", self.complete("completion", "install", "--"))
        self.assertEqual(self.complete("setup", "--link"), [])
        self.assertEqual(self.complete("setup", "apt-repository", "--repo"), ["--repository-dir"])
        self.assertEqual(self.complete("install", "--link"), [])
        self.assertEqual(self.complete("download", "mcpo", "--m"), [])
        self.assertEqual(self.complete("download", "mcpo", "models", "--m"), ["--models-file"])
        self.assertEqual(self.complete("download", "mcpo", "-a"), [])
        self.assertEqual(self.complete("export", "--verify", "--a"), ["--archive", "--allow-root"])
        self.assertEqual(self.complete("export", "--verify", "mo"), [])

    # A consumed positional stops being offered as a candidate.
    def test_completion_respects_consumed_positionals(self):
        for words, option in ((("run", "offline", ""), "--cpu"), (("docs", "readme", ""), "--help")):
            with self.subTest(words=words):
                candidates = self.complete(*words)
                self.assertIn(option, candidates)
                self.assertNotIn(words[1], candidates)
        self.assertEqual(self.positionals("package", "debian", ""), ["binary"])
        self.assertNotIn("config", self.complete("setup", "config", ""))
        self.assertIn("test-packages", self.complete("setup", "config", ""))

    # An empty `--namespace=` value does not swallow the next word or its options.
    def test_empty_namespace_leaves_the_next_word_available(self):
        self.assertIn("volumes", self.complete("--namespace", "=", "export", "", line="loaf --namespace= export "))
        self.assertEqual(self.complete("export", "--namespace", "=", "v", line="loaf export --namespace= v"),
                         ["volumes"])
        self.assertEqual(self.complete("export", "--namespace", "=", "v", line="loaf export --namespace=v"), [])

    # Path options complete directories, files, or nothing according to their type.
    def test_option_values_complete_directories_files_or_nothing(self):
        self.assertEqual(self.complete("--project-dir", "pro"), ["project"])
        self.assertEqual(self.complete("--project-dir", "mod"), [])
        self.assertEqual(self.complete("package", "debian", "--default-config-dir", "pro"), ["project"])
        self.assertEqual(self.complete("setup", "apt-repository", "--repository-dir", "pro"), ["project"])
        self.assertEqual(self.complete("download", "--models-file", "mod"), ["models.ini"])
        self.assertEqual(self.complete("download", "--models-file", "=", "mod"), ["models.ini"])
        self.assertEqual(self.complete("download", "--models-file=mod"), ["--models-file=models.ini"])
        self.assertIn("models.ini", self.complete("download", "--models-file", "="))
        self.assertEqual(self.complete("run", "--namespace", ""), [])

    # bash-completion must pick up the installed user file on first use.
    @unittest.skipUnless(completion.BASH_COMPLETION.is_file(), "bash-completion is not installed.")
    def test_bash_completion_loads_the_user_file_on_first_use(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ, XDG_DATA_HOME=folder), \
                patch.object(completion.assets, "debian_package", return_value=False):
            completion.install()
            program = f'source {completion.BASH_COMPLETION}; __load_completion loaf; complete -p loaf'
            result = subprocess.run([BASH, "--norc", "-c", program], capture_output=True, text=True,
                                    env={**os.environ, "XDG_DATA_HOME": folder})
        self.assertEqual(result.stdout.strip(), "complete -F _loaf loaf", result.stderr)


class CompletionInstallTests(unittest.TestCase):
    # Isolate installs in a temporary XDG data directory.
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        for change in (patch.dict(os.environ, XDG_DATA_HOME=str(self.home)),
                       patch.object(completion.assets, "debian_package", return_value=False)):
            change.start()
            self.addCleanup(change.stop)
        os.environ.pop("BASH_COMPLETION_USER_DIR", None)
        self.target = self.home / "bash-completion/completions/loaf"

    # Run the completion subcommand and capture status plus both streams.
    def invoke(self, *arguments):
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = cli.main(["completion", *arguments])
        return code, output.getvalue(), errors.getvalue()

    # Install then remove the owned file, refusing files created by others.
    def test_install_and_remove_manage_only_their_own_file(self):
        code, output, _ = self.invoke("install")
        self.assertEqual(code, 0)
        self.assertIn(f"Installed Bash completion in {self.target}.", output)
        self.assertEqual(self.target.read_text(encoding="utf-8"), completion.script())
        self.assertEqual(self.invoke("install")[0], 0)
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])
        code, output, _ = self.invoke("remove")
        self.assertEqual(code, 0)
        self.assertIn(f"Removed {self.target}.", output)
        self.assertFalse(self.target.exists())
        self.assertIn("No loaf Bash completion", self.invoke("remove")[1])

        self.target.write_text("# someone else's completion\n", encoding="utf-8")
        for command in ("install", "remove"):
            with self.subTest(command=command):
                code, _, errors = self.invoke(command)
                self.assertEqual(code, 1)
                self.assertIn("was not created by loaf", errors)
                self.assertEqual(self.target.read_text(encoding="utf-8"), "# someone else's completion\n")

    # The first BASH_COMPLETION_USER_DIR entry wins over the XDG default.
    def test_bash_completion_user_directory_is_respected(self):
        custom = self.home / "custom"
        with patch.dict(os.environ, BASH_COMPLETION_USER_DIR=f"{custom}:/elsewhere"):
            self.invoke("install")
        self.assertTrue(completion.owned(custom / "completions/loaf"))
        self.assertFalse(self.target.exists())

    # A Debian install leaves completion to the package's system file.
    def test_debian_package_provides_the_system_completion(self):
        with patch.object(completion.assets, "debian_package", return_value=True):
            code, output, _ = self.invoke("install")
            self.assertEqual(code, 0)
            self.assertIn(f"The loaf Debian package provides Bash completion in {completion.SYSTEM_PATH}.", output)
            self.assertFalse(self.target.exists())
            self.assertIn(f"keeps {completion.SYSTEM_PATH}", self.invoke("remove")[1])

    # `print` writes the script; missing or invalid commands exit with guidance.
    def test_print_and_invalid_arguments(self):
        code, output, _ = self.invoke("print")
        self.assertEqual((code, output), (0, completion.script() + "\n"))
        self.assertFalse(self.target.exists())
        for arguments, message in ((), "completion requires a command: install, remove or print."),\
                (("enable",), "invalid completion command. Use install, remove or print."),\
                (("install", "--dry-run"), "Unexpected option for completion."):
            with self.subTest(arguments=arguments), self.assertRaises(SystemExit):
                self.invoke(*arguments)


# Standalone discovery entry point for the completion tests.
if __name__ == "__main__":
    unittest.main()
