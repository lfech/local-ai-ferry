"""Tests for the test-suite dependency report."""

from contextlib import redirect_stdout
import io
import sys
import unittest
from unittest.mock import patch

from loaf import testdeps, testgroups


# VER-1
class TestDepsTests(unittest.TestCase):
    # With every probe satisfied, all parts report ready in the order of testgroups.PARTS.
    @unittest.skipIf(sys.version_info < (3, 11), "The baseline requires Python 3.11 or newer.")
    def test_every_suite_is_ready_with_all_dependencies(self):
        with (
            patch.object(testdeps.shutil, "which", return_value="/usr/bin/tool"),
            patch.object(testdeps.importlib.util, "find_spec", return_value=object()),
            patch.object(testdeps, "docker_release", return_value=(True, 28)),
            patch.object(testdeps, "gpu_available", return_value=True),
            patch.object(testdeps, "network_available", return_value=True),
            patch.object(testdeps, "image_available", return_value=True),
        ):
            statuses = testdeps.check("loaf")
        self.assertTrue(all(status.ok for status in statuses))
        self.assertEqual([status.suite.key for status in statuses], list(testgroups.PART_NAMES))
        self.assertEqual(testdeps.available_parts(statuses), testgroups.PART_NAMES)

    # Missing probes must surface the specific prerequisite names, not a generic gap.
    def test_missing_probes_name_the_suite_prerequisites(self):
        with (
            patch.object(testdeps.shutil, "which", return_value=None),
            patch.object(testdeps.importlib.util, "find_spec", return_value=None),
            patch.object(testdeps, "docker_release", return_value=(False, 0)),
            patch.object(testdeps, "gpu_available", return_value=False),
            patch.object(testdeps, "network_available", return_value=False),
            patch.object(testdeps, "image_available", return_value=False),
        ):
            statuses = {status.suite.key: status for status in testdeps.check("loaf")}
        self.assertTrue(statuses["baseline"].missing)
        self.assertIn("Docker Engine and Compose", statuses["docker"].missing)
        self.assertIn("NVIDIA GPU access", statuses["gpu"].missing)
        self.assertIn("aiohttp", statuses["docker"].missing)
        self.assertTrue(any(item.startswith("network ") for item in statuses["network"].missing))
        self.assertTrue(any(item.startswith("image ") for item in statuses["network"].missing))
        for status in statuses.values():
            self.assertFalse(status.ok)

    # Optional parts report skips, while verbose mode lists the missing items and the command of a ready part.
    def test_status_lines_mark_optional_gaps_as_skips(self):
        ready = testdeps.SuiteStatus(testdeps.SUITES[0], ())
        cpu = testdeps.SuiteStatus(testdeps.Suite("cpu", "CPU workflows", docker=True), ())
        missing = testdeps.SuiteStatus(testdeps.Suite("docker", "Docker", docker=True), ("Docker Engine and Compose",))
        with redirect_stdout(io.StringIO()) as output:
            self.assertTrue(testdeps.print_suites([ready, cpu, missing]))
        self.assertIn("  Baseline: [ok]\n", output.getvalue())
        self.assertIn("  Docker: [skip]\n", output.getvalue())
        with redirect_stdout(io.StringIO()) as output:
            testdeps.print_suites([ready, cpu, missing], verbose=True)
        self.assertIn("Baseline: [ok] ready; loaf test\n", output.getvalue())
        self.assertIn("CPU workflows: [ok] ready; loaf test cpu\n", output.getvalue())
        self.assertIn("Docker: [skip] missing: Docker Engine and Compose", output.getvalue())
        self.assertEqual(testdeps.available_parts([ready, cpu, missing]), ("baseline", "cpu"))

    # The baseline, which loaf test runs by default, warns and fails the overall check.
    def test_baseline_gap_fails_the_dependency_check(self):
        broken = testdeps.SuiteStatus(testdeps.SUITES[0], ("git",))
        with redirect_stdout(io.StringIO()) as output:
            self.assertFalse(testdeps.print_suites([broken]))
        self.assertIn("Baseline: [warn] missing: git", output.getvalue())

    # Every part has its suite of prerequisites, and every suite belongs to a part.
    def test_every_part_has_a_suite(self):
        self.assertEqual({suite.key for suite in testdeps.SUITES}, set(testgroups.PART_NAMES))
        self.assertEqual({part.suite for part in testgroups.PARTS} - {suite.key for suite in testdeps.SUITES}, set())
