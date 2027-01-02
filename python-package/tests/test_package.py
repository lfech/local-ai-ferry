# test_package.py - Installed entry point, cwd selection and unittest delegation.
# Exercise the real virtualenv command in disposable project directories. Fixture
# suites are tiny and separate from this suite, preventing recursive `loaf test`.

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import importlib
import importlib.metadata
import importlib.util
from io import StringIO
import json
from os import environ, terminal_size
from pathlib import Path
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from textwrap import dedent
import unittest
from unittest.mock import patch

from loaf import assets, badges, cli, config, models, testgroups, testing, transfer
from loaf.testgroups import optional
from tests import DATA, ROOT, TESTS_DIR

PIN = 'a' * 40
# No deployment uses this namespace, so its images and volumes do not exist.
NAMESPACE = 'loaf-packagetest'


# --- The installed command must belong to the interpreter running these tests ---
COMMAND = (assets.SYSTEM_LAUNCHER if assets.debian_package() else
           Path(sysconfig.get_path('scripts')) / ('loaf.exe' if sys.platform == 'win32' else 'loaf'))


# Run the installed command in disposable projects.
class ProjectCase(unittest.TestCase):
    # Copy the packaged fixtures with a namespace no host deployment uses.
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        folder = tempfile.TemporaryDirectory(prefix='loaf-package-defaults-')
        cls.addClassCleanup(folder.cleanup)
        defaults = Path(folder.name)
        for name in ('luntu.ini', 'models.ini', 'mcpo.json'):
            shutil.copy(TESTS_DIR / 'fixtures/defaults' / name, defaults / name)
        cli_text = (TESTS_DIR / 'fixtures/defaults/cli.ini').read_text(encoding='utf-8')
        (defaults / 'cli.ini').write_text(
            config.edit_text(cli_text, {('launcher', 'namespace'): NAMESPACE}), encoding='utf-8')
        cls.package_defaults = defaults

    # Run the installed command in a folder and capture its output with isolated packaged defaults.
    def invoke(self, folder, *arguments):
        return subprocess.run(
            [str(COMMAND), *arguments], cwd=folder, capture_output=True, timeout=60,
            env={**environ, "LOAF_PACKAGE_CONFIG_DIR": str(self.package_defaults)},
        )

    # Run with an explicit project directory for Debian packages.
    def invoke_project(self, folder, *arguments):
        if assets.debian_package():
            arguments = ("--project-dir", ".", *arguments)
        return self.invoke(folder, *arguments)

    # Create a disposable project with the default fixtures and a test model. Its own namespace keeps every preview
    # away from the host's default deployment, its images and its volumes.
    def project(self, folder, **settings):
        root = Path(folder)
        (root / 'config').mkdir()
        texts = {name: (TESTS_DIR / 'fixtures/defaults' / name).read_text(encoding='utf-8')
                 for name in ('cli.ini', 'luntu.ini')}
        for key, value in {'namespace': NAMESPACE, **settings}.items():
            matches = [(name, line) for name, text in texts.items()
                       for line in text.splitlines() if line.split('=')[0].strip() == key]
            self.assertEqual(len(matches), 1, key)
            name, line = matches[0]
            texts[name] = texts[name].replace(line + '\n', f'{key} = {value}\n')
        for name, text in texts.items():
            (root / 'config' / name).write_text(text, encoding='utf-8')
        (root / 'config/models.ini').write_text('[models.chat.cwd-selected]\nmodel_gguf = hf.co/test/cwd-selected:Q4_K_M\nrevision_gguf = ' + PIN + '\n', encoding='utf-8')
        return root


