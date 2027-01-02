"""Offline checks of the loaf test runner (testing.py): exit codes, the test log, runtimes and the badge update."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from loaf import config, testgroups, testing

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

    def run_suite(self, *, verbose=0, write_badges=False, output=None, jobs=None, **selection):
        output = output or testing.TestOutput(io.StringIO(), None)
        with redirect_stdout(io.StringIO()) as shown, redirect_stderr(io.StringIO()):
            code = testing.run_suite(self.tests, verbose=verbose, write_badges=write_badges, runtime_dir=self.runtime,
                                     badges_dir=self.badges, output=output, jobs=jobs,
                                     selection=testing.TestSelection(**selection))
        return code, output.terminal.getvalue() if hasattr(output.terminal, "getvalue") else "", shown.getvalue()

    # The id of a sample test from its module on.
    def name(self, test):
        return f"{self.package}.{test}"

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

    # A stored moving mean takes a quarter of a new runtime; --fresh-runtimes replaces it with the new one.
    def test_fresh_runtimes_replace_the_moving_mean_of_the_tests_that_ran(self):
        self.add("sample", PASSING)
        path = self.runtime / testing.RUNTIME_FILE
        test = f"{self.package}.test_sample.SampleTests.test_one"
        for fresh, expected in ((False, 0.75 * 1000), (True, 0)):
            with self.subTest(fresh=fresh):
                entry = {"mean": 1000, "last": 1000, "min": 900, "max": 1100, "runs": 3}
                path.write_text(json.dumps({"tests": {test: entry}}), encoding="utf-8")
                code, text, _ = self.run_suite(fresh_runtimes=fresh)
                self.assertEqual(code, 0, text)
                self.assertAlmostEqual(testing.load_measurements(path)[test], expected, delta=1)
                # Either way the run counts in the entry's history.
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["tests"][test]["runs"], 4)

    # A bare mean of an older launcher and a blended mean are replaced by the next sample; a failed test keeps its entry.
    def test_a_stale_mean_is_replaced_and_a_failed_test_keeps_its_estimate(self):
        self.add("sample", PASSING + "    def test_two(self): pass\n")
        self.add("failing", FAILING)
        path = self.runtime / testing.RUNTIME_FILE
        one, two = (f"{self.package}.test_sample.SampleTests.test_{name}" for name in ("one", "two"))
        failed = f"{self.package}.test_failing.FailingTests.test_fails"
        blended = {"mean": 2180.6, "min": 0.0008, "max": 0.0008, "last": 0.0008, "runs": 2}
        measured = {"mean": 5.0, "last": 5.0, "min": 5.0, "max": 5.0, "runs": 1, "updated": "2027-01-01T00:00:00+00:00"}
        path.write_text(json.dumps({"tests": {one: {"mean": 2907.0}, two: blended, failed: measured}}), encoding="utf-8")
        self.assertEqual(testing.load_measurements(path)[two], 0.0008)
        code, text, _ = self.run_suite()
        self.assertEqual(code, 1, text)
        stored = json.loads(path.read_text(encoding="utf-8"))["tests"]
        self.assertLess(stored[one]["mean"], 1)
        self.assertEqual(stored[one]["runs"], 1)
        self.assertLess(stored[two]["mean"], 0.5)
        self.assertEqual((stored[two]["runs"], stored[two]["max"]), (3, 0.0008))
        self.assertEqual(stored[failed], measured)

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
        self.assertTrue((self.badges / "docs/badges/baseline.svg").is_file())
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
from loaf.testgroups import optional
MARKERS = Path({str(markers)!r})
@optional("network")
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
from loaf.testgroups import optional
MARKERS = Path({str(markers)!r})
@optional("docker")
class TerminalServerDockerTests(unittest.TestCase):
    def test_waits_for_mcpo(self):
        (MARKERS / "terminal").touch()
        deadline = time.monotonic() + 2
        while not (MARKERS / "mcpo").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue((MARKERS / "mcpo").exists(), "terminal ran before the other group")
""")
        code, text, _ = self.run_suite(verbose=2, jobs=2, parts=("docker", "network"))
        self.assertEqual(code, 0, text)
        self.assertIn("test_waits_for_terminal ... PASS", text)
        self.assertIn("test_waits_for_mcpo ... PASS", text)
        self.assertIn("  Chat services and tools (docker): OK (1 passed)", text)
        self.assertIn("  Chat services and tools (network): OK (1 passed)", text)
        self.assertIn("\nTotal\n  OK (2 passed)", text)

    # A test of a part that the selection leaves out is deselected, not skipped; a plain unittest run skips it at call
    # time and names the command that runs it, while an extended test runs there.
    def test_an_unselected_part_is_deselected(self):
        self.add("training", PASSING)
        self.add("docker", """\
import unittest
from loaf.testgroups import optional
class DockerTests(unittest.TestCase):
    @optional("docker")
    def test_container(self): pass
    @optional("extended")
    def test_slow(self): pass
""")
        code, text, _ = self.run_suite(verbose=2)
        self.assertEqual(code, 0, text)
        self.assertIn("SampleTests.test_one ... PASS", text)
        self.assertNotIn("test_container", text)
        self.assertNotIn("test_slow", text)
        self.assertIn("Ran 1 test", text)
        self.assertIn("Research and training\n", text)

        code, text, _ = self.run_suite(verbose=2, parts=("docker", "extended"))
        self.assertEqual(code, 0, text)
        self.assertIn("Setup and deployment (docker)\n", text)
        self.assertLess(text.index("Setup and deployment (extended)"), text.index("Setup and deployment (docker)"))
        self.assertIn("DockerTests.test_container ... PASS", text)
        self.assertIn("Ran 2 tests", text)

        with patch.object(testgroups, "ENABLED", set()):
            result = unittest.TextTestRunner(stream=io.StringIO()).run(
                unittest.defaultTestLoader.loadTestsFromName(f"{self.package}.test_docker"))
        self.assertEqual([reason for _, reason in result.skipped], ["Run: loaf test docker test_docker.DockerTests.test_container"])
        self.assertEqual(result.testsRun, 2)

    # Parts ∩ groups ∩ test names; a name of no test is an error.
    def test_groups_and_names_narrow_the_selection(self):
        self.add("training", PASSING)
        self.add("config", PASSING.replace("SampleTests", "ConfigTests") + "    def test_two(self): pass\n")
        for selection, expected in (
                ({"groups": ("config",)}, 2),
                ({"groups": ("config", "research")}, 3),
                ({"names": ("test_config.ConfigTests.test_two",)}, 1),
                ({"names": ("test_config", "test_training.SampleTests")}, 3),
                ({"groups": ("research",), "names": ("test_config",)}, 0)):
            with self.subTest(selection=selection):
                self.forget()
                code, text, _ = self.run_suite(**selection)
                if expected:
                    self.assertEqual(code, 0, text)
                    self.assertIn(f"Ran {expected} test", text)
                else:
                    self.assertEqual(code, 5, text)
                    self.assertIn("No test matches the selection.", text)
        code, text, _ = self.run_suite(names=("test_config.Missing",))
        self.assertEqual(code, 2)
        self.assertIn("No test is named test_config.Missing.", text)

    # The runtime limits filter by the estimates: --max-total-runtime keeps the fastest tests while they fit, with the
    # fixture of a class once; an unmeasured test counts with its part's score scaled to this host.
    def test_runtime_limits_select_by_the_estimates(self):
        self.add("config", """\
import unittest
class FixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): pass
    def test_a(self): pass
    def test_b(self): pass
class PlainTests(unittest.TestCase):
    def test_c(self): pass
    def test_d(self): pass
    def test_unmeasured(self): pass
""")
        seconds = {"FixtureTests.test_a": 0.1, "FixtureTests.test_b": 0.3, "PlainTests.test_c": 0.2, "PlainTests.test_d": 0.6,
                   "FixtureTests.setUpClass": 0.5}
        stored = {f"{self.package}.test_config.{name}": value for name, value in seconds.items()}
        (self.runtime / testing.RUNTIME_FILE).write_text(json.dumps({"tests": stored}), encoding="utf-8")
        suite = unittest.defaultTestLoader.discover(str(self.tests), top_level_dir=str(self.tests.parent))
        tests = list(testing.test_cases(suite))
        estimates = testing.Estimates(tests, testing.load_measurements(self.runtime / testing.RUNTIME_FILE))
        # Measured baseline tests average 0.3 s against a score of 0.02: the host factor is 15.
        self.assertAlmostEqual(estimates(f"{self.package}.test_config.PlainTests.test_unmeasured"), 0.3)
        self.assertFalse(estimates.measured(f"{self.package}.test_config.PlainTests.test_unmeasured"))

        def chosen(**limits):
            selected, _ = testing.select(tests, estimates, testing.TestSelection(**limits))
            return sorted(testgroups.short_id(test.id()).split(".", 1)[1] for test in selected)

        # A test alone needs the fixture of its class: test_a costs 0.6 s, test_b 0.8 s.
        self.assertEqual(chosen(max_runtime=0.3), ["PlainTests.test_c", "PlainTests.test_unmeasured"])
        self.assertEqual(chosen(max_runtime=0.6), ["FixtureTests.test_a", "PlainTests.test_c", "PlainTests.test_d",
                                                   "PlainTests.test_unmeasured"])
        self.assertEqual(chosen(min_runtime=0.6), ["FixtureTests.test_b"])
        self.assertEqual(chosen(min_runtime=0.2, max_runtime=0.6), ["FixtureTests.test_a", "PlainTests.test_d",
                                                                    "PlainTests.test_unmeasured"])
        # 0.1 + 0.5 (fixture) + 0.2 + 0.3 (test_b) = 1.1; the unmeasured 0.3 s test ties with test_b and sorts after it.
        self.assertEqual(chosen(max_total_runtime=1.1), ["FixtureTests.test_a", "FixtureTests.test_b", "PlainTests.test_c"])
        # The prefix stops at the first test that does not fit, although a later one would.
        self.assertEqual(chosen(max_total_runtime=0.55), [])
        self.assertEqual(chosen(max_total_runtime=0.6), ["FixtureTests.test_a"])
        self.assertAlmostEqual(testing.predicted_seconds(tests, estimates), 2.0)

    # A dry run prints the selection and runs nothing; -v lists each test with its estimate.
    def test_a_dry_run_lists_the_selection(self):
        self.add("training", PASSING)
        self.add("docker", """\
import unittest
from loaf.testgroups import optional
@optional("docker")
class DockerTests(unittest.TestCase):
    def test_container(self): raise AssertionError("ran")
""")
        code, text, shown = self.run_suite(verbose=1, dry_run=True, parts=("baseline", "docker"))
        self.assertEqual(code, 0, text)
        self.assertIn("Selected 2 of 2 tests: parts baseline, docker.", shown)
        self.assertRegex(shown, r"Research and training +1 +- +1\n")
        self.assertRegex(shown, r"Setup and deployment +- +1 +1\n")
        self.assertIn("2 tests have no measurement and count with their part's estimate (marked *).", shown)
        self.assertRegex(shown, r"s\* docker +test_docker.DockerTests.test_container\n")
        self.assertFalse((self.runtime / testing.RUNTIME_FILE).exists())
        self.assertFalse((self.runtime / testing.FAILED_FILE).exists())

    # loaf test failed reruns what failed, a failed class fixture its whole class.
    def test_failed_reruns_the_failures_of_the_most_recent_run(self):
        self.add("failing", FAILING)
        self.add("fixture", """\
import unittest
class BrokenFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): raise RuntimeError("fixture")
    def test_a(self): pass
    def test_b(self): pass
""")
        code, text, _ = self.run_suite(failed=True)
        self.assertEqual((code, "The most recent run had no failed tests." in text), (0, True))
        self.assertEqual(self.run_suite()[0], 1)
        self.assertEqual(testing.load_failed(self.runtime),
                         ["test_fixture.BrokenFixtureTests", "test_failing.FailingTests.test_fails"])
        code, text, _ = self.run_suite(verbose=2, failed=True, parts=testgroups.PART_NAMES)
        self.assertEqual(code, 1)
        self.assertIn("Ran 1 test", text)
        self.assertNotIn("test_skipped", text)

    # The moving mean of a baseline test above 1 s, and of an extended test below 0.25 s, gets a note after the run.
    def test_a_test_that_drifts_out_of_its_part_gets_a_note(self):
        self.add("config", """\
import unittest
from loaf.testgroups import optional
class ConfigTests(unittest.TestCase):
    def test_grew(self): pass
    @optional("extended")
    def test_shrank(self): pass
    def test_fine(self): pass
""")
        # A measured entry; a bare mean of an older launcher would be replaced by this run's sample.
        stored = {f"{self.package}.test_config.ConfigTests.test_grew": {"mean": 9.0, "min": 9.0, "max": 9.0, "runs": 4},
                  f"{self.package}.test_config.ConfigTests.test_shrank": 0.0,
                  f"{self.package}.test_config.ConfigTests.test_fine": 0.0}
        (self.runtime / testing.RUNTIME_FILE).write_text(json.dumps({"tests": stored}), encoding="utf-8")
        code, text, _ = self.run_suite(parts=("baseline", "extended"))
        self.assertEqual(code, 0, text)
        self.assertIn('Note: 1 baseline tests take more than 1 s; mark them @optional("extended"):\n'
                      "  test_config.ConfigTests.test_grew (", text)
        self.assertIn('Note: 1 extended tests take less than 0.25 s; remove their @optional("extended"):\n'
                      "  test_config.ConfigTests.test_shrank (", text)
        self.assertNotIn("test_fine", text)

    # Durations take ms, s, min and h; a bare number counts as seconds.
    def test_durations(self):
        for text, seconds in (("500ms", 0.5), ("0.5s", 0.5), ("5min", 300), ("1h", 3600), ("2", 2), (".25 s", 0.25)):
            with self.subTest(text=text):
                self.assertAlmostEqual(config.duration(text), seconds)
        for text in ("-1s", "nan", "inf", "5 parsecs", "1e3s", "", "s", "9" * 400):
            with self.subTest(text=text), self.assertRaises(ValueError):
                config.duration(text)

    # last.json keeps the words and options of the most recent selection; an unusable file counts as none.
    def test_the_last_selection_is_kept(self):
        self.assertIsNone(testing.load_last(self.runtime))
        testing.save_last(self.runtime, ["docker", "lotse"], {"min_runtime": None, "max_runtime": 0.5,
                                                              "max_total_runtime": None})
        self.assertEqual(testing.load_last(self.runtime), {"words": ["docker", "lotse"], "min_runtime": None,
                                                           "max_runtime": 0.5, "max_total_runtime": None,
                                                           "full": False})
        testing.save_last(self.runtime, ["power-loss"], {}, True)
        self.assertTrue(testing.load_last(self.runtime)["full"])
        for text in ("[]", '{"words": [1]}', '{"words": [], "max_runtime": -1}', '{"words": [], "full": 1}', "{"):
            (self.runtime / testing.LAST_FILE).write_text(text, encoding="utf-8")
            self.assertIsNone(testing.load_last(self.runtime), text)

    # --full: the tests read the profile, the summary and the record name it, and its runtimes stay apart.
    # Fake test images for the Test images group: each build only writes to the log; an image without a tag needs no
    # Docker. Sample modules import them from the package's images module.
    def add_images(self):
        log = self.root / "log"
        log.write_text("", encoding="utf-8")
        environment = patch.dict(os.environ, {"SAMPLE_LOG": str(log)})
        environment.start()
        self.addCleanup(environment.stop)
        (self.tests / "images.py").write_text("""\
import os
from pathlib import Path
import time
from loaf import testing
from loaf.testing import TestImage

LOG = Path(os.environ["SAMPLE_LOG"])

# Appending keeps the lines of parallel tests whole.
def log(text):
    with LOG.open("a") as handle:
        handle.write(text + ",")

def builder(name, error=None, seconds=0):
    def build(reference):
        log(f"build {name}")
        time.sleep(seconds)
        if error:
            raise RuntimeError(error)
    return build

A = TestImage("Image A", builder("A"))
B = TestImage("Image B", builder("B"))
UNUSED = TestImage("Image C", builder("C"))
BROKEN = TestImage("Broken image", builder("broken", error="no network"))
SLOW = TestImage("Undeclared image", builder("slow", seconds=0.05))
TAGGED = TestImage("Tagged image", builder("tagged"), tag="sample/tagged:" + testing.RUN_TAG)
KEPT = TestImage("Kept image", builder("kept"), tag="sample/kept:0123456789ab", keep=True)
""", encoding="utf-8")
        return log

    def sample(self, source):
        return f"import unittest\nfrom loaf.testgroups import optional\nfrom loaf.testing import images\n" \
               f"from {self.package}.images import *\n{source}"

    # The images of the selected tests build once each, after the baseline and right before the first suite that needs
    # one; their builds go to the step test-images, not to the tests. A nested run gives the outer run its images back.
    def test_images_build_once_before_the_first_suite_that_needs_them(self):
        log = self.add_images()
        self.add("config", self.sample("""\
class ConfigTests(unittest.TestCase):
    def test_baseline(self): log("baseline")
@optional("docker")
class ConfigDockerTests(unittest.TestCase):
    def test_docker(self): log("docker config")
"""))
        self.add("docker", self.sample("""\
@optional("docker")
@images(A)
class DockerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        log("suite")
        A.ensure(cls)
    def test_a(self): A.ensure(self)
    @images(B, A)
    def test_b(self): B.ensure(self)
"""))
        self.add("dataprep", self.sample("""\
@optional("cpu")
@images(UNUSED)
class DataprepCpuTests(unittest.TestCase):
    def test_c(self): UNUSED.ensure(self)
"""))
        outer = testing._image_run
        code, text, _ = self.run_suite(verbose=1, jobs=1, parts=("baseline", "docker"))
        self.assertEqual(code, 0, text)
        self.assertIs(testing._image_run, outer)
        self.assertEqual(log.read_text(encoding="utf-8"), "baseline,docker config,build A,build B,suite,")
        self.assertLess(text.index("\nTest images\n"), text.index("\nSetup and deployment (docker)\n"))
        self.assertGreater(text.index("\nTest images\n"), text.index("\nConfiguration and credentials (docker)\n"))
        path = self.runtime / testing.RUNTIME_FILE
        stored = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(set(stored["steps"][testing.IMAGE_STEP]), {"Image A", "Image B"})
        self.assertFalse({"Image A", "Image B"} & set(stored["tests"]))
        # -vv reports each test and saves no runtimes.
        before = path.read_text(encoding="utf-8")
        code, text, _ = self.run_suite(verbose=2, jobs=1, parts=("baseline", "docker"))
        self.assertEqual(code, 0, text)
        self.assertIn("Image A ... PASS", text)
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    # The images of the parallel batch are built before the batch, not beside it.
    def test_images_of_parallel_suites_build_before_the_batch(self):
        log = self.add_images()
        self.add("terminal_server", self.sample("""\
@optional("docker")
class TerminalServerDockerTests(unittest.TestCase):
    def test_terminal(self): log("terminal")
"""))
        self.add("mcpo", self.sample("""\
@optional("network")
class McpoWorkflowTests(unittest.TestCase):
    @images(A)
    def test_mcpo(self): A.ensure(self); log("mcpo")
"""))
        code, text, _ = self.run_suite(jobs=2, parts=("docker", "network"))
        self.assertEqual(code, 0, text)
        self.assertTrue(log.read_text(encoding="utf-8").startswith("build A,"), log.read_text(encoding="utf-8"))

    # A failed build is one error in Test images; its dependent class errs at once, with no second build, and loaf test
    # failed reruns the class.
    def test_a_failed_image_errs_its_dependents_without_a_second_build(self):
        log = self.add_images()
        self.add("docker", self.sample("""\
@optional("docker")
@images(BROKEN)
class DockerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): BROKEN.ensure(cls)
    def test_a(self): pass
    def test_b(self): pass
@optional("docker")
@images(BROKEN)
class ShellHelperTests(unittest.TestCase):
    def test_c(self): BROKEN.ensure(self)
"""))
        code, text, _ = self.run_suite(parts=("docker",))
        self.assertEqual(code, 1, text)
        self.assertEqual(log.read_text(encoding="utf-8"), "build broken,")
        self.assertIn("Broken image ... ERROR", text)
        self.assertIn("no network", text)
        self.assertIn("failed to build; see Test images", text)
        self.assertCountEqual(testing.load_failed(self.runtime),
                              ["test_docker.DockerTests", "test_docker.ShellHelperTests.test_c"])

    # A failed precondition stops the run before any image is built.
    def test_a_failed_precondition_stops_before_the_images(self):
        log = self.add_images()
        self.add("docker", self.sample("""\
from loaf.testing import Precondition
def missing(): raise AssertionError("Install the tool.")
@optional("docker")
@images(A)
class DockerTests(unittest.TestCase):
    preconditions = (Precondition("Sample tool", missing),)
    def test_a(self): A.ensure(self)
"""))
        code, text, _ = self.run_suite(parts=("docker",))
        self.assertEqual(code, 1, text)
        self.assertEqual(log.read_text(encoding="utf-8"), "")

    # An image that a fixture builds itself, undeclared, has its build noted: the fixture's sample is not saved.
    def test_a_build_inside_a_fixture_drops_its_sample_with_a_note(self):
        self.add_images()
        self.add("docker", self.sample("""\
@optional("docker")
class DockerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): SLOW.ensure(cls)
    def test_a(self): pass
"""))
        with patch.object(testing, "BUILD_NOTE_SECONDS", 0.01):
            code, text, _ = self.run_suite(parts=("docker",))
        self.assertEqual(code, 0, text)
        self.assertIn("Note: 1 runtimes were not saved: images were built inside them: "
                      "test_docker.DockerTests.setUpClass", text)
        stored = json.loads((self.runtime / testing.RUNTIME_FILE).read_text(encoding="utf-8"))["tests"]
        self.assertIsNone(stored[f"{self.package}.test_docker.DockerTests.setUpClass"])
        self.assertIsNotNone(stored[f"{self.package}.test_docker.DockerTests.test_a"])

    # The run removes the tagged images that it built, also after Ctrl-C; a kept image stays.
    def test_built_images_are_removed_after_an_interrupt_and_kept_ones_stay(self):
        log = self.add_images()
        self.add("docker", self.sample("""\
@optional("docker")
@images(TAGGED, KEPT)
class DockerTests(unittest.TestCase):
    def test_a(self): raise KeyboardInterrupt
"""))
        with patch.object(testing.subprocess, "run",
                          side_effect=lambda args, **_: testing.subprocess.CompletedProcess(args, 1)) as docker:
            code, text, _ = self.run_suite(parts=("docker",))
        self.assertEqual(code, 130, text)
        self.assertEqual(log.read_text(encoding="utf-8"), "build tagged,build kept,")
        calls = [call.args[0] for call in docker.call_args_list]
        self.assertIn(["docker", "image", "inspect", "sample/kept:0123456789ab"], calls)
        self.assertEqual([args for args in calls if args[:3] == ["docker", "image", "rm"]],
                         [["docker", "image", "rm", f"sample/tagged:{testing.RUN_TAG}"]])

    # The dry run names the images with their last build, or the default for one never built, and builds nothing.
    def test_a_dry_run_predicts_the_images_from_their_last_build(self):
        log = self.add_images()
        self.add("docker", self.sample("""\
@optional("docker")
@images(A, B)
class DockerTests(unittest.TestCase):
    def test_a(self): pass
"""))
        (self.runtime / testing.RUNTIME_FILE).write_text(json.dumps(
            {"steps": {testing.IMAGE_STEP: {"Image A": {"mean": 400.0, "last": 3.0, "runs": 2}}}}), encoding="utf-8")
        code, text, shown = self.run_suite(verbose=1, dry_run=True, parts=("docker",))
        self.assertEqual(code, 0, text)
        self.assertIn("Test images: 2, predicted 2m03s\n", shown)
        self.assertIn("      3.000s  image      Image A\n", shown)
        self.assertIn("    120.000s* image      Image B\n", shown)
        self.assertEqual(log.read_text(encoding="utf-8"), "")

    # An image counts in the ETA with its prediction, but neither in the host factor nor in the note on measurements.
    def test_progress_counts_images_in_the_eta_only(self):
        case = testing.ImageCase(testing.TestImage("Image A", lambda reference: None))
        test = unittest.FunctionTestCase(lambda: None)
        progress = testing.TestProgress([(testing.IMAGE_GROUP, [case]), ("Group", [test])], {},
                                        images={"Image A": 50.0})
        self.assertEqual(progress.estimate("Image A"), 50.0)
        self.assertEqual((progress.scored, progress.unmeasured), ({test.id()}, {test.id()}))
        progress.samples["Image A"] = 900.0
        self.assertEqual(progress.host_factor(), 1.0)

    def test_the_full_profile_is_named_and_measured_apart(self):
        self.add("power_loss", """\
import os
import unittest
from loaf import testgroups
from loaf.testgroups import optional
@optional("power-loss")
class PowerLossTests(unittest.TestCase):
    def test_profile(self): self.assertEqual(testgroups.FULL, os.environ["SAMPLE_FULL"] == "1")
""")
        name = self.name("test_power_loss.PowerLossTests.test_profile")
        for full in (False, True):
            with self.subTest(full=full), patch.dict(os.environ, {"SAMPLE_FULL": str(int(full))}):
                code, text, _ = self.run_suite(verbose=1, write_badges=True, parts=("power-loss",), full=full)
                self.assertEqual(code, 0, text)
                profile = "full" if full else "small"
                self.assertIn(f"(power-loss, {profile})", text)
                record = (self.badges / "docs/records/testing.md").read_text(encoding="utf-8")
                self.assertIn(f"Parts: `power-loss` ({profile}).", record.split("\n## ", 2)[1])
                self.assertFalse(testgroups.FULL)
        stored = testing.load_measurements(self.runtime / testing.RUNTIME_FILE)
        self.assertIsNotNone(stored[name])
        self.assertIsNotNone(stored[name + "[full]"])
        # A small run keeps the full runtimes, and each profile estimates with its own.
        stored[name], stored[name + "[full]"] = 1.0, 900.0
        testing.write_json(self.runtime / testing.RUNTIME_FILE, {"tests": stored})
        for full, seconds in ((False, "1.000s"), (True, "900.000s")):
            _, _, shown = self.run_suite(verbose=1, parts=("power-loss",), full=full, dry_run=True)
            self.assertIn(f"{seconds}  power-loss", shown)
            self.assertIn(f"parts power-loss ({'full' if full else 'small'})", shown)
        self.run_suite(parts=("power-loss",))
        self.assertEqual(testing.load_measurements(self.runtime / testing.RUNTIME_FILE)[name + "[full]"], 900.0)

    def test_parallel_results_merge_failures_skips_and_badges(self):
        self.add("mcpo", """\
import unittest
from loaf.testgroups import optional
@optional("network")
class McpoWorkflowTests(unittest.TestCase):
    def test_passes(self): pass
    @unittest.skip("parallel skip")
    def test_skipped(self): pass
""")
        self.add("terminal_server", """\
import unittest
from loaf.testgroups import optional
@optional("docker")
class TerminalServerDockerTests(unittest.TestCase):
    def test_passes(self): pass
    def test_fails(self): self.fail("parallel failure")
""")
        code, text, _ = self.run_suite(write_badges=True, jobs=2, parts=("docker", "network"))
        self.assertEqual(code, 1)
        self.assertIn("test_fails ... FAIL", text)
        self.assertIn("parallel failure", text)
        self.assertIn("Ran 4 tests", text)
        self.assertIn("FAILED (failures=1, skipped=1)", text)
        record = (self.badges / "docs/records/testing.md").read_text(encoding="utf-8")
        self.assertIn("| Group | docker | network |\n| --- | ---: | ---: |\n| Chat services and tools | 1/2 | 1/1 |\n"
                      "| **Total** | 1/2 | 1/1 |", record)
        self.assertIn("Parts: `docker`, `network`.", record)
        self.assertIn("1/2 passed", (self.badges / "docs/badges/docker.svg").read_text(encoding="utf-8"))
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
from loaf.testgroups import optional
MARKERS = Path({str(markers)!r})
ACTIVE = MARKERS / "active"
@optional("docker")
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
@optional("docker")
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
from loaf.testgroups import optional
ORDER = Path({str(markers / 'order')!r})
@optional("browser")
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
from loaf.testgroups import optional
@optional("network")
class McpoWorkflowTests(unittest.TestCase):
    def test_fast(self): pass
