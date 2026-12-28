"""Tests for the test-suite dependency report."""

from contextlib import redirect_stdout
import io
import sys
import unittest
from unittest.mock import patch

from loaf import testdeps


# VER-1
class TestDepsTests(unittest.TestCase):
    # With every probe satisfied, all suites report ready in a stable order.
    @unittest.skipIf(sys.version_info < (3, 11), "The CLI baseline requires Python 3.11 or newer.")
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
        self.assertEqual([status.suite.key for status in statuses],
                         ["cli", "research", "docker", "cpu", "gpu", "open-terminal", "catalog", "mcpo", "browser"])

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
        self.assertTrue(statuses["cli"].missing)
        self.assertIn("Docker Engine and Compose", statuses["docker"].missing)
        self.assertIn("NVIDIA GPU access", statuses["gpu"].missing)
        self.assertIn("aiohttp", statuses["open-terminal"].missing)
        self.assertTrue(any(item.startswith("network ") for item in statuses["catalog"].missing))
        self.assertTrue(any(item.startswith("image ") for item in statuses["mcpo"].missing))
        for status in statuses.values():
            self.assertFalse(status.ok)

    # Optional suites report skips, while verbose mode lists the missing items.
    def test_status_lines_mark_optional_gaps_as_skips(self):
        ready = testdeps.SuiteStatus(testdeps.SUITES[0], (), True)
        missing = testdeps.SuiteStatus(
            testdeps.Suite("docker", "Docker and Compose", "run_docker_tests", docker=True),
            ("Docker Engine and Compose",), False,
        )
        with redirect_stdout(io.StringIO()) as output:
            self.assertTrue(testdeps.print_suites([ready, missing]))
        self.assertIn("  CLI baseline: [ok]\n", output.getvalue())
        self.assertIn("  Docker and Compose: [skip]\n", output.getvalue())
        with redirect_stdout(io.StringIO()) as output:
            testdeps.print_suites([ready, missing], verbose=True)
        self.assertIn("Docker and Compose: [skip] missing: Docker Engine and Compose", output.getvalue())

    # The always-required CLI baseline warns and fails the overall check.
    def test_baseline_gap_fails_the_dependency_check(self):
        broken = testdeps.SuiteStatus(testdeps.SUITES[0], ("git",), False)
        with redirect_stdout(io.StringIO()) as output:
            self.assertFalse(testdeps.print_suites([broken]))
        self.assertIn("CLI baseline: [warn] missing: git", output.getvalue())
