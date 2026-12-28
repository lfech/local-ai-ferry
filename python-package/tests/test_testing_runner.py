"""Offline checks of the loaf test runner (testing.py): exit codes, the test log, runtimes and the badge update."""

from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from loaf import testing

PASSING = "import unittest\nclass SampleTests(unittest.TestCase):\n    def test_one(self): pass\n"
FAILING = ("import unittest\nclass FailingTests(unittest.TestCase):\n"
           "    def test_fails(self): self.fail('sample failure')\n"
           "    def test_skipped(self): self.skipTest('sample skip')\n")


# VER-1, VER-2
class RunnerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-runner-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        # A unique package name keeps the sample modules apart from this repository's tests.
        self.package = f"sample_suite_{self.id().rsplit('.', 1)[-1]}"
        self.tests = self.root / "python-package" / self.package
        self.tests.mkdir(parents=True)
        (self.tests / "__init__.py").write_text("", encoding="utf-8")
        self.runtime, self.badges = self.root / "runtime", self.root / "project"
        self.runtime.mkdir()
        self.badges.mkdir()
        self.addCleanup(self.forget)

    # Drop the sample modules and the import path that discovery added.
    def forget(self):
        for name in [name for name in sys.modules if name.split(".")[0] == self.package]:
            del sys.modules[name]
        with_path = str(self.tests.parent)
        while with_path in sys.path:
            sys.path.remove(with_path)

    def add(self, name, source):
        (self.tests / f"test_{name}.py").write_text(source, encoding="utf-8")

    def run_suite(self, *, verbose=0, write_badges=False, output=None, jobs=None):
        output = output or testing.TestOutput(io.StringIO(), None)
        with redirect_stdout(io.StringIO()) as shown, redirect_stderr(io.StringIO()):
            code = testing.run_suite(self.tests, verbose=verbose, write_badges=write_badges, runtime_dir=self.runtime,
                                     badges_dir=self.badges, output=output, jobs=jobs)
        return code, output.terminal.getvalue() if hasattr(output.terminal, "getvalue") else "", shown.getvalue()

    def test_an_empty_directory_has_no_tests(self):
        code, text, _ = self.run_suite()
        self.assertEqual(code, 5)
        self.assertIn("No tests discovered", text)

    def test_a_passing_suite_exits_zero_and_saves_its_runtimes(self):
        self.add("sample", PASSING)
        code, text, _ = self.run_suite()
        self.assertEqual(code, 0, text)
        stored = testing.load_measurements(self.runtime / testing.RUNTIME_FILE)
        self.assertEqual(list(stored), [f"{self.package}.test_sample.SampleTests.test_one"])

    def test_a_failing_suite_exits_one_and_names_the_failure_even_without_verbosity(self):
        self.add("failing", FAILING)
        for verbose in (0, 1, 2):
            with self.subTest(verbose=verbose):
                code, text, _ = self.run_suite(verbose=verbose)
                self.assertEqual(code, 1)
                self.assertIn("FAIL", text)
                self.assertIn("sample failure", text)

    def test_badges_are_written_only_when_asked(self):
        self.add("sample", PASSING)
        self.run_suite()
        self.assertFalse((self.badges / "docs/badges").exists())
        code, _, shown = self.run_suite(write_badges=True)
        self.assertEqual(code, 0)
        self.assertIn("Updated test badges", shown)
        self.assertTrue((self.badges / "docs/badges/cli.svg").is_file())
        self.assertIn("1/1", (self.badges / "docs/records/testing.md").read_text(encoding="utf-8"))

    def test_a_badge_failure_is_reported_and_fails_the_run(self):
        self.add("sample", PASSING)
        with patch.object(testing, "update_badges", side_effect=OSError("disk full")):
            code, text, _ = self.run_suite(write_badges=True)
        self.assertEqual(code, 1)
        self.assertIn("Could not update test badges: disk full", text)

    def test_unreadable_runtimes_are_reported_and_ignored(self):
        self.add("sample", PASSING)
        (self.runtime / testing.RUNTIME_FILE).write_text("[1]", encoding="utf-8")
        code, text, _ = self.run_suite()
        self.assertEqual(code, 0)
        self.assertIn("Could not read test runtimes", text)

    # A second test run, from any user or launcher, is refused instead of corrupting the log or runtime files.
    def test_a_concurrent_run_reports_the_test_lock(self):
        self.add("sample", PASSING)
        lock_path = self.runtime / ".test.lock"
        with testing.lock_file(lock_path, "held"), redirect_stderr(io.StringIO()) as errors:
            code = testing.run(self.tests, verbose=0, write_badges=False, runtime_dir=self.runtime,
                               badges_dir=self.badges, log_file=self.runtime / "test.log")
        self.assertEqual(code, 1)
        self.assertIn("Another test run is running", errors.getvalue())
        self.assertFalse((self.runtime / testing.RUNTIME_FILE).exists())

    def test_an_interrupt_ends_the_run_with_130(self):
        self.add("sample", PASSING)
        with patch.object(unittest.TextTestRunner, "run", side_effect=KeyboardInterrupt):
            code, text, _ = self.run_suite()
        self.assertEqual(code, 130)
        self.assertIn("Interrupted.", text)

    def test_parallel_end_to_end_tests_overlap_and_report_groups(self):
        markers = self.root / "markers"
        markers.mkdir()
        self.add("mcpo", f"""\
import time
from pathlib import Path
import unittest
MARKERS = Path({str(markers)!r})
class McpoWorkflowTests(unittest.TestCase):
    def test_waits_for_terminal(self):
        (MARKERS / "mcpo").touch()
        deadline = time.monotonic() + 2
        while not (MARKERS / "terminal").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue((MARKERS / "terminal").exists(), "MCPO ran before the other group")
""")
        self.add("terminal_server", f"""\
import time
from pathlib import Path
import unittest
MARKERS = Path({str(markers)!r})
class TerminalServerDockerTests(unittest.TestCase):
    def test_waits_for_mcpo(self):
        (MARKERS / "terminal").touch()
        deadline = time.monotonic() + 2
        while not (MARKERS / "mcpo").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue((MARKERS / "mcpo").exists(), "terminal ran before the other group")
""")
        code, text, _ = self.run_suite(verbose=2, jobs=2)
        self.assertEqual(code, 0, text)
        self.assertIn("MCPO workflow", text)
        self.assertIn("Open Terminal workflows", text)
        self.assertIn("test_waits_for_terminal ... PASS", text)
        self.assertIn("test_waits_for_mcpo ... PASS", text)
        self.assertIn("  MCPO workflow: OK (1 passed)", text)
        self.assertIn("  Open Terminal workflows: OK (1 passed)", text)
        self.assertIn("\nTotal\n  OK (2 passed)", text)

    # A group with a switch runs only with it, although its tests carry no skip of their own.
    def test_a_switched_off_group_is_skipped(self):
        self.add("training", PASSING)
        for value, expected in (("0", "Set RUN_RESEARCH_TESTS=1 for the tests of research and training."), ("1", "PASS")):
            self.forget()
            with patch.dict(os.environ, RUN_RESEARCH_TESTS=value):
                code, text, _ = self.run_suite(verbose=2)
            self.assertEqual(code, 0, text)
            self.assertIn(expected, text)

    def test_parallel_results_merge_failures_skips_and_badges(self):
        self.add("mcpo", """\
import unittest
class McpoWorkflowTests(unittest.TestCase):
    def test_passes(self): pass
    @unittest.skip("parallel skip")
    def test_skipped(self): pass
""")
        self.add("terminal_server", """\
import unittest
class TerminalServerDockerTests(unittest.TestCase):
    def test_passes(self): pass
    def test_fails(self): self.fail("parallel failure")
""")
        code, text, _ = self.run_suite(write_badges=True, jobs=2)
        self.assertEqual(code, 1)
        self.assertIn("test_fails ... FAIL", text)
        self.assertIn("parallel failure", text)
        self.assertIn("Ran 4 tests", text)
        self.assertIn("FAILED (failures=1, skipped=1)", text)
        record = (self.badges / "docs/records/testing.md").read_text(encoding="utf-8")
        self.assertIn("| MCPO workflow | 1/1 |", record)
        self.assertIn("| Open Terminal workflows | 1/2 |", record)
        stored = testing.load_measurements(self.runtime / testing.RUNTIME_FILE)
        self.assertEqual(set(stored), {
            f"{self.package}.test_mcpo.McpoWorkflowTests.test_passes",
            f"{self.package}.test_mcpo.McpoWorkflowTests.test_skipped",
            f"{self.package}.test_terminal_server.TerminalServerDockerTests.test_passes",
            f"{self.package}.test_terminal_server.TerminalServerDockerTests.test_fails",
        })
        self.assertIsNone(stored[f"{self.package}.test_mcpo.McpoWorkflowTests.test_skipped"])

    def test_fixture_and_fixed_order_groups_stay_serial(self):
        markers = self.root / "serial"
        markers.mkdir()
        self.add("docker", f"""\
import time
from pathlib import Path
import unittest
MARKERS = Path({str(markers)!r})
ACTIVE = MARKERS / "active"
class DockerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (MARKERS / "setup").write_text("once", encoding="utf-8")
    @classmethod
    def tearDownClass(cls):
        (MARKERS / "teardown").write_text("once", encoding="utf-8")
    def hold(self):
        if ACTIVE.exists():
            raise AssertionError("fixture group overlapped")
        ACTIVE.touch()
        time.sleep(0.03)
        ACTIVE.unlink()
    def test_first(self): self.hold()
    def test_second(self): self.hold()
class ShellHelperTests(unittest.TestCase):
    def test_one(self):
        if ACTIVE.exists():
            raise AssertionError("group overlapped")
        ACTIVE.touch()
        time.sleep(0.03)
        ACTIVE.unlink()
""")
        self.add("browser_workflow", f"""\
from pathlib import Path
import unittest
ORDER = Path({str(markers / 'order')!r})
class Steps(unittest.TestCase):
    fixed_order = True
    @classmethod
    def setUpClass(cls):
        ORDER.write_text("setup,", encoding="utf-8")
    def test_1(self): ORDER.write_text(ORDER.read_text() + "1,", encoding="utf-8")
    def test_2(self): ORDER.write_text(ORDER.read_text() + "2,", encoding="utf-8")
    def test_3(self): ORDER.write_text(ORDER.read_text() + "3,", encoding="utf-8")
""")
        self.add("mcpo", """\
import unittest
class McpoWorkflowTests(unittest.TestCase):
    def test_fast(self): pass
""")
        self.add("terminal_server", """\
import unittest
class TerminalServerDockerTests(unittest.TestCase):
    def test_fast(self): pass
""")
        code, text, _ = self.run_suite(jobs=2)
        self.assertEqual(code, 0, text)
        self.assertEqual((markers / "setup").read_text(encoding="utf-8"), "once")
        self.assertEqual((markers / "teardown").read_text(encoding="utf-8"), "once")
        self.assertEqual((markers / "order").read_text(encoding="utf-8"), "setup,1,2,3,")

    def test_parallel_results_keep_their_captured_output_in_the_log(self):
        self.add("mcpo", """\
import sys
import unittest
class McpoWorkflowTests(unittest.TestCase):
    def test_a(self):
        print("OUTPUT-A")
        print("ERROR-A", file=sys.stderr)
""")
        self.add("terminal_server", """\
import sys
import unittest
class TerminalServerDockerTests(unittest.TestCase):
    def test_b(self):
        print("OUTPUT-B")
        print("ERROR-B", file=sys.stderr)
""")
        log = io.StringIO()
        output = testing.TestOutput(io.StringIO(), log)
        code, text, _ = self.run_suite(output=output, jobs=2)
        self.assertEqual(code, 0, text)
        contents = log.getvalue()
        for marker in ("OUTPUT-A", "OUTPUT-B", "ERROR-A", "ERROR-B"):
            self.assertEqual(contents.count(marker), 1, contents)
        self.assertIn("test_a ... PASS", contents)
        self.assertIn("test_b ... PASS", contents)

    def test_jobs_validation_and_sequential_override(self):
        self.assertEqual(testing.test_jobs(1), 1)
        self.assertEqual(testing.test_jobs(3), 3)
        with patch.dict(os.environ, {"LOAF_TEST_JOBS": "not-a-number"}):
            self.assertEqual(testing.test_jobs(), testing.DEFAULT_JOBS)
        with self.assertRaises(ValueError):
            testing.test_jobs(0)
        self.add("mcpo", """\
import time
import unittest
class McpoWorkflowTests(unittest.TestCase):
    def test_a(self): time.sleep(0.02)
""")
        self.add("terminal_server", """\
import time
import unittest
class TerminalServerDockerTests(unittest.TestCase):
    def test_b(self): time.sleep(0.02)
""")
        code, text, _ = self.run_suite(jobs=1)
        self.assertEqual(code, 0, text)
        self.assertNotIn("MCPO workflow", text)

    def test_the_log_receives_the_run_and_a_crash_is_logged_before_it_is_raised(self):
        self.add("failing", FAILING)
        log = self.root / "logs/test.log"
        with redirect_stderr(io.StringIO()) as notice, redirect_stdout(io.StringIO()):
            code = testing.run(self.tests, verbose=0, write_badges=False, runtime_dir=self.runtime,
                               badges_dir=self.badges, log_file=log)
        self.assertEqual(code, 1)
        self.assertIn("Detailed test log at", notice.getvalue())
        self.assertIn("sample failure", log.read_text(encoding="utf-8"))

        with redirect_stderr(io.StringIO()), patch.object(testing, "run_suite", side_effect=RuntimeError("crash")), \
                self.assertRaises(RuntimeError):
            testing.run(self.tests, verbose=0, write_badges=False, runtime_dir=self.runtime, badges_dir=self.badges,
                        log_file=log)
        self.assertIn("RuntimeError: crash", log.read_text(encoding="utf-8"))

    def test_an_unavailable_log_does_not_stop_the_run(self):
        self.add("sample", PASSING)
        blocker = self.root / "blocked"
        blocker.write_text("a file, not a directory", encoding="utf-8")
        with redirect_stderr(io.StringIO()) as notice, redirect_stdout(io.StringIO()):
            code = testing.run(self.tests, verbose=0, write_badges=False, runtime_dir=self.runtime,
                               badges_dir=self.badges, log_file=blocker / "test.log")
        self.assertEqual(code, 0)
        self.assertIn("Could not write test log", notice.getvalue())

    def test_a_failing_log_write_disables_the_log_but_not_the_output(self):
        class Broken:
            def write(self, text):
                raise OSError("log gone")
        terminal = io.StringIO()
        output = testing.TestOutput(terminal, Broken())
        output.write("\x1b[31mred\x1b[0m")
        self.assertEqual(terminal.getvalue(), "\x1b[31mred\x1b[0m")
        self.assertIsInstance(output.error, OSError)
        self.assertIsNone(output.log)
        output.write("more")
        self.assertTrue(terminal.getvalue().endswith("more"))

    def test_log_text_has_no_color_escapes(self):
        log = io.StringIO()
        testing.TestOutput(io.StringIO(), log).write("\x1b[32mPASS\x1b[0m done")
        self.assertEqual(log.getvalue(), "PASS done")


if __name__ == "__main__":
    unittest.main()