""")
        self.add("terminal_server", """\
import unittest
from loaf.testgroups import optional
@optional("docker")
class TerminalServerDockerTests(unittest.TestCase):
    def test_fast(self): pass
""")
        code, text, _ = self.run_suite(jobs=2, parts=testgroups.PART_NAMES)
        self.assertEqual(code, 0, text)
        self.assertEqual((markers / "setup").read_text(encoding="utf-8"), "once")
        self.assertEqual((markers / "teardown").read_text(encoding="utf-8"), "once")
        self.assertEqual((markers / "order").read_text(encoding="utf-8"), "setup,1,2,3,")
        # The class fixtures were timed under their class.
        stored = testing.load_measurements(self.runtime / testing.RUNTIME_FILE)
        self.assertIsNotNone(stored[f"{self.package}.test_docker.DockerTests.setUpClass"])
        self.assertIsNotNone(stored[f"{self.package}.test_browser_workflow.Steps.setUpClass"])

    def test_parallel_results_keep_their_captured_output_in_the_log(self):
        self.add("mcpo", """\
import sys
import unittest
from loaf.testgroups import optional
@optional("network")
class McpoWorkflowTests(unittest.TestCase):
    def test_a(self):
        print("OUTPUT-A")
        print("ERROR-A", file=sys.stderr)
""")
        self.add("terminal_server", """\
import sys
import unittest
from loaf.testgroups import optional
@optional("docker")
class TerminalServerDockerTests(unittest.TestCase):
    def test_b(self):
        print("OUTPUT-B")
        print("ERROR-B", file=sys.stderr)
""")
        log = io.StringIO()
        output = testing.TestOutput(io.StringIO(), log)
        code, text, _ = self.run_suite(output=output, jobs=2, parts=("docker", "network"))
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
from loaf.testgroups import optional
@optional("network")
class McpoWorkflowTests(unittest.TestCase):
    def test_a(self): time.sleep(0.02)
""")
        self.add("terminal_server", """\
import time
import unittest
from loaf.testgroups import optional
@optional("docker")
class TerminalServerDockerTests(unittest.TestCase):
    def test_b(self): time.sleep(0.02)
""")
        code, text, _ = self.run_suite(jobs=1, parts=("docker", "network"))
        self.assertEqual(code, 0, text)
        self.assertNotIn("Chat services", text)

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