# Installed command behaviour, project path selection and unittest delegation (GEN-2, GEN-3, VER-1, OUT-4).
class PackageTests(ProjectCase):
    # Write a tiny unittest package so discovery stays isolated.
    def fixture_suite(self, folder, *, fails=False):
        # A real unittest package lets discovery verify its top-level path without
        # loading the repository's Docker/GPU tests or recursively loading this file.
        tests = Path(folder) / 'python-package/tests'
        tests.mkdir(parents=True)
        (tests/'__init__.py').write_text('', encoding='utf-8')
        (tests/'test_fixture.py').write_text(
            'import sys\n'
            'import unittest\n'
            'class FixtureTests(unittest.TestCase):\n'
            '    def test_example(self):\n'
            '        print("fixture stdout")\n'
            '        print("fixture stderr", file=sys.stderr)\n'
            f'        self.assertTrue({not fails!r})\n'
            '    @unittest.skip("fixture skip")\n'
            '    def test_skipped(self): pass\n', encoding='utf-8',
        )
        return tests

    # --- Distribution registration and the two equivalent CLI entry points ---
    # The distribution is editable and registers exactly one console script.
    def test_distribution_is_editable_and_registers_loaf_without_runtime_dependencies(self):
        distribution = importlib.metadata.distribution('local-ai-ferry')
        entry, = [entry for entry in distribution.entry_points if entry.group == 'console_scripts']
        self.assertEqual(entry.name, 'loaf')
        self.assertIs(entry.load(), cli.main)
        self.assertFalse(distribution.requires)
        if assets.debian_package():
            self.assertEqual(distribution.read_text("INSTALLER").strip(), "debian")
        else:
            self.assertTrue(json.loads(distribution.read_text('direct_url.json'))['dir_info']['editable'])
            self.assertTrue(Path(cli.__file__).resolve().is_relative_to(ROOT/'python-package'/'src'))

    # The installed package ships the repository license files.
    def test_installed_package_contains_repository_license_files(self):
        distribution = importlib.metadata.distribution("local-ai-ferry")
        self.assertEqual(distribution.metadata["License-Expression"], "BSD-3-Clause")
        if assets.debian_package():
            directory = Path("/usr/share/doc/loaf")
            self.assertIn("License: BSD-3-Clause", (directory / "copyright").read_text(encoding="utf-8"))
            if (notices := directory / "THIRD_PARTY_NOTICES.txt").is_file():
                self.assertEqual(notices.read_bytes(), (ROOT / "THIRD_PARTY_NOTICES.txt").read_bytes())
            return
        for name in ("LICENSE.txt", "THIRD_PARTY_NOTICES.txt"):
            with self.subTest(file=name):
                license_file, = [path for path in distribution.files if path.parts[-2:] == ("licenses", name)]
                self.assertEqual(license_file.read_binary(), (ROOT / name).read_bytes())

    # Luntu's license page shows the project license and links every notice of the inventory; a component that the
    # inventory gains needs a row there. Lines that only add a second link to a listed component are named here.
    def test_luntu_license_page_follows_the_repository_license_files(self):
        web = DATA / "docker/luntu/web/src/lib"
        self.assertEqual((web / "license.txt").read_bytes(), (ROOT / "LICENSE.txt").read_bytes())
        listed = (web / "licenses.ts").read_text(encoding="utf-8")
        second = {"https://www.gnu.org/licenses/lgpl-3.0.html", "https://pypi.org/project/mcpo/0.0.21/",
                  "https://cdla.dev/permissive-2-0/",
                  "https://huggingface.co/ibm-granite/granite-4.0-h-350m-GGUF",
                  "https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF",
                  "https://huggingface.co/Qwen/Qwen3-14B-GGUF/blob/main/LICENSE",
                  "https://huggingface.co/Qwen/Qwen2.5-Coder-14B-Instruct-GGUF/blob/main/LICENSE"}
        notices = re.findall(r"https://\S+", (ROOT / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8"))
        self.assertGreater(len(notices), 30)
        self.assertEqual([url for url in notices if url not in second and f"'{url}'" not in listed], [])

    # The file types that Luntu's help page lists are those that the prepare worker accepts.
    def test_luntu_file_support_page_lists_the_prepared_file_types(self):
        spec = importlib.util.spec_from_file_location("loaf_test_route", DATA / "docker/dataprep/route.py")
        route = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(route)
        page = json.loads((DATA / "docker/luntu/web/src/lib/file-types.json").read_text(encoding="utf-8"))
        for kind, accepted in (("documents", route.DOCUMENT_SUFFIXES), ("text", route.TEXT_SUFFIXES)):
            with self.subTest(kind=kind):
                self.assertEqual(sorted(ending for group in page[kind] for ending in group["types"]), sorted(accepted))

    # The Architecture page (About > Architecture) draws the flow from its data alone: every edge is listed at both ends,
    # every node and module that is named exists, no two cells of a band share a place, every module has its status,
    # its result, https sources and the model sizes it helps at, and the Analogy level has a text for the whole,
    # every phase, node, module and pair.
    def test_luntu_architecture_flow_is_consistent(self):
        flow = json.loads((DATA / "docker/luntu/web/src/lib/maths-flow.json").read_text(encoding="utf-8"))
        nodes = {n["id"]: n for n in flow["nodes"]}
        modules = {m["id"]: m for m in flow["modules"]}
        phases = {p["id"] for p in flow["phases"]}
        self.assertEqual(len(nodes), len(flow["nodes"]))
        self.assertEqual(len(modules), len(flow["modules"]))
        for n in flow["nodes"]:
            with self.subTest(node=n["id"]):
                self.assertIn(n["phase"], phases)
                self.assertTrue(n["title"] and n["formula"] and n["details"])
                self.assertIn(n.get("module", "statistics"), modules)
                for side, other in (("inputs", "outputs"), ("outputs", "inputs")):
                    for e in n[side]:
                        self.assertIn(e.get("module", "statistics"), modules)
                        if e["node"] is None:
                            continue
                        self.assertIn(e["node"], nodes)
                        self.assertTrue(any(x["node"] == n["id"] and x.get("module") == e.get("module")
                                            for x in nodes[e["node"]][other]), f"{side} {e} has no other end")
        band_of = {p: b for b in flow["layout"]["bands"] for p in b["phases"]}
        self.assertEqual(set(band_of), phases)
        places = [(band_of[n["phase"]]["id"], tuple(n["pos"])) for n in flow["nodes"]]
        for band in flow["layout"]["bands"]:
            if "loop" in band:
                self.assertIn(band["loop"]["from"], nodes)
                self.assertIn(band["loop"]["to"], nodes)
                places.append((band["id"], tuple(band["loop"]["pos"])))
        self.assertEqual(len(places), len(set(places)), "two cells share a place")
        for band_id, (row, col) in places:
            band = next(b for b in flow["layout"]["bands"] if b["id"] == band_id)
            self.assertTrue(1 <= row <= band["rows"] and 1 <= col <= flow["layout"]["columns"], (band_id, row, col))
        for m in flow["modules"]:
            with self.subTest(module=m["id"]):
                self.assertIn(m["status"], flow["statuses"])
                self.assertTrue(set(m["requires"]) <= set(modules))
                self.assertTrue(m["result"].strip() and m["number"] and m["title"])
                self.assertTrue(all(c["node"] in nodes and c["kind"] in ("maths", "adds", "result") for c in m["changes"]))
                self.assertTrue(all(s["url"].startswith("https://") for s in m["sources"]))
                self.assertEqual(set(m["scale"]), {"helps", "tested", "rating", "source"})
                self.assertIn(m["scale"]["rating"], ("strong", "medium", "weak", "contradicted", "none"))
                self.assertTrue(m["scale"]["helps"].strip() and m["scale"]["source"].startswith("https://"))
        for c in flow["combinations"]:
            self.assertTrue(set(c["modules"]) <= set(modules) and c["verdict"] in ("kept", "worse"))
        self.assertEqual({s["tone"] for s in flow["statuses"].values()} - {"ok", "warn", "muted"}, set())
        self.assertTrue(flow["intro"].strip())
        for group in ("phases", "nodes", "modules", "combinations"):
            for x in flow[group]:
                with self.subTest(analogy=x.get("id") or "+".join(x["modules"])):
                    self.assertTrue(x["analogy"].strip())
                    self.assertTrue(x.get("caveat", "-").strip())

    # Console and module entry points print the same help outside a checkout.
    @optional("extended")
    def test_console_and_module_help_match_outside_checkout(self):
        with tempfile.TemporaryDirectory() as folder:
            console = self.invoke(folder, '--help')
            module = subprocess.run([sys.executable,'-m','loaf','--help'], cwd=folder, capture_output=True)
        self.assertEqual(console.returncode, 0, console.stderr)
        self.assertEqual(module.returncode, 0, module.stderr)
        self.assertEqual(console.stdout, module.stdout)
        self.assertIn(b'usage: loaf', console.stdout)

    # --- Project paths come from cwd for the checkout launcher or from explicit options ---
    # Verbose dry runs print copyable Compose commands.
    def test_verbose_dry_run_prints_copyable_compose_commands(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.project(folder)
            result = self.invoke_project(folder, '-vv', 'run', 'all', '--dry-run')
            self.assertEqual(result.returncode, 0, result.stderr)
            commands = [line for line in result.stdout.splitlines() if line.startswith(b'+ ')]
            # Luntu starts first; all then stops the other profiles and starts the online pair.
            self.assertEqual(len(commands), 5)
            self.assertTrue(all(line.startswith(b'+ ') and b'LOAF_NAMESPACE' in line for line in commands))
            self.assertIn(b'docker', commands[0])
            self.assertIn(b'luntu-guard luntu-ui luntu-gate luntu-runner-proxy luntu-runner', commands[0])
            self.assertTrue(any(b'searxng' in line for line in commands))
            self.assertTrue(any(b'--profile online up' in line for line in commands))
            self.assertTrue(any(b'--no-build' in line for line in commands))
            self.assertTrue(any(b'exec -T open-webui-online python3 -c ' in line for line in commands))
            self.assertFalse((root / 'data/.run.lock').exists())

    # An explicit project directory works from another directory.
    @optional("extended")
    def test_explicit_project_directory_works_from_another_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.project(folder)
            result = self.invoke(ROOT, 'download', '--project-dir', str(root), '--dry-run')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b'hf.co/test/cwd-selected:Q4_K_M', result.stdout)

    # Part selection accepts signed names with options interspersed.
    @optional("extended")
    def test_part_selection_accepts_signed_names_with_interspersed_options(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.project(folder)
            (root / "data/dist").mkdir(parents=True)
            (root / "data/dist/loaf").write_bytes(transfer.EXECUTABLE_HEADER + b"\n__LOAF_PAYLOAD__\n\x1f\x8bfixture")
            result = self.invoke_project(folder, "export", "+project", "--dry-run", "-installers", "--backup-dir", "exports")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b"Contents    config\n", result.stdout)
            result = self.invoke_project(folder, "download", "-mcpo", "--dry-run", "+models")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b"hf.co/test/cwd-selected:Q4_K_M", result.stdout)
            result = self.invoke_project(folder, "setup", "-config", "+docs", "--dry-run")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(b"the model list in effect", result.stdout)
            self.assertIn(b"Write the guides", result.stdout)

    # An explicit models file replaces the project default.
    @optional("extended")
    def test_explicit_model_ini_replaces_the_project_default(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.project(folder)
            (root / 'config/models.ini').write_text('[models.chat.default]\nmodel_gguf = hf.co/test/default:Q4_K_M\nrevision_gguf = ' + PIN + '\n', encoding='utf-8')
            (root / 'other models.ini').write_text('[models.chat.alternate]\nmodel_gguf = hf.co/test/alternate:Q4_K_M\nrevision_gguf = ' + PIN + '\n', encoding='utf-8')
            default = self.invoke_project(folder, 'download', '--dry-run')
            self.assertEqual(default.returncode, 0, default.stderr)
            self.assertIn(b'hf.co/test/default', default.stdout)
            self.assertNotIn(b'hf.co/test/cwd-selected', default.stdout)

            alternate = self.invoke_project(folder, 'download', '--models-file', 'other models.ini', '--dry-run')
            self.assertEqual(alternate.returncode, 0, alternate.stderr)
            self.assertIn(b'hf.co/test/alternate', alternate.stdout)
            self.assertNotIn(b'hf.co/test/default', alternate.stdout)

    # An unusable ini fails before any step runs.
    @optional("extended")
    def test_unusable_ini_fails_before_any_steps(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.project(folder)
            (root / 'config/models.ini').write_text('[models.chat.default]\nmodel_gguf =\n', encoding='utf-8')
            for options, message in (
                ((), b'belong together'),
                (('--models-file', 'missing.ini'), b'Cannot read model list'),
            ):
                with self.subTest(options=options):
                    result = self.invoke_project(folder, 'download', '--dry-run', *options)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn(message, result.stderr)
                    self.assertEqual(result.stdout, b'')
            self.assertFalse((root / 'data/.run.lock').exists())

    # The config directory can be selected independently of the project.
    def test_config_directory_can_be_selected_independently(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.project(folder)
            alternate = root / "custom config"
            alternate.mkdir()
            (alternate / "luntu.ini").write_text("[launcher]\nmodels_file = small.ini\n")
            (alternate / "small.ini").write_text("[models.chat.small]\nmodel_gguf = hf.co/test/small:Q4_K_M\nrevision_gguf = " + PIN + "\nname = Small-Chat\n")
            result = self.invoke(folder, '--config-dir', alternate.name, 'download', '--dry-run')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b'Download chat model small-chat:latest from hf.co/test/small:Q4_K_M at aaaaaaaaaaaa', result.stdout)
            self.assertNotIn(b'cwd-selected', result.stdout)

    # A missing Compose file fails before Docker is touched.
    def test_missing_compose_fails_before_docker(self):
        with tempfile.TemporaryDirectory() as folder:
            result = self.invoke(folder, '--project-dir', '.', 'run', 'offline', '--dry-run')
        self.assertEqual(result.returncode, 2)
        self.assertIn(b'has no settings in', result.stderr)
        self.assertIn(b'--project-dir PATH', result.stderr)
        self.assertIn(b'--system', result.stderr)
        self.assertEqual(result.stdout, b'')

    # A checkout uses the running loaf's Compose and model defaults.
    def test_a_checkout_uses_the_running_loafs_compose_and_model_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            # A checkout counts as a project; its own deployment files never replace those of the running loaf.
            (Path(folder) / 'python-package/src/loaf/data').mkdir(parents=True)
            (Path(folder) / 'python-package/pyproject.toml').touch()
            (Path(folder) / 'python-package/src/loaf/data/compose.yml').write_text('services: {}\n', encoding='utf-8')
            (Path(folder) / 'compose.yml').write_text('services: {}\n', encoding='utf-8')
            result = self.invoke(folder, '--project-dir', '.', '-vv', 'download', '--dry-run')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"--file {DATA / 'compose.yml'}".encode(), result.stdout)
            self.assertIn(models.read(TESTS_DIR / 'fixtures/defaults/models.ini').chat[0].source.encode(),
                          result.stdout)

    # The old Docker project link command no longer exists.
    @optional("extended")
    def test_there_is_no_docker_project_link_to_create(self):
        with tempfile.TemporaryDirectory() as folder:
            for arguments in (('setup', 'link-docker-project'), ('setup', '--link-docker-project')):
                with self.subTest(arguments=arguments):
                    result = self.invoke(folder, *arguments)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn(b"loaf docker ps", result.stderr)
            self.assertEqual(list(Path(folder).iterdir()), [])

    # --- Standard unittest supplies the summary, diagnostics and failure status ---
    # The command prints the unittest summary, skip count and log path.
    def test_test_command_prints_summary_and_skip_count(self):
        with tempfile.TemporaryDirectory() as folder:
            self.fixture_suite(folder)
            result = self.invoke_project(folder, 'test')
            path = Path(folder).resolve() / "data/tests/test.log"
            log = path.read_text(encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'Ran 2 tests', result.stderr)
        self.assertIn(b'OK (skipped=1)', result.stderr)
        self.assertIn(b'Note: real runtime measurements do not exist for 1/1 test cases.', result.stderr)
        self.assertIn(b'Total [##########] 2/2 | 1 ok  1 skipped  0 failed', result.stderr)
        self.assertNotIn(b'Unregistered tests', result.stderr)
        self.assertNotIn(b'test_example', result.stderr)
        self.assertEqual(result.stdout, b'')
        self.assertNotIn(b'fixture stderr', result.stderr)
        self.assertIn(f"Detailed test log at {path}".encode(), result.stderr)
        self.assertIn("FixtureTests.test_example ... PASS", log)
        self.assertIn("FixtureTests.test_skipped ... SKIP (fixture skip)", log)
        self.assertIn("Stdout:\nfixture stdout", log)
        self.assertIn("Stderr:\nfixture stderr", log)
        self.assertIn("Ran 2 tests", log)
        self.assertNotIn("Total [", log)

    # -v and -vv end with the total over all suites, also of suites that ran side by side.
    @optional("extended")
    def test_verbose_reports_end_with_a_total(self):
        with tempfile.TemporaryDirectory() as folder:
            self.fixture_suite(folder)
            for option in ("-v", "-vv"):
                result = self.invoke_project(folder, "test", option)
                self.assertRegex(result.stderr, rb"\nTotal\n  OK \(1 passed, 1 skipped\)\n-+\nRan 2 tests")

        cases = {title: type(title, (unittest.TestCase,), {f"test_{number}": lambda self: None for number in range(2)})
                 for title in ("First", "Second")}
        groups = [(title, unittest.defaultTestLoader.loadTestsFromTestCase(case)) for title, case in cases.items()]
        output = StringIO()
        with tempfile.TemporaryDirectory() as folder, redirect_stderr(output), \
                patch.object(testing, "grouped_suites", return_value=groups), \
                patch.object(testing, "parallel_groups", return_value=[(title, list(group)) for title, group in groups]):
            (Path(folder) / "tests").mkdir()
            (Path(folder) / "tests/__init__.py").touch()
            (Path(folder) / "tests/test_total.py").write_text(
                "import unittest\nclass TotalTests(unittest.TestCase):\n    def test_a(self): pass\n", encoding="utf-8")
            self.assertEqual(testing.run_suite(Path(folder) / "tests", verbose=1, write_badges=False, runtime_dir=folder,
                                               badges_dir=folder, output=testing.TestOutput(output, None), jobs=2), 0)
        # The counter ends its line before the summaries, each of which names its suite.
        self.assertRegex(output.getvalue(), r"Total \[#{10}\] 4/4 [^\n]*\n  First: OK \(2 passed\)\n  Second: OK \(2 passed\)\n"
                                            r"\nTotal\n  OK \(4 passed\)\n")

    # The test log path is configurable.
    @optional("extended")
    def test_test_log_path_can_be_configured(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve() / "project"
            root.mkdir()
            self.fixture_suite(root)
            settings = self.project(root) / "config/cli.ini"
            data = root / "data"
            for path in (Path("reports/last run.log"), root.parent / "outside/test-report.txt"):
                with self.subTest(path=path):
                    settings.write_text(f"[tests]\nlog_file = {path}\n", encoding="utf-8")
                    result = self.invoke_project(root, "test")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(f"Detailed test log at {data / path}".encode(), result.stderr)
                    self.assertIn("FixtureTests.test_example ... PASS", (data / path).read_text(encoding="utf-8"))
                    self.assertFalse((root / "data/tests/test.log").exists())

    # The test worker override must be a positive integer.
    @optional("extended")
    def test_test_jobs_environment_must_be_positive(self):
        with tempfile.TemporaryDirectory() as folder:
            self.fixture_suite(folder)
            for value in ("0", "not-a-number"):
                with self.subTest(value=value), patch.dict(environ, LOAF_TEST_JOBS=value):
                    result = self.invoke_project(folder, "test")
                    self.assertEqual(result.returncode, 2)
                    self.assertIn(b"LOAF_TEST_JOBS", result.stderr)

    # Non-verbose runs reuse timings, keep skips and prune removed cases.
    @optional("extended")
    def test_non_verbose_testing_reuses_timings_keeps_skips_and_prunes_removed_cases(self):
        with tempfile.TemporaryDirectory() as folder:
            tests = self.fixture_suite(folder)
            result = self.invoke_project(folder, "test")
            self.assertEqual(result.returncode, 0, result.stderr)

            timing = Path(folder) / "data/runtimes.json"
            case = "tests.test_fixture.FixtureTests.test_"
            first_times = json.loads(timing.read_text())["tests"]
            self.assertGreaterEqual(first_times[case + "example"]["mean"], 0)
            self.assertEqual(first_times[case + "example"]["runs"], 1)
            self.assertIsNone(first_times[case + "skipped"])

            timing.write_text(json.dumps({"tests": {case + "example": {"mean": 8, "runs": 3}, case + "skipped": 3,
                                                    case + "removed": 4}}))
            log = Path(folder) / "data/tests/test.log"
            log.write_text("Previous test log\n", encoding="utf-8")
            result = self.invoke_project(folder, "test")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b"Total [----------] 0/2 | 0 ok  0 skipped  0 failed | ETA 8s", result.stderr)
            self.assertNotIn("Previous test log", log.read_text(encoding="utf-8"))
            stored = json.loads(timing.read_text())["tests"]
            self.assertAlmostEqual(stored[case + "example"]["mean"], 6, places=1)
            self.assertEqual(stored[case + "example"]["runs"], 4)
            self.assertEqual(stored[case + "skipped"], {"mean": 3})
            self.assertNotIn(case + "removed", stored)
            with (tests / "test_fixture.py").open("a", encoding="utf-8") as fixture:
                fixture.write("    def test_new(self): pass\n")
            result = self.invoke_project(folder, "test")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertRegex(result.stderr, rb"Total \[----------\] 0/3 \| 0 ok  0 skipped  0 failed \| ETA \d+s")
            self.assertIn(b"Note: real runtime measurements do not exist for 1/2 test cases.", result.stderr)
            self.assertIn(case + "new", json.loads(timing.read_text())["tests"])

    # Unmeasured tests get a host-scaled estimate; the runtimes of an older launcher move to runtimes.json.
    @optional("extended")
    def test_unmeasured_tests_get_a_host_scaled_estimate(self):
        with tempfile.TemporaryDirectory() as folder:
            tests = self.fixture_suite(folder)
            (tests / "test_catalog.py").write_text(dedent('''\
                import unittest
                from loaf.testgroups import optional

                @optional("network")
                class CatalogTests(unittest.TestCase):
                    def test_manifest(self): pass
                '''), encoding="utf-8")
            timing = Path(folder) / "data/tests/runtime_measurements.json"
            timing.parent.mkdir(parents=True)
            measured = "tests.test_fixture.FixtureTests.test_example"
            optional = "tests.test_catalog.CatalogTests.test_manifest"
            timing.write_text(json.dumps({measured: 8, optional: None}), encoding="utf-8")

            # The default run leaves the network part out: its test is neither run nor counted, and keeps its entry.
            disabled = self.invoke_project(folder, "test")
            self.assertEqual(disabled.returncode, 0, disabled.stderr)
            self.assertIn(b"Total [----------] 0/2 | 0 ok  0 skipped  0 failed | ETA 8s", disabled.stderr)
            # The launcher before runtimes.json kept the test runtimes in their own file, which the run moves.
            self.assertFalse(timing.exists())
            runtimes_file = Path(folder) / "data/runtimes.json"
            document = json.loads(runtimes_file.read_text(encoding="utf-8"))
            self.assertIsNone(document["tests"][optional])
            # The run replaced the older launcher's bare mean with its own sample. A measured entry of 8 s keeps the
            # host factor that scales the unmeasured test.
            document["tests"][measured] = {"mean": 8, "last": 8, "min": 8, "max": 8, "runs": 3}
            runtimes_file.write_text(json.dumps(document), encoding="utf-8")

            enabled = self.invoke_project(folder, "test", "baseline", "network", "-v")
            repeated = self.invoke_project(folder, "test", "last")
            self.assertEqual(enabled.returncode, 0, enabled.stderr)
            self.assertIn(b"Note: real runtime measurements do not exist for 1/2 test cases.", enabled.stderr)
            self.assertRegex(enabled.stderr, rb"Models and inference \(network\)\n  Suite \[-{10}\] 0/1 .* \| ETA \d+h\d+m")
            self.assertRegex(enabled.stderr, rb"Total \[#{10}\] 3/3 \| 2 ok  1 skipped  0 failed \| ETA 0s")
            self.assertEqual(repeated.returncode, 0, repeated.stderr)
            self.assertNotIn(b"Note: real runtime measurements", repeated.stderr)

    # Overall progress wraps and clears before diagnostics.
    def test_overall_progress_wraps_and_clears_before_diagnostics(self):
        case = unittest.TestCase()
        later = unittest.FunctionTestCase(lambda: None)
        output = StringIO()
        with redirect_stderr(output), patch.object(testing, "get_terminal_size") as size:
            size.return_value = terminal_size((200, 24))
            progress = testing.TestProgress([("first", [case]), ("next", [later])], {})
            progress.terminal = True
            progress.start_group("first")
            self.assertRegex(output.getvalue(),
                             r"ETA \d+s\n  Total \[-{10}\] 0/2 \| 0 ok  0 skipped  0 failed \| ETA \d+s")

            size.return_value = terminal_size((70, 24))
            progress.render(force=True)
            self.assertRegex(output.getvalue(),
                             r"\n  Total \[-{10}\] 0/2 \| 0 ok  0 skipped  0 failed \| ETA \d+s")
            with progress.diagnostic_output():
                output.write("failure details\n")
            self.assertTrue(output.getvalue().endswith("\r\x1b[2K\x1b[1A\r\x1b[2Kfailure details\n"))

            progress.finish_test(case.id(), "FAIL")
            progress.finish_group()
            self.assertRegex(output.getvalue(),
                             r"1 failed \| ETA \d+s\n  Total \[#{5}-{5}\] 1/2 \| 0 ok  0 skipped  1 failed \| ETA \d+s\n")

    # Narrow terminals wrap the long status lines into in-place rows instead of printing them again every second.
    def test_progress_fits_narrow_terminals_without_repeating_status_lines(self):
        case = unittest.TestCase()
        later = unittest.FunctionTestCase(lambda: None)
        output = StringIO()
        with redirect_stderr(output), patch.object(testing, "get_terminal_size") as size:
            size.return_value = terminal_size((60, 24))
            progress = testing.TestProgress([("first", [case]), ("next", [later])], {})
            progress.terminal = True
            progress.start_group("first")
            first = output.getvalue()
            rows = first.count("\n") + 1
            self.assertGreater(rows, 2)
            self.assertFalse(first.endswith("\n"))
            self.assertEqual(progress.display, (rows, 60))
            for row in first.splitlines():
                self.assertLess(len(row), 60)

            progress.render(force=True)
            second = output.getvalue()[len(first):]
            self.assertTrue(second.startswith("\r\x1b[2K" + "\x1b[1A\r\x1b[2K" * (rows - 1)))
            self.assertFalse(second.endswith("\n"))
            self.assertEqual(progress.display, (rows, 60))

            progress.finish_group()
            self.assertTrue(output.getvalue().endswith("\n"))

    # A test past its estimate or a fixture between tests shows its running time, since the ETA stands still.
    def test_progress_names_a_test_or_fixture_that_runs_past_its_estimate(self):
        case = unittest.FunctionTestCase(lambda: None)
        with redirect_stderr(StringIO()):
            progress = testing.TestProgress([("first", [case])], {case.id(): 2.0})
            progress.start_group("first")
            start = progress.between
            self.assertEqual(progress.overrun(start + 1), "")
            self.assertEqual(progress.overrun(start + 65), " | fixture running 1m05s")
            progress.start_test(case.id())
            started = progress.current[1]
            self.assertEqual(progress.overrun(started + 6), "")
            self.assertEqual(progress.overrun(started + 7.1), " | test running 7s")

    # Ctrl-C stops the run without a traceback and keeps the timings of finished tests.
    def test_keyboard_interrupt_stops_the_run_without_a_traceback(self):
        with tempfile.TemporaryDirectory() as folder:
            tests = self.fixture_suite(folder)
            runtime = Path(folder) / "data/tests"
            runtime.mkdir(parents=True)
            output = StringIO()
            with patch.object(unittest.TextTestRunner, "run", side_effect=KeyboardInterrupt):
                status = testing.run_suite(tests, verbose=0, write_badges=False, runtime_dir=runtime,
                                           badges_dir=Path(folder) / "docs", output=output)
        self.assertEqual(status, 130)
        self.assertIn("Interrupted.", output.getvalue())

    # Verbose levels show suites first, then test names.
    @optional("extended")
    def test_verbose_levels_show_suites_then_test_names(self):
        with tempfile.TemporaryDirectory() as folder:
            self.fixture_suite(folder)
            suites = self.invoke_project(folder, 'test', '-v')
            self.assertEqual(suites.returncode, 0, suites.stderr)
            self.assertIn(b'Unregistered tests', suites.stderr)
            self.assertNotIn(b'test_example ...', suites.stderr)
            self.assertIn(b'OK (1 passed, 1 skipped)', suites.stderr)
            for flag in ('-vv', '-vvv'):
                with self.subTest(flag=flag):
                    result = self.invoke_project(folder, 'test', flag)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stderr.count(b'tests.test_fixture.FixtureTests.test_example'), 1)
                    self.assertIn(b'test_example ... PASS', result.stderr)
                    self.assertIn(b'test_skipped ... SKIP (fixture skip)', result.stderr)
                    self.assertEqual(result.stdout, b'')
                    self.assertNotIn(b'fixture stderr', result.stderr)
            self.assertFalse((Path(folder) / "data/tests/test.log").exists())

    # Test failures keep their status, traceback and log details.
    @optional("extended")
    def test_test_command_preserves_failure_status_and_traceback(self):
        with tempfile.TemporaryDirectory() as folder:
            self.fixture_suite(folder, fails=True)
            for options in ((), ("-v",)):
                with self.subTest(options=options):
                    result = self.invoke_project(folder, 'test', *options)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(b'FAILED (failures=1, skipped=1)', result.stderr)
                    self.assertEqual(result.stderr.count(b'tests.test_fixture.FixtureTests.test_example'), 1)
                    self.assertIn(b'AssertionError', result.stderr)
                    self.assertEqual(result.stderr.count(b'fixture stdout'), 1)
                    self.assertEqual(result.stderr.count(b'fixture stderr'), 1)
                    if not options:
                        log = (Path(folder) / "data/tests/test.log").read_text(encoding="utf-8")
                        self.assertIn("test_example ... FAIL\n", log)
                        self.assertIn("Traceback (most recent call last):", log)
                        self.assertEqual(log.count("fixture stdout"), 1)
                        self.assertEqual(log.count("fixture stderr"), 1)
                        self.assertIn("FAILED (failures=1, skipped=1)", log)
                        diagnostics = result.stderr.split(b'test_example ... FAIL\n', 1)[1]
                        trace, _, progress = diagnostics.partition(b'Total [')
                        self.assertIn(b'Stderr:\n    | fixture stderr', trace)
                        self.assertIn(b'Full output: data/tests/test.log', trace)
                        self.assertTrue(progress)
                        self.assertNotRegex(trace, rb'\[[#-]{10}\]')

    # Preconditions gate only the workflows that are enabled.
    @optional("extended")
    def test_test_preconditions_gate_only_enabled_workflows(self):
        for enabled, broken in ((False, True), (True, True), (True, False)):
            with self.subTest(enabled=enabled, broken=broken), tempfile.TemporaryDirectory() as folder:
                tests = self.fixture_suite(folder)
                (tests / "test_opt_in.py").write_text(dedent('''\
                    import os
                    import unittest
                    from loaf.testgroups import optional
                    from loaf.testing import Precondition

                    def check_engine():
                        if os.environ['BROKEN_TEST_ENGINE'] == '1':
                            raise AssertionError('Start the fixture engine.')

                    engine = Precondition('Fixture engine', check_engine)
                    image = Precondition('Fixture image', lambda: None, (engine,))
                    compose = Precondition('Fixture Compose', lambda: None)

                    @optional('docker')
                    class OptIn(unittest.TestCase):
                        preconditions = (image, compose)

                        def test_first(self): pass
                        def test_second(self): pass
                    '''), encoding="utf-8")
                parts = ("baseline", "docker") if enabled else ()
                with patch.dict(environ, BROKEN_TEST_ENGINE=str(int(broken))):
                    result = self.invoke_project(folder, "test", "-vv", "--badges", *parts)
                output = result.stderr.decode()
                record = Path(folder) / "docs/records/testing.md"
                if enabled and broken:
                    self.assertEqual(result.returncode, 1, output)
                    self.assertIn("Fixture engine ... FAIL", output)
                    self.assertIn("Start the fixture engine.", output)
                    self.assertIn("Fixture image ... SKIP (Requires Fixture engine.)", output)
                    self.assertIn("Fixture Compose ... PASS", output)
                    self.assertNotIn("Unregistered tests", output)
                    self.assertFalse(record.exists())
                else:
                    self.assertEqual(result.returncode, 0, output)
                    self.assertIn("FixtureTests.test_example ... PASS", output)
                    self.assertIn("| Unregistered tests | 1/1 | 2/2 |" if enabled else "| Unregistered tests | 1/1 |",
                                  record.read_text(encoding="utf-8"))
                if enabled:
                    self.assertEqual(output.count("Fixture engine ..."), 1)
                    self.assertIn("\nTest Precondition\n", output)
                else:
                    self.assertNotIn("Test Precondition", output)
                if enabled and not broken:
                    self.assertLess(output.index("Test Precondition"), output.index("Unregistered tests"))
                    self.assertIn("OptIn.test_first ... PASS", output)

    # The baseline runs first, then the optional parts, each in the group order of testgroups.py. In a group the fastest
    # test runs first and a skipped one last; a class with a fixture or a fixed order stays together.
    def test_groups_keep_their_order_and_run_the_fastest_test_first(self):
        def case(module, name, *methods, **attributes):
            return type(name, (unittest.TestCase,), {
                **{method: lambda self: None for method in methods}, "__module__": f"tests.{module}", **attributes})

        seconds = {}
        suite = unittest.TestSuite()
        for kind, runtimes in (
            (case("test_browser_workflow", "Steps", "test_1", "test_2", fixed_order=True, loaf_part="browser"), (0.2, 0.1)),
            (case("test_transfer", "Mixed", "test_a", "test_b"), (6, 2)),
            (case("test_transfer", "Quick", "test_a", "test_b"), (3, 1)),
            (case("test_transfer", "Fixture", "test_a", "test_b", setUpClass=classmethod(lambda cls: None)), (4, 1)),
            (case("test_transfer", "Skipped", "test_a", __unittest_skip__=True), (0.1,)),
            (case("test_catalog", "Catalog", "test_a", __unittest_skip__=True, loaf_part="network"), (0.5,)),
            (case("test_config", "Config", "test_a"), (9,)),
        ):
            for test, runtime in zip(unittest.defaultTestLoader.loadTestsFromTestCase(kind), runtimes):
                seconds[test.id()] = runtime
                suite.addTest(test)
        self.assertEqual([(title, [test.id().removeprefix("tests.") for test in tests])
                          for title, tests in testing.grouped_suites(suite, seconds)], [
            ("Configuration and credentials", ["test_config.Config.test_a"]),
            ("Archives, export and import", ["test_transfer.Quick.test_b", "test_transfer.Mixed.test_b", "test_transfer.Quick.test_a",
                                        "test_transfer.Fixture.test_b", "test_transfer.Fixture.test_a",
                                        "test_transfer.Mixed.test_a", "test_transfer.Skipped.test_a"]),
            ("Models and inference (network)", ["test_catalog.Catalog.test_a"]),
            ("User workflow in a browser (browser, small)", ["test_browser_workflow.Steps.test_1",
                                                             "test_browser_workflow.Steps.test_2"]),
        ])

    # A run of every part updates each badge of the README in place, and a default run only the baseline's.
    def test_badge_runs_update_the_links_of_the_readme(self):
        shipped = (ROOT / "README.md").read_text(encoding="utf-8")
        found = badges.BADGE_LINK.findall(shipped)
        self.assertEqual(found, list(badges.BADGES))
        self.assertEqual(shipped.count("](docs/badges/"), len(found))

        # A passing run of one test for each of the parts.
        def run(parts):
            suite = unittest.TestSuite()
            for part in parts:
                case = type("Case", (unittest.TestCase,), {"test": lambda self: None, "__module__": "tests.test_config",
                                                           "loaf_part": part})
                suite.addTest(case("test"))
            return unittest.TextTestRunner(stream=StringIO(), resultclass=badges.BadgeResult).run(suite)

        with tempfile.TemporaryDirectory() as folder, redirect_stdout(StringIO()):
            project = Path(folder)
            readme = project / "README.md"
            readme.write_text(shipped, encoding="utf-8")
            badges.update_badges(project, run(testgroups.PART_NAMES))
            full = readme.read_text(encoding="utf-8").splitlines()
            self.assertEqual([badge for badge in badges.BADGES if (project / f"docs/badges/{badge}.svg").is_file()], found)
            self.assertEqual(len(full), len(shipped.splitlines()))
            for badge, label in badges.BADGES.items():
                total = 1
                line, = [line for line in full if f"docs/badges/{badge}.svg" in line]
                self.assertTrue(line.startswith(f"[![{label} · "), line)
                self.assertIn(f"{total}/{total} passed]", line)
                self.assertIn("docs/records/testing.md#", line)
            badges.update_badges(project, run([testgroups.BASELINE]))
            changed = [line for line, before in zip(readme.read_text(encoding="utf-8").splitlines(), full) if line != before]
            self.assertEqual(len(changed), 1)
            self.assertIn("docs/badges/baseline.svg", changed[0])

    # Badges refresh only groups that executed tests and keep other files intact.
    @optional("extended")
    def test_badges_refresh_only_groups_with_executed_tests(self):
        with tempfile.TemporaryDirectory() as folder:
            tests = self.fixture_suite(folder)
            (tests / "test_docker.py").write_text(
                "import sys, unittest\n"
                "from loaf.testgroups import optional\n"
                "@optional('docker')\n"
                "class DockerTests(unittest.TestCase):\n"
                "    @classmethod\n"
                "    def setUpClass(cls): print('setup Docker fixture', file=sys.__stderr__)\n"
                "    @classmethod\n"
                "    def tearDownClass(cls): print('teardown Docker fixture', file=sys.__stderr__)\n"
                "    def test_volumes(self): pass\n"
                "    def test_unavailable_images(self): self.skipTest('no images')\n",
                encoding="utf-8",
            )
            (tests / "test_docker_gpu.py").write_text(
                "import unittest\n"
                "from loaf.testgroups import optional\n"
                "@optional('gpu')\n"
                "@unittest.skip('no GPU')\n"
                "class GpuModelWorkflowTests(unittest.TestCase):\n"
                "    def test_inference(self): pass\n"
                "@optional('cpu')\n"
                "class CpuModelWorkflowTests(unittest.TestCase):\n"
                "    cpu = True\n"
                "    def test_inference(self): pass\n",
                encoding="utf-8",
            )
            project = Path(folder)
            badges = project / "docs/badges"
            badges.mkdir(parents=True)
            browser = badges / "browser.svg"
            browser.write_bytes(b"<svg>previous browser badge</svg>")
            report = project / "docs/records/testing.md"
            history = "# Test run record\n\n## Initial run\n\nGPU tests passed.\n"
            report.parent.mkdir()
            report.write_text(history, encoding="utf-8")
            verification = report.with_name("verification.md")
            findings = "# Verification record\n\nVerify the GPU fixture by hand.\n"
            verification.write_text(findings, encoding="utf-8")
            readme = project / "README.md"
            old_browser = "[![Previous browser](docs/badges/browser.svg)](docs/records/testing.md#initial-run)"
            readme.write_text(
                "# Fixture\n\n"
                "[![Previous baseline](docs/badges/baseline.svg)](docs/records/verification.md#initial-run)\n"
                "[![Previous containers](docs/badges/docker.svg)](docs/records/testing.md#initial-run)\n"
                f"{old_browser}\n",
                encoding="utf-8",
            )

            result = self.invoke(ROOT, "test", "all", "-v", "--badges", "--project-dir", folder)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b"Ran 6 tests", result.stderr)
            self.assertIn(b"OK (skipped=3)", result.stderr)
            self.assertLess(result.stderr.index(b"Unregistered tests"),
                            result.stderr.index(b"Setup and deployment (docker)"))
            self.assertLess(result.stderr.index(b"Setup and deployment (docker)"),
                            result.stderr.index(b"setup Docker fixture"))
            self.assertLess(result.stderr.index(b"teardown Docker fixture"),
                            result.stderr.index(b"Models and inference (cpu)"))
            self.assertLess(result.stderr.index(b"Models and inference (cpu)"),
                            result.stderr.index(b"Models and inference (gpu)"))
            self.assertEqual(result.stderr.count(b"teardown Docker fixture"), 1)
            self.assertIn(b"Updated test badges for Baseline, Docker, CPU workflows.", result.stdout)
            self.assertCountEqual([path.name for path in badges.iterdir()], ["baseline.svg", "docker.svg", "cpu.svg", "browser.svg"])
            for name in ("baseline", "docker", "cpu"):
                self.assertIn("1/1 passed", (badges / f"{name}.svg").read_text(encoding="utf-8"))
            self.assertEqual(browser.read_bytes(), b"<svg>previous browser badge</svg>")
            links = readme.read_text(encoding="utf-8")
            self.assertIn(old_browser, links)
            self.assertNotIn("Previous baseline", links)
            self.assertNotIn("Previous containers", links)
            self.assertNotIn("records/verification.md", links)
            self.assertEqual(links.count("docs/records/testing.md#"), 3)
            entry = report.read_text(encoding="utf-8")
            self.assertIn("| Group | baseline | docker | cpu |\n| --- | ---: | ---: | ---: |\n"
                          "| Setup and deployment | – | 1/1 | – |\n| Models and inference | – | – | 1/1 |\n"
                          "| Unregistered tests | 1/1 | – | – |\n| **Total** | 1/1 | 1/1 | 1/1 |", entry)
            self.assertTrue(entry.endswith(history.split("\n\n", 1)[1]))
            self.assertEqual(verification.read_text(encoding="utf-8"), findings)

    # Badges count subtests once and do not hide failures.
    def test_badges_count_subtests_once_and_preserve_test_failures(self):
        with tempfile.TemporaryDirectory() as folder:
            tests = self.fixture_suite(folder)
            (tests / "test_fixture.py").write_text(
                "import unittest\n"
                "class FixtureTests(unittest.TestCase):\n"
                "    def test_failure(self):\n"
                "        with self.subTest(value=1): self.assertTrue(True)\n"
                "        with self.subTest(value=2): self.fail('failed subtest')\n"
                "        print('output after a failure')\n"
                "    def test_partial_skip(self):\n"
                "        with self.subTest(value=1): self.assertTrue(True)\n"
                "        with self.subTest(value=2): self.skipTest('skipped subtest')\n"
                "    def test_skipped(self):\n"
                "        with self.subTest(value=1): self.skipTest('no tests ran')\n",
                encoding="utf-8",
            )
            result = self.invoke_project(folder, "test", "--badges")
            self.assertEqual(result.returncode, 1)
            self.assertIn(b"failed subtest", result.stderr)
            self.assertEqual(result.stderr.count(b"tests.test_fixture.FixtureTests.test_failure"), 1)
            log = (Path(folder) / "data/tests/test.log").read_text(encoding="utf-8")
            self.assertIn("Traceback (most recent call last):", log)
            # unittest can include stdout in the indented traceback or a separate log block.
            self.assertRegex(log, r"(?m)^[ \t]*(?:\|[ \t]*)?Stdout:\n[ \t]*(?:\|[ \t]*)?output after a failure$")
            badge = Path(folder) / "docs/badges/baseline.svg"
            svg = badge.read_text(encoding="utf-8")
            self.assertIn("1/2 passed", svg)
            self.assertIn("#b42318", svg)
            records = badge.parent.parent / "records"
            self.assertTrue((records / "testing.md").is_file())
            self.assertFalse((records / "verification.md").exists())

    # Each run gets a new badge timestamp even when the pass count is unchanged.
    def test_badges_show_each_run_when_the_pass_count_stays_the_same(self):
        suite = unittest.TestSuite([unittest.FunctionTestCase(lambda: None)])
        result = unittest.TextTestRunner(stream=StringIO(), resultclass=badges.BadgeResult).run(suite)
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(badges, "datetime") as clock,
            redirect_stdout(StringIO()),
        ):
            project = Path(folder)
            readme = project / "README.md"
            readme.write_text("[![Baseline](docs/badges/baseline.svg)](docs/records/verification.md)\n", encoding="utf-8")
            svg = project / "docs/badges/baseline.svg"
            for minute, suffix in ((2, ""), (3, ""), (3, " #2")):
                with self.subTest(minute=minute, suffix=suffix):
                    now = datetime(2026, 11, 23, 16, minute, tzinfo=timezone.utc)
                    clock.now.return_value.astimezone.return_value = now
                    badges.update_badges(project, result)
                    timestamp = f"2026-11-23 16:{minute:02d}{suffix}"
                    self.assertIn(f">{timestamp}</text>", svg.read_text(encoding="utf-8"))
                    self.assertIn(f"{timestamp} — 1/1 passed", readme.read_text(encoding="utf-8"))

    # Badges write nothing when every test was skipped.
    def test_badges_write_nothing_when_all_tests_are_skipped(self):
        with tempfile.TemporaryDirectory() as folder:
            tests = self.fixture_suite(folder)
            (tests / "test_fixture.py").write_text(
                "import unittest\n"
                "@unittest.skip('unavailable')\n"
                "class FixtureTests(unittest.TestCase):\n"
                "    def test_skipped(self): pass\n",
                encoding="utf-8",
            )
            result = self.invoke_project(folder, "test", "--badges")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b"No executed tests", result.stdout)
            self.assertFalse((Path(folder) / "docs").exists())

    # A missing test directory is reported.
    def test_missing_test_directory_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            result = self.invoke(folder, 'test', '--project-dir', '.')
        self.assertEqual(result.returncode, 2)
        self.assertIn(b'No tests directory', result.stderr)

    # An empty suite is reported as unsuccessful.
    @optional("extended")
    def test_empty_suite_is_reported_as_unsuccessful(self):
        with tempfile.TemporaryDirectory() as folder:
            suite = Path(folder) / "python-package/tests"
            suite.mkdir(parents=True)
            (suite / "__init__.py").touch()
            result = self.invoke_project(folder, "test")
        self.assertEqual(result.returncode, 5, result.stderr)
        self.assertIn(b"No tests discovered", result.stderr)

    # The test command rejects workflow options such as --namespace.
    def test_test_command_rejects_workflow_options(self):
        with tempfile.TemporaryDirectory() as folder:
            self.fixture_suite(folder)
            result = self.invoke(folder, 'test', '--namespace', 'other')
        self.assertEqual(result.returncode, 2)
        self.assertIn(b'test supports', result.stderr)


