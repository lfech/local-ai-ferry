# test_cli_dispatch.py - Characterization tests of loaf's command parsing, option checks and dispatch.
# They fix the messages, exit statuses and check order of run_command, so that its structure can change safely.
# Every test uses a disposable project of its own namespace and mocks the commands; none runs Docker.

from contextlib import nullcontext, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import ANY, Mock, patch

from loaf import activity, cli, deployment, luntu, services
from tests import StockDefaultsTestCase

NAMESPACE = "dispatch-test"


# A disposable project with settings, and the CLI run in-process against it.
class DispatchTestCase(StockDefaultsTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-dispatch-test-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.project = self.root / "project"
        (self.project / "config").mkdir(parents=True)
        (self.project / "config/luntu.ini").touch()
        (self.project / "config/cli.ini").write_text(f"[launcher]\nnamespace = {NAMESPACE}\n", encoding="utf-8")
        for target, value in (("loaf.cli.luntu.stored_settings", None), ("loaf.cli.luntu.unreadable", False)):
            patcher = patch(target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        cwd = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, cwd)
        self.journal = activity.Journal()

    # Run the command against the project; return the exit status, standard output and standard error.
    def run_cli(self, *arguments, project=True):
        argv = [*arguments, "--project-dir", str(self.project)] if project else list(arguments)
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            try:
                code = cli.run_command(argv, self.journal, None)
            except SystemExit as exc:
                code = exc.code
        return code, output.getvalue(), errors.getvalue()

    # The command ends with this parser error and status 2.
    def assert_error(self, arguments, message, project=True):
        arguments = [word.replace("@", str(self.root)) for word in arguments]
        code, output, errors = self.run_cli(*arguments, project=project)
        with self.subTest(arguments=arguments):
            self.assertEqual(code, 2, errors)
            self.assertTrue(errors.endswith(f"loaf: error: {message.replace('@', str(self.root))}\n"), errors)


SERVICES = ", ".join(services.NAMES)
IMAGES = ", ".join(services.IMAGE)

SETUP_FORCE = ("--force replaces only what the parts named on the command line would keep. Name the parts instead of all, "
               "for example: loaf setup config --force")

# Operand errors: the command word, its subcommand and its operands.
TEST_WORDS = ("Parts: all, baseline, extended, docker, network, cpu, gpu, browser, power-loss; groups: config, setup, cli, "
              "models, services, luntu, research, lotse, transfer, packaging, workflow; tests start with test_.")
OPERAND_ERRORS = (
    (["run", "--link-docker-project"], cli.NO_DOCKER_PROJECT),
    (["test", "bogus"], f"loaf test knows no part, group or test 'bogus'. {TEST_WORDS}"),
    (["test", "last", "docker"], "last stands alone: loaf test last."),
    (["test", "failed", "--max-runtime", "1s"], "failed stands alone: loaf test failed."),
    (["test", "failed", "--badges"], "--badges counts whole parts, so it does not take failed."),
    (["test", "lotse", "--badges"], "--badges counts whole parts, so it takes only part words, without groups, test names "
                                    "or runtime options."),
    (["test", "--badges", "--max-total-runtime", "5min"], "--badges counts whole parts, so it takes only part words, "
                                                          "without groups, test names or runtime options."),
    (["test", "docker", "--check-deps"], "--check-deps reports every part; it takes no words, --full or runtime options."),
    (["test", "--full", "--check-deps"], "--check-deps reports every part; it takes no words, --full or runtime options."),
    (["test", "last", "--full"], "last stands alone: loaf test last."),
    (["test", "docker", "docker"], "Specify each test part once per operation."),
    (["test", "--max-runtime", "5 parsecs"], "argument --max-runtime: '5 parsecs': expected a number with ms, s, min or "
                                             "h, such as 500ms, 0.5s, 5min or 1h"),
    (["test", "--min-runtime", "-1s"], "argument --min-runtime: expected one argument"),
    (["test", "--max-total-runtime", "nan"], "argument --max-total-runtime: 'nan': expected a number with ms, s, min or "
                                             "h, such as 500ms, 0.5s, 5min or 1h"),
    (["status", "--docker-project"], "unrecognized arguments: --docker-project"),
    (["online"], "loaf online is now loaf run online."),
    (["test", "baseline", "slow"], "The test part slow is now extended: loaf test extended."),
    (["bogus"], f"argument mode: invalid choice: 'bogus' (choose from {', '.join(cli.COMMAND_HELP)})"),
    (["setup", "terminal-server-key"], "setup part terminal-server-key is gone: the first 'loaf run' creates every secret, "
                                       "and 'loaf secrets renew NAME' replaces one."),
    (["setup", "docker-deps"], "setup part docker-deps is now docker."),
    (["setup", "link-docker-project"], cli.NO_DOCKER_PROJECT),
    (["integration", "bogus"], f"invalid choice for integration. Choose from {', '.join(cli.INTEGRATION_HELP)}."),
    (["integration", "systemd", "tether"], f"invalid choice for integration. Choose from {', '.join(cli.INTEGRATION_HELP)}."),
    (["docker", "bogus"], "invalid docker command. Use ps, rm or prune."),
    (["docker", "ps", "x"], "docker ps takes no arguments. See 'loaf docker ps --help'."),
    (["docker", "rm", "container"], "docker rm knows no type container. Did you mean containers?"),
    (["completion", "bogus"], "invalid completion command. Use install, remove or print."),
    (["stop", "last"], "last repeats the most recent run on its own: loaf run last."),
    (["run", "last", "chat"], "last repeats the most recent run on its own: loaf run last."),
    (["stop", "online"], "stop takes services, not a mode. Use 'loaf stop chat', or switch the mode with 'loaf run online' "
                         "or 'loaf run offline'."),
    (["run", "online", "offline"], f"run takes either online or offline, or services: {SERVICES}."),
    (["run", "bogus"], f"run knows no service bogus. Choose from {SERVICES}."),
    (["build", "bogus"], f"build knows no image bogus. Choose from {IMAGES}."),
    (["config", "bogus"], "invalid config command. Use list, export, import."),
    (["config", "list", "x"], "config list takes no arguments. See 'loaf config list --help'."),
    (["secrets", "renew"], "secrets takes no arguments, derive, encrypt, renew NAME or remove NAME. See 'loaf secrets --help'."),
    (["research", "bogus"], f"invalid research command. Use {', '.join(cli.RESEARCH_HELP)}."),
    (["research", "keep", "a"], "research keep takes NAME VERSION. See 'loaf research keep --help'."),
    (["research", "list", "a"], "research list takes no arguments. See 'loaf research list --help'."),
    (["package", "--reset-version-counter", "binary"], "Use --reset-version-counter without package targets or build options."),
    (["package", "-binary", "-debian"], "No package targets selected."),
    (["model", "bogus"], f"invalid model command. Use {', '.join(cli.MODEL_HELP)}."),
    (["model", "rename", "a"], "model rename takes NAME NEW. See 'loaf model rename --help'."),
    (["download", "mcpo", "--models-file", "@/models.ini"], "--models-file requires the models part of download."),
    (["inspect", "a", "b"], "inspect takes one PATH. See 'loaf inspect --help'."),
    (["status", "extra"], "Unexpected arguments for status. See 'loaf status --help'."),
    (["status", "tether"], "Use the integration name with loaf integration."),
    (["--version", "status"], "--version takes no command. Use loaf version for the installation details."),
    (["integration"], f"integration requires a name: {', '.join(cli.INTEGRATION_HELP)}."),
    (["docker"], "docker requires a command: ps, rm or prune."),
    (["completion"], "completion requires a command: install, remove or print."),
    (["research"], f"research requires a command: {', '.join(cli.RESEARCH_HELP)}."),
    (["model"], f"model requires a command: {', '.join(cli.MODEL_HELP)}."),
)

# Option errors before the settings are read.
OPTION_ERRORS = (
    (["model", "import", "p"], "model import requires --as NAME, the name of the new model."),
    (["model", "export", "n"], "model export requires --to DIR, a new or empty folder."),
    (["model", "list", "--to", "@/out"], "--to is only supported by model export."),
    (["status", "--as", "n"], "--as is only supported by research export, model import and model download."),
    (["setup", "--yes"], "--yes is only supported by export and import. Setup replaces files with --force."),
    (["model", "list", "--research"], "--research is only supported by model rename and model rm."),
    (["status", "--no-cache"], "--no-cache is only supported by build and upgrade."),
    (["secrets", "--dry-run"], "--dry-run and --yes are only supported by secrets renew, remove and derive."),
    (["secrets", "derive", "--password-stdin"], "secrets derive with --password-stdin cannot ask. Add --yes."),
    (["export", "--password-stdin"], "export with --password-stdin cannot ask. Add --yes."),
    (["export", "--password-stdin", "--no-encrypt", "--yes"], "--password-stdin encrypts the export. Omit --no-encrypt."),
    (["export", "--remove", "--archive", "x", "--password-stdin"], "--remove needs no password. Omit --password-stdin."),
    (["import", "--archive", "-", "--password-stdin"], "Standard input cannot hold both the archive and the password. Omit --password-stdin in a "
     "terminal, or save the archive to a file first."),
    (["export", "--verify", "--encrypt"], "--encrypt is only supported when creating an export."),
    (["secrets", "renew", "x", "--password-stdin"], "secrets renew needs no password. Omit --password-stdin."),
    (["secrets", "remove", "x", "--password-stdin"], "secrets remove needs no password. Omit --password-stdin."),
    (["status", "--yes"], "--yes is only supported by export, import, model rm, secrets renew, secrets derive and research ui-account --remove."),
    (["status", "--remove"], "--remove is only supported by research ui-account and export."),
    (["export", "--remove"], "export --remove takes the folder as --archive NAME, without types and --verify. 'loaf inspect' "
                             "lists the exports."),
    (["research", "ui-account", "n", "--dry-run"], "research ui-account changes only Luntu's accounts. Omit --dry-run."),
    (["research", "list", "--dry-run"], "research list has no preview. Omit --dry-run."),
    (["status", "--account", "a"], "--file and --field are only supported by research api, --account also by research jobs, "
                                   "wait and cancel."),
    (["research", "ui-account", "--rename", "z"], "research ui-account needs the NAME of the account to change."),
    (["status", "--rename", "z"], "--role, --rename, --block and --unblock are only supported by research ui-account."),
    (["research", "ui-account", "n", "--block", "--remove"], "--remove deletes the account. Omit the other changes."),
    (["research", "export", "c", "--dataset", "d"], "--dataset is not supported by research export."),
    (["research", "export", "c"], "research export requires --as CHAT, the name of the new Ollama chat model."),
    (["research", "measure", "e"], "research measure requires --dataset FILE from research/datasets/ of a settings layer."),
    (["docker", "rm"], "docker rm requires one or more types (all, containers, images, volumes or networks), or names from "
                       "'loaf docker ps'."),
    (["status", "--cache"], "--cache is only supported by docker prune."),
    (["docker", "ps", "--dry-run"], "docker ps changes nothing. Omit --dry-run."),
    (["status", "--force"], "--force is only supported by setup, docker rm, docker prune and clean --full."),
    (["import", "config", "--delete"], "--delete applies to the models type of import."),
    (["status", "--no-remove-containers"], "--no-remove-containers is only supported by stop."),
    (["status", "--verify"], "--verify is only supported by export."),
    (["export", "models", "--verify"], "--verify checks the whole archive. Omit the types."),
    (["status", "--sha256", "a" * 64], "--sha256 is only supported by import and export --verify."),
    (["export", "--verify", "--yes"], "--verify changes nothing. Omit --yes."),
    (["status", "--no-terminal-server"], "--no-terminal-server is only supported when creating an export."),
    (["status", "--no-mcpo"], "--no-mcpo is only supported when creating an export."),
    (["status", "--no-web-search"], "--no-web-search is only supported when creating an export."),
    (["status", "--replace"], "--replace is only supported by import."),
    (["status", "--delete"], "--delete is only supported by import, for the models type."),
    (["stop", "--cpu"], "--cpu is only supported by run, restart, status and integration systemd."),
    (["test", "--cpu"], "--cpu is only supported by run, restart, status and integration systemd. loaf test cpu runs the "
                        "CPU workflows."),
    (["status", "--max-runtime", "1s"], "--max-runtime is only supported by test."),
    (["status", "--max-total-runtime", "1s"], "--max-total-runtime is only supported by test."),
    (["status", "--mode", "last"], "--mode is only supported by integration systemd."),
    (["status", "--with-apt-repos"], "--with-apt-repos is only supported by build and upgrade."),
    (["status", "--badges"], "--badges is only supported by test."),
    (["status", "--check-deps"], "--check-deps is only supported by test."),
    (["test", "--check-deps", "--badges"], "--check-deps does not run tests, so it cannot update badges."),
    (["test", "--dry-run", "--badges"], "--dry-run runs no tests, so it cannot update badges."),
    (["status", "--fresh-runtimes"], "--fresh-runtimes is only supported by test."),
    (["test", "--dry-run", "--fresh-runtimes"], "--fresh-runtimes needs a test run; --dry-run and --check-deps measure "
                                                "nothing."),
    (["test", "--check-deps", "--fresh-runtimes"], "--fresh-runtimes needs a test run; --dry-run and --check-deps "
                                                   "measure nothing."),
    (["test", "-vv", "--fresh-runtimes"], "-vv measures no runtimes, so it does not take --fresh-runtimes; use -v."),
    (["status", "--full"], "--full is only supported by clean and test."),
    (["status", "--full-licenses"], "--full-licenses is only supported by package."),
    (["status", "--default-config-dir", "@"], "--default-config-dir is only supported by package."),
    (["status", "--reset-version-counter"], "--reset-version-counter is only supported by package."),
    (["status", "--models-file", "@/m.ini"], "--models-file is supported by download, model, integration continue and "
                                             "integration kilo."),
    (["status", "--backup-dir", "@"], "--backup-dir is only supported by export and import."),
    (["status", "--with-project"], "--with-project is only supported by import."),
    (["version", "--dry-run"], "Unexpected option for version. See 'loaf version --help'."),
    (["test", "--namespace", "x"], "test supports --system, --project-dir, --config-dir, -v, --dry-run, the runtime "
                                   "options, --badges, --fresh-runtimes and --check-deps."),
    (["setup", "--force"], SETUP_FORCE),
    (["status", "--config-dir", "@/missing"], "Configuration directory does not exist: @/missing."),
    (["status", "--repository-dir", "@/r"], "--repository-dir requires the setup part apt-repository."),
    (["import", "--backup-dir", "@", "--archive", "@/x"], "Use either --backup-dir or --archive."),
    (["status", "--archive", "@/x"], "--archive is for standalone setup, import, export --verify or export --remove."),
)

# Errors that need the settings: export types, download parts and late option checks.
SETTINGS_ERRORS = (
    (["export", "terminals", "--no-terminal-server"], "--no-terminal-server leaves out the terminals type. Omit one of them."),
    (["export", "tools", "--no-mcpo"], "--no-mcpo leaves out the tools type. Omit one of them."),
    (["download", "mcpo"], "The mcpo download part requires the MCP tools. Switch them on in Luntu under Configuration, General."),
    (["status", "--wait-timeout", "5"], "--wait-timeout is only supported by commands that start services."),
    (["status", "--namespace", "Bad_Name!"], "--namespace: expected a lowercase Compose name other than latest within "
                                              "Docker's tag length limit (e.g. v1-2-3)."),
    (["integration", "nginx", "--dry-run"], "integration nginx prints a configuration. Omit --dry-run and --namespace."),
    (["setup", "config", "--namespace", "x"], "setup prepares the checkout and host. Omit --namespace."),
)

# When two errors apply, the earlier check decides.
PRECEDENCE = (
    (["bogus", "--link-docker-project"], cli.NO_DOCKER_PROJECT),
    (["status", "extra", "--version"], "Unexpected arguments for status. See 'loaf status --help'."),
    (["status", "extra", "--help"], "Unexpected arguments for status. See 'loaf status --help'."),
    (["model", "import", "p", "--to", "@/out"], "model import requires --as NAME, the name of the new model."),
    (["status", "--cache", "--force"], "--cache is only supported by docker prune."),
    (["export", "--verify", "--yes", "--no-mcpo"], "--verify changes nothing. Omit --yes."),
    (["status", "--wait-timeout", "5", "--backup-dir", "@"], "--backup-dir is only supported by export and import."),
    (["setup", "docker-deps", "terminal-server-key"], "setup part docker-deps is now docker."),
    (["research", "ui-account", "--rename", "z", "--remove"], "research ui-account needs the NAME of the account to change."),
    (["status", "--archive", "@/x", "--backup-dir", "@"], "--backup-dir is only supported by export and import."),
    (["import", "config", "--delete", "--replace"], "--delete applies to the models type of import."),
    (["test", "--dry-run", "--badges", "--check-deps"], "--check-deps does not run tests, so it cannot update badges."),
)


# Every parser error that a project can reach, with its exact message.
class ParserErrorTests(DispatchTestCase):
    def test_operand_errors(self):
        for arguments, message in OPERAND_ERRORS:
            self.assert_error(arguments, message)

    def test_option_errors(self):
        for arguments, message in OPTION_ERRORS:
            self.assert_error(arguments, message)

    def test_errors_that_read_the_settings(self):
        for arguments, message in SETTINGS_ERRORS:
            self.assert_error(arguments, message)

    def test_the_earlier_check_decides(self):
        for arguments, message in PRECEDENCE:
            self.assert_error(arguments, message)

    # A rejected command leaves the project directory as it was.
    def test_rejected_commands_change_no_files(self):
        before = sorted(self.root.rglob("*"))
        for arguments, message in (*OPERAND_ERRORS[:5], *OPTION_ERRORS[:5], *SETTINGS_ERRORS[:3]):
            self.assert_error(arguments, message)
        self.assertEqual(sorted(self.root.rglob("*")), before)

    def test_no_command(self):
        self.assert_error([], "A command is required. See 'loaf --help'.")

    def test_option_conflicts_without_a_project(self):
        self.assert_error(["status", "--system", "--config-dir", "@"],
                          "--system selects the installed deployment. Omit --project-dir and --config-dir.", project=False)
        self.assert_error(["import", "--with-project", "--system"],
                          "--with-project selects the current directory. Omit --system and --project-dir.", project=False)

    # A folder without settings needs setup first; setup itself creates it only once the checks pass.
    def test_a_folder_without_settings_is_no_project(self):
        empty = self.root / "empty"
        empty.mkdir()
        code, _, errors = self.run_cli("status", "--project-dir", str(empty), project=False)
        self.assertEqual(code, 2)
        self.assertIn(f"loaf: error: {empty} has no settings in {empty / 'config'}. Select a project with --project-dir PATH",
                      errors)
        missing = self.root / "new"
        self.assert_error(["setup", "--force", "--project-dir", str(missing)], SETUP_FORCE, project=False)
        self.assertFalse(missing.exists())

    def test_tests_need_a_tests_directory(self):
        code, _, errors = self.run_cli("test")
        self.assertEqual(code, 2)
        self.assertIn(f"loaf: error: No tests directory at {self.project / cli.TESTS_DIR}. ", errors)

    def test_an_invalid_test_job_count(self):
        (self.project / cli.TESTS_DIR).mkdir(parents=True)
        with patch.dict(os.environ, LOAF_TEST_JOBS="zero"), patch("loaf.cli.subprocess.run") as run:
            code, _, errors = self.run_cli("test")
        self.assertEqual(code, 2)
        self.assertIn("loaf: error: LOAF_TEST_JOBS: ", errors)
        run.assert_not_called()


# Early exits that are not parser errors.
class EarlyExitTests(DispatchTestCase):
    def test_version_and_help(self):
        code, output, _ = self.run_cli("--version", project=False)
        self.assertEqual((code, output), (0, f"loaf {cli.assets.release_version()}\n"))
        code, output, _ = self.run_cli("research", "keep", "--help")
        self.assertEqual(code, 0)
        self.assertIn("research keep", output)
        # help COMMAND is COMMAND --help, and the backup alias shows its own name.
        self.assertEqual(self.run_cli("help", "status")[:2], self.run_cli("status", "--help")[:2])
        self.assertEqual(self.run_cli("backup", "--help")[0], 0)

    def test_a_missing_system_deployment(self):
        with patch("loaf.cli.assets.system_directories", return_value=(self.root / "etc", self.root / "missing")):
            code, _, errors = self.run_cli("status", "--system", project=False)
        self.assertEqual(code, 1)
        self.assertEqual(errors, f"Error: The system deployment directory {self.root / 'missing'} is missing. Install the "
                                 "Debian package, or omit --system.\n")

    # LCH-2: root changes a project of another user only with --allow-root; previews and read-only commands run.
    def test_a_project_of_another_user(self):
        with patch("loaf.cli.foreign_owner", return_value=4321), patch("loaf.cli.stop_command", return_value=0) as stop, \
                patch("loaf.cli.status_command", return_value=0) as status:
            code, _, errors = self.run_cli("stop")
            self.assertEqual(code, 1)
            self.assertTrue(errors.startswith(f"Error: {self.project} belongs to UID 4321. "), errors)
            stop.assert_not_called()
            self.assertEqual(self.run_cli("stop", "--allow-root")[0], 0)
            self.assertEqual(self.run_cli("stop", "--dry-run")[0], 0)
            self.assertEqual(self.run_cli("status")[0], 0)
        self.assertEqual(stop.call_count, 2)
        status.assert_called_once()

    def test_a_failed_signature_check_ends_first(self):
        with patch("loaf.signing.check", return_value=False) as check:
            output, errors = io.StringIO(), io.StringIO()
            with redirect_stdout(output), redirect_stderr(errors):
                code = cli.run_command(["bogus", "--project-dir", str(self.project)], self.journal, "code")
        self.assertEqual((code, errors.getvalue()), (1, ""))
        check.assert_called_once_with("code", project=self.project, config_dir=None, system=False)


# What each command calls, with the parsed operands.
class DispatchTests(DispatchTestCase):
    def assert_dispatch(self, target, arguments, code=0):
        with patch(f"loaf.cli.{target}", return_value=code) as command:
            result = self.run_cli(*arguments)
        self.assertEqual(result[0], code, result[2])
        command.assert_called_once()
        return command.call_args

    def test_services(self):
        call = self.assert_dispatch("start_command", ["run", "chat", "ollama", "chat"])
        self.assertEqual(call.args[3], ("chat", "ollama"))
        self.assertEqual(call.args[1].namespace, f"loaf-{NAMESPACE}")
        self.assertEqual(call.args[1].project_dir, self.project)
        self.assertEqual(self.assert_dispatch("start_command", ["restart", "--wait-timeout", "7"]).kwargs, {"timeout": 7})
        call = self.assert_dispatch("stop_command", ["stop", "webui", "--no-remove-containers"])
        self.assertEqual((call.args[3], call.kwargs), (("webui",), {"remove_containers": False}))
        self.assertEqual(self.assert_dispatch("build_command", ["upgrade", "luntu"]).args[3], ("luntu",))

    def test_status_plans_the_status_step(self):
        call = self.assert_dispatch("status_command", ["status"])
        self.assertEqual(call.kwargs["steps"], cli.plan("status"))

    def test_config_and_secrets(self):
        self.assertEqual(self.assert_dispatch("config_command", ["config", "list"]).args[3], ["list"])
        self.assertEqual(self.assert_dispatch("secrets_command", ["secrets", "renew", "key"]).args[3], ["renew", "key"])

    def test_research_and_models(self):
        self.assert_dispatch("research_jobs", ["research", "jobs"])
        self.assertEqual(self.assert_dispatch("research_wait", ["research", "wait", "3"]).args[2], "3")
        self.assertEqual(self.assert_dispatch("keep_command", ["research", "keep", "a", "2"]).args[3:], ("a", "2"))
        self.assertEqual(self.assert_dispatch("research_api", ["research", "api", "GET", "/x"]).args[2], ["GET", "/x"])
        self.assert_dispatch("model_list_command", ["model", "list"])
        self.assertEqual(self.assert_dispatch("model_rename_command", ["model", "rename", "a", "b"]).args[3:], ("a", "b"))

    def test_docker(self):
        call = self.assert_dispatch("docker_resources", ["docker", "rm", "containers", "--force"])
        self.assertEqual(call.args[:2], ("rm", ("containers",)))
        self.assertTrue(call.kwargs["force"])
        self.assertEqual(self.assert_dispatch("remove_named_resources", ["docker", "rm", "a", "b", "a"]).args[0], ("a", "b"))
        self.assertTrue(self.assert_dispatch("prune_resources", ["docker", "prune", "--cache"]).kwargs["cache"])

    def test_projectless_and_package(self):
        call = self.assert_dispatch("projectless_command", ["completion", "print"])
        self.assertEqual(call.kwargs, {"completion_command": "print", "docs_name": None, "inspect_path": None,
                                       "unexpected": False})
        call = self.assert_dispatch("package_or_clean_command", ["package", "-debian"])
        self.assertEqual(call.kwargs["targets"], ("binary",))
        self.assertEqual(call.kwargs["project_dir"], self.project)

    def test_setup_parts(self):
        call = self.assert_dispatch("setup_command", ["setup", "config", "--force"])
        self.assertEqual(call.args[2], ("config",))
        self.assertEqual(call.kwargs["named"], {"config"})

    def test_printing_integrations(self):
        code, output, _ = self.run_cli("integration", "tether")
        self.assertEqual((code, output), (0, cli.integrations.TETHER_INSTRUCTIONS))
        if cli.sys.platform == "linux":
            code, output, _ = self.run_cli("integration", "systemd", "--mode", "chat")
            self.assertEqual(code, 0)
            self.assertIn("[Unit]", output)

    # The test runner gets the selection as one JSON argument and never the caller's terminal.
    def test_the_test_command_runs_a_child(self):
        (self.project / cli.TESTS_DIR).mkdir(parents=True)
        with patch("loaf.cli.subprocess.run") as run:
            run.return_value.returncode = 3
            code, _, _ = self.run_cli("test")
        self.assertEqual(code, 3)
        self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertFalse(any(name.startswith("RUN_") and name.endswith("_TESTS") for name in run.call_args.kwargs["env"]
                             if name not in os.environ))
        self.assertEqual(run.call_args.args[0][-8], str(self.project / cli.TESTS_DIR))
        self.assertEqual(run.call_args.args[0][-2], str(self.project / "data/runtimes.json"))
        self.assertEqual(json.loads(run.call_args.args[0][-1]), {
            "parts": ["baseline"], "groups": [], "names": [], "failed": False, "dry_run": False, "full": False,
            "fresh_runtimes": False, "min_runtime": None, "max_runtime": None, "max_total_runtime": None})

    # Words sort into parts, groups and test names; a test name alone selects every part.
    def test_test_words_become_the_selection(self):
        (self.project / cli.TESTS_DIR).mkdir(parents=True)
        cases = (
            (["all", "-power-loss", "lotse", "--max-total-runtime", "5min", "--dry-run"],
             {"parts": [part for part in cli.testgroups.PART_NAMES if part != "power-loss"], "groups": ["lotse"],
              "names": [], "max_total_runtime": 300.0, "dry_run": True}),
            (["tests.test_config.ConfigTests", "test_debian"],
             {"parts": list(cli.testgroups.PART_NAMES), "names": ["test_config.ConfigTests", "test_debian"]}),
            (["+docker", "extended", "--min-runtime", "500ms", "--max-runtime", "0.1h"],
             {"parts": ["extended", "docker"], "min_runtime": 0.5, "max_runtime": 360.0}),
            (["failed"], {"parts": list(cli.testgroups.PART_NAMES), "failed": True, "full": False}),
            (["power-loss", "browser", "--full"], {"parts": ["browser", "power-loss"], "full": True}),
            (["failed", "--full"], {"failed": True, "full": True}),
            (["power-loss", "--fresh-runtimes", "-v"], {"parts": ["power-loss"], "fresh_runtimes": True}),
        )
        for words, expected in cases:
            with self.subTest(words=words), patch("loaf.cli.subprocess.run") as run:
                run.return_value.returncode = 0
                self.assertEqual(self.run_cli("test", *words)[0], 0)
                selection = json.loads(run.call_args.args[0][-1])
                self.assertEqual({key: selection[key] for key in expected}, expected)

    # Runtime limits alone start from every part that this host can run, and name the parts they leave out.
    def test_runtime_limits_alone_leave_out_the_parts_this_host_lacks(self):
        (self.project / cli.TESTS_DIR).mkdir(parents=True)
        statuses = [cli.testdeps.SuiteStatus(suite, () if suite.key in ("docker", "network") else ("x",))
                    for suite in cli.testdeps.SUITES]
        with patch("loaf.cli.subprocess.run") as run, patch.object(cli.testdeps, "check", return_value=statuses):
            run.return_value.returncode = 0
            code, _, errors = self.run_cli("test", "--max-runtime", "500ms")
        self.assertEqual(code, 0, errors)
        self.assertEqual(json.loads(run.call_args.args[0][-1])["parts"], ["baseline", "extended", "docker", "network"])
        self.assertIn("Leaving out the parts cpu, gpu, browser, power-loss, whose prerequisites are missing", errors)

    # last repeats the most recent selection with words or runtime options; a plain run does not replace it.
    def test_last_repeats_the_most_recent_selection(self):
        (self.project / cli.TESTS_DIR).mkdir(parents=True)
        with patch("loaf.cli.subprocess.run") as run:
            run.return_value.returncode = 0
            code, _, errors = self.run_cli("test", "last")
            self.assertEqual(code, 2)
            self.assertIn("There is no earlier loaf test with words or runtime options to repeat.", errors)
            for words in (["docker", "test_config", "--max-total-runtime", "2min"], [], ["failed"]):
                self.assertEqual(self.run_cli("test", *words)[0], 0)
            code, _, errors = self.run_cli("test", "last")
        self.assertEqual(code, 0, errors)
        self.assertIn("Repeating loaf test docker test_config --max-total-runtime 120s", errors)
        self.assertEqual({key: value for key, value in json.loads(run.call_args.args[0][-1]).items()
                          if key in ("parts", "names", "max_total_runtime")},
                         {"parts": ["docker"], "names": ["test_config"], "max_total_runtime": 120.0})
        # --full is part of the selection that last repeats.
        with patch("loaf.cli.subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertEqual(self.run_cli("test", "power-loss", "--full")[0], 0)
            code, _, errors = self.run_cli("test", "last")
        self.assertEqual(code, 0, errors)
        self.assertIn("Repeating loaf test power-loss --full", errors)
        self.assertTrue(json.loads(run.call_args.args[0][-1])["full"])


# Failures of the dispatched command: their exit status and what the activity list records.
class FailureTests(DispatchTestCase):
    def fail_with(self, target, error, *arguments):
        with patch(f"loaf.cli.{target}", side_effect=error):
            return self.run_cli(*arguments)

    def test_errors_end_with_status_one(self):
        code, _, errors = self.fail_with("start_command", OSError("disk full"), "run")
        self.assertEqual((code, errors, self.journal.error), (1, "Error: disk full\n", "disk full"))

    def test_docker_failures(self):
        with patch("loaf.cli.command_failure", return_value=7) as failure:
            code, _, _ = self.fail_with("stop_command", subprocess.CalledProcessError(4, ["docker"]), "stop")
        self.assertEqual((code, self.journal.error), (7, "A Docker command failed (exit 4)."))
        failure.assert_called_once_with(ANY)

    def test_interruptions(self):
        code, _, errors = self.fail_with("build_command", KeyboardInterrupt(), "build")
        self.assertEqual((code, errors, self.journal.error), (130, "Interrupted.\n", "interrupted"))
        interrupt = KeyboardInterrupt()
        interrupt.number = 15
        self.assertEqual(self.fail_with("build_command", interrupt, "build")[0], 143)
        self.assertEqual(self.fail_with("docker_resources", KeyboardInterrupt(), "docker", "rm", "all")[0], 130)
        (self.project / cli.TESTS_DIR).mkdir(parents=True)
        with patch("loaf.cli.subprocess.run", side_effect=KeyboardInterrupt()):
            self.assertEqual(self.run_cli("test")[0], 130)

    def test_docker_command_errors(self):
        code, _, errors = self.fail_with("docker_resources", ValueError("bad"), "docker", "rm", "all")
        self.assertEqual((code, errors, self.journal.error), (1, "Error: bad\n", "bad"))
        with patch("loaf.cli.command_failure", return_value=5):
            code, _, _ = self.fail_with("prune_resources", subprocess.CalledProcessError(1, ["docker"]), "docker", "prune")
        self.assertEqual((code, self.journal.error), (5, "Docker refused the removal."))

    # Without an export, import ends before it asks or changes anything.
    def test_import_without_an_export(self):
        with patch("loaf.cli.confirm_transfer") as confirm:
            code, _, errors = self.run_cli("import")
        self.assertEqual(code, 1)
        self.assertTrue(errors.startswith("Error: No export found in "), errors)
        confirm.assert_not_called()


# The Docker socket proxies stop and start with the service that they serve.
class ProxyServiceTests(unittest.TestCase):
    # A disabled terminal server also stops its proxy; an enabled one starts it through depends_on only.
    def test_the_terminal_proxy_stops_with_the_terminal_server(self):
        for mode in cli.SERVING:
            stop, start = cli.plan(mode, terminal_server=False)[:2]
            self.assertIn(deployment.TERMINAL_SERVICE, stop.arguments)
            self.assertIn(deployment.TERMINAL_PROXY_SERVICE, stop.arguments)
            self.assertNotIn(deployment.TERMINAL_PROXY_SERVICE, start.arguments)
            stop, start = cli.plan(mode, terminal_server=True)[:2]
            self.assertNotIn(deployment.TERMINAL_PROXY_SERVICE, stop.arguments)
            self.assertNotIn(deployment.TERMINAL_SERVICE, stop.arguments)
            self.assertIn(deployment.TERMINAL_SERVICE, start.arguments)
            self.assertNotIn(deployment.TERMINAL_PROXY_SERVICE, start.arguments)

    # The guard starts Luntu, for example after a changed setting, but never itself: it would end in the middle.
    def test_the_guard_starts_luntu_without_itself(self):
        for guard in (True, False):
            for recreate in (True, False):
                with self.subTest(guard=guard, recreate=recreate), patch.object(luntu, "in_guard", return_value=guard):
                    names = luntu.start_step(wait_timeout=5, recreate=recreate).arguments
                    self.assertIn(deployment.UI_SERVICE, names)
                    for name in (deployment.GUARD_SERVICE, deployment.GUARD_PROXY_SERVICE):
                        self.assertEqual(name in names, not guard)

    # From Luntu's page the guard renews a key: it recreates neither itself nor its own Docker connection.
    def test_a_renewal_in_the_guard_keeps_the_guard_and_its_proxy(self):
        secret = luntu.SECRET["luntu-gate-key"]
        scope = SimpleNamespace(project_dir=Path("/nonexistent"), namespace=f"loaf-{NAMESPACE}",
                                settings=SimpleNamespace(wait_timeout=5))
        compose = Mock()
        args = SimpleNamespace(dry_run=False, yes=True, verbose=0)
        with patch.object(luntu, "in_guard", return_value=True), patch.object(cli, "require_luntu"), \
                patch.object(cli, "running_services", return_value=set(services.expand(secret.services))), \
                patch.object(cli, "project_lock", return_value=nullcontext()), patch.object(cli, "connect"), \
                patch.object(luntu, "file_store"), patch.object(cli, "service_plan", return_value=[]), \
                patch.object(cli, "serves_on_cpu", return_value=False), redirect_stdout(io.StringIO()):
            self.assertEqual(cli.renew_secret(args, scope, compose, "luntu-gate-key"), 0)
        step = compose.execute.call_args_list[0].args[0].arguments
        self.assertIn("--force-recreate", step)
        self.assertIn(deployment.GATE_SERVICE, step)
        self.assertNotIn(deployment.GUARD_SERVICE, step)
        self.assertNotIn(deployment.GUARD_PROXY_SERVICE, step)


# A host without Docker, or without its Compose plugin, gets a message that says what to install.
class MissingDockerTests(unittest.TestCase):
    def test_a_missing_client_names_the_setup_command(self):
        missing = FileNotFoundError(2, "No such file or directory", "docker")
        self.assertIn("loaf setup docker", cli.failure_text(missing))
        self.assertIn("config.ini", cli.failure_text(FileNotFoundError(2, "No such file or directory", "config.ini")))
        with patch.object(luntu.subprocess, "run", side_effect=missing), \
                patch.object(luntu.shutil, "which", return_value=None), \
                self.assertRaisesRegex(luntu.LuntuError, "Docker is not installed"):
            luntu.require_image("loaf-test", Path("/nonexistent"))

    def test_a_missing_compose_plugin_is_named(self):
        failure = subprocess.CalledProcessError(125, ["docker", "compose", "ps"])
        for installed in (True, False):
            with self.subTest(installed=installed), patch.object(cli, "compose_installed", return_value=installed), \
                    redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(cli.command_failure(failure), 125)
                self.assertEqual("Docker Compose is not installed" in errors.getvalue(), not installed)


if __name__ == "__main__":
    unittest.main()
