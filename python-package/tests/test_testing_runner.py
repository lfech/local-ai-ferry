"""Offline checks of the loaf test runner (testing.py): exit codes, the test log, runtimes and the badge update."""

from contextlib import redirect_stderr, redirect_stdout
import io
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

    def run_suite(self, *, verbose=0, write_badges=False, output=None):
        output = output or testing.TestOutput(io.StringIO(), None)
        with redirect_stdout(io.StringIO()) as shown, redirect_stderr(io.StringIO()):
            code = testing.run_suite(self.tests, verbose=verbose, write_badges=write_badges, runtime_dir=self.runtime,
                                     badges_dir=self.badges, output=output)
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

    def test_an_interrupt_ends_the_run_with_130(self):
        self.add("sample", PASSING)
        with patch.object(unittest.TextTestRunner, "run", side_effect=KeyboardInterrupt):
            code, text, _ = self.run_suite()
        self.assertEqual(code, 130)
        self.assertIn("Interrupted.", text)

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