# Each of these launches the installed loaf as an end-to-end run would, about a dozen processes in all, so they run
# with the Docker and Debian package workflows.
@optional("docker")
class WorkflowPreviewTests(ProjectCase):
    # Every Compose workflow and the export accept the current directory as their project. The export reviews small
    # example data only: the project's three settings files (cli.ini, luntu.ini, models.ini) and the empty volumes of an unused namespace.
    def test_every_workflow_can_use_the_current_directory(self):
        with tempfile.TemporaryDirectory(prefix='loaf project with spaces ') as folder, ThreadPoolExecutor(4) as workers:
            root = self.project(folder, default_export='config')
            # An export carries the standalone executable; without one the preview fails like the export would.
            result = self.invoke_project(folder, 'export', '--dry-run')
            if assets.debian_package():
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(str(assets.STANDALONE_EXECUTABLE).encode(), result.stdout)
            else:
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(f'build the source checkout\'s executable at {root.resolve() / "data/dist/loaf"}'.encode(),
                              result.stderr)
            (root / 'data/dist').mkdir(parents=True, exist_ok=True)
            (root / 'data/dist/loaf').write_bytes(transfer.EXECUTABLE_HEADER + b"\n__LOAF_PAYLOAD__\n\x1f\x8bfixture")
            previews = {
                mode: workers.submit(
                    self.invoke_project, folder, mode, *(('offline',) if mode == 'run' else ()), '--dry-run',
                )
                for mode in (*cli.COMPOSE_COMMANDS, "export")
            }
            for mode, preview in previews.items():
                with self.subTest(mode=mode):
                    result = preview.result()
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(str(root.resolve()), result.stdout.decode('utf-8'))
            self.assertRegex(previews['export'].result().stdout.decode(), r'config +files +no previous export +3 files')
            self.assertNotIn(b'images', previews['export'].result().stdout)
            self.assertFalse((root/'data/.run.lock').exists())


# GEN-3
class PackageDataTests(unittest.TestCase):
    # Compose refuses the whole project when any file mounts an undeclared named volume, so a rename must reach every
    # overlay. Named mounts are the short form NAME:/path and the long form source: NAME of type volume.
    def test_every_named_volume_mount_is_declared(self):
        import re

        compose = (DATA / "compose.yml").read_text()
        declared = set(re.findall(r"^  ([a-z][a-z0-9-]*):\n", compose.split("\nvolumes:\n", 1)[1].split("\nnetworks:")[0],
                                  re.M))
        self.assertIn("models", declared)
        for path in sorted(DATA.glob("compose*.yml")):
            text = path.read_text()
            used = set(re.findall(r"(?:^\s*- |volumes: \[)([a-z][a-z0-9-]*):/", text, re.M))
            used |= set(re.findall(r"type: volume\n\s+source: ([a-z][a-z0-9-]*)", text))
            with self.subTest(path=path.name):
                self.assertEqual(used - declared, set())

    # A wheel or Debian install has only what package-data names: every deployment file must be among it.
    def test_package_data_names_every_deployment_file(self):
        import glob
        import os

        try:
            import tomllib
        except ModuleNotFoundError:
            try:
                from pip._vendor import tomli as tomllib
            except ImportError:
                from pip._vendor import toml as tomllib

        patterns = tomllib.loads((ROOT / "python-package/pyproject.toml").read_text())["tool"]["setuptools"][
            "package-data"]["loaf"]
        package = DATA.parent

        # The checkout links data/config to config/, so the walk follows links.
        def walk(folder):
            return [Path(root) / name for root, _, names in os.walk(folder, followlinks=True) for name in names
                    if "__pycache__" not in Path(root).parts]

        # Use glob semantics because setuptools' * does not cross a directory separator, unlike fnmatch.
        matched, hits = set(), set()
        for pattern in patterns:
            found = glob.glob(str(package / pattern), recursive=True)
            if found:
                hits.add(pattern)
            matched.update(Path(path).relative_to(package).as_posix() for path in found if Path(path).is_file())

        files = [*DATA.glob("compose*.yml"), *walk(DATA / "config/research"), *walk(DATA / "docker"),
                 *walk(DATA / "packaging")]
        missing = [path.relative_to(package).as_posix() for path in files
                   if path.is_file() and path.relative_to(package).as_posix() not in matched]
        self.assertEqual(missing, [])
        # Every pattern still names something, so stale entries do not hide a renamed file.
        stale = [pattern for pattern in patterns if not pattern.startswith(("data/standalone/", "data/docs/"))
                 and pattern not in hits]
        self.assertEqual(stale, [])
