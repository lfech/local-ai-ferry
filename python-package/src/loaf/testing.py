"""Order checkout tests and report one result for each case."""

from collections import Counter
from functools import partial
import os
from pathlib import Path
import sys
import unittest

from .badges import BadgeResult, update_badges
from .locks import AlreadyRunningError


# Keep fixtures together while putting local checks before live workflows.
TEST_GROUPS = (
    ("Configuration and CLI", (
        "test_config", "test_launcher.ModelListTests", "test_launcher.CommandDisplayTests",
        "test_launcher.LockTests", "test_launcher.PlanTests", "test_launcher.HelpTests",
        "test_launcher.CliTests", "test_readiness", "test_integrations", "test_completion",
        "test_docker.CommandRunnerTests", "test_docker.ModelScratchTests",
    )),
    ("Setup and deployment", ("test_deployment", "test_setup", "test_cleanup")),
    ("Archives and resources", (
        "test_resources", "test_transfer.ArchiveValidationTests", "test_transfer.ProgressTests",
        "test_transfer.ModelTransferTests", "test_transfer.VolumeRestoreTests", "test_transfer",
    )),
    ("Packaging and documentation", ("test_documentation", "test_release", "test_package")),
    ("WebUI, Open Terminal and MCPO unit tests", (
        "test_open_webui_filter", "test_terminal_server.TerminalServerSettingsTests",
        "test_terminal_server.ProvisionerTests", "test_terminal_server.RunnerTests",
        "test_mcpo.McpoDefinitionTests",
    )),
    ("Other checkout tests", ()),
    ("Model catalog", ("test_catalog",)),
    ("Docker and Debian package workflows", (
        "test_docker.ComposeContractTests", "test_docker.BuiltImageTests", "test_docker.ShellHelperTests",
        "test_docker.DockerTests", "test_debian",
    )),
    ("Open Terminal and MCPO workflows", ("test_terminal_server.TerminalServerDockerTests", "test_mcpo.McpoWorkflowTests")),
    ("Model serving and transfer", ("test_docker_gpu",)),
)
MODEL_WORKFLOW_ORDER = {
    name: order for order, name in enumerate((
        "test_download_exports_source_and_display_alias_modelfiles",
        "test_import_only_rebuilds_a_missing_manifest_without_starting_webui",
        "test_explicit_import_refresh_replays_new_definition_before_webui_reopens",
        "test_invalid_modelfile_blocks_serving_until_the_definition_is_fixed",
        "test_offline_inference_uses_the_selected_device_at_default_context",
        "test_model_archive_mirrors_the_store_without_restarting_connected_services",
    ))
}
COLORS = {"PASS": 32, "OK": 32, "SKIP": 33, "SKIPPED": 33, "XFAIL": 33,
          "FAIL": 31, "ERROR": 31, "XPASS": 31, "FAILED": 31}
FAILURE_STATUSES = {"FAIL", "ERROR", "XPASS"}
COUNT_LABELS = {"PASS": "passed", "FAIL": "failed", "ERROR": "with errors", "SKIP": "skipped",
                "XFAIL": "expected failures", "XPASS": "unexpected passes"}


def test_cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from test_cases(item)
        else:
            yield item


def grouped_suites(suite):
    order = {selector: (group, priority) for group, (_, selectors) in enumerate(TEST_GROUPS)
             for priority, selector in enumerate(selectors)}
    fallback, = (group for group, (_, selectors) in enumerate(TEST_GROUPS) if not selectors)

    def position(test):
        case = type(test)
        module = case.__module__.rsplit(".", 1)[-1]
        group, priority = order.get(f"{module}.{case.__name__}", order.get(module, (fallback, 0)))
        method = (MODEL_WORKFLOW_ORDER.get(test._testMethodName, len(MODEL_WORKFLOW_ORDER))
                  if module == "test_docker_gpu" else 0)
        return group, priority, method

    buckets = [[] for _ in TEST_GROUPS]
    for test in sorted(test_cases(suite), key=position):
        buckets[position(test)[0]].append(test)
    return [(title, unittest.TestSuite(tests)) for (title, _), tests in zip(TEST_GROUPS, buckets) if tests]


class GroupedResult(BadgeResult):
    def __init__(self, stream, descriptions, verbosity, *, verbose, color):
        super().__init__(stream, descriptions, verbosity)
        self.verbose = verbose
        self.color = color
        self.case = None
        self.fixtures = {}

    def status(self, label):
        return f"\x1b[{COLORS[label]}m{label}\x1b[0m" if self.color else label

    def start_group(self, title):
        self.group = Counter()
        self.stream.writeln(f"\n{title}")
        self.stream.flush()

    def finish_group(self):
        self.show_fixtures()
        label = ("FAILED" if self.group.keys() & FAILURE_STATUSES else
                 "SKIPPED" if self.group.keys() == {"SKIP"} else "OK")
        counts = ", ".join(f"{self.group[status]} {description}" for status, description in COUNT_LABELS.items()
                           if self.group[status])
        self.stream.writeln(f"  {self.status(label)} ({counts})")
        self.stream.flush()

    def startTest(self, test):
        self.show_fixtures()
        self.case = test
        self.before = tuple(map(len, self.outcomes()))
        super().startTest(test)
        if self.verbose:
            self.stream.write(f"  {test.id()} ... ")
            self.stream.flush()

    def outcomes(self):
        return self.errors, self.failures, self.unexpectedSuccesses, self.expectedFailures, self.skipped

    def stopTest(self, test):
        errors, failures, unexpected, expected, skipped = (
            items[start:] for items, start in zip(self.outcomes(), self.before)
        )
        if errors or failures:
            self.show_result(test.id(), "ERROR" if errors else "FAIL")
            for event, details in (*errors, *failures):
                self.show_details(event.id().removeprefix(test.id()).strip(), details)
        elif unexpected or expected:
            self.show_result(test.id(), "XPASS" if unexpected else "XFAIL")
        elif skipped and test not in self.passed:
            reasons = ", ".join(dict.fromkeys(reason for _, reason in skipped))
            self.show_result(test.id(), "SKIP", reasons)
        else:
            note = f"skipped subtests={len(skipped)}" if skipped else ""
            self.show_result(test.id(), "PASS", note)
        self.case = None
        super().stopTest(test)

    def addError(self, test, err):
        super().addError(test, err)
        if self.case is None:
            self.fixtures.setdefault((test.id(), "ERROR"), []).append(self.errors[-1][1])

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        if self.case is None:
            self.fixtures.setdefault((test.id(), "SKIP"), []).append(reason)

    def show_fixtures(self):
        for (name, label), details in self.fixtures.items():
            self.show_result(name, label, ", ".join(dict.fromkeys(details)) if label == "SKIP" else "")
            if label == "ERROR":
                for trace in details:
                    self.show_details("", trace)
        self.fixtures.clear()

    def show_result(self, name, label, note=""):
        self.group[label] += 1
        if self.verbose or label in FAILURE_STATUSES:
            if self.case is None or not self.verbose:
                self.stream.write(f"  {name} ... ")
            self.stream.writeln(self.status(label) + (f" ({note})" if note else ""))
            self.stream.flush()

    def show_details(self, name, details):
        if name:
            self.stream.writeln(f"    {name}")
        for line in details.splitlines():
            self.stream.writeln(f"    {line}" if line else "")

    def _restoreStdout(self):
        # Tracebacks already include captured output. Avoid echoing it again.
        self._mirrorOutput = False
        super()._restoreStdout()

    def printErrors(self):
        # Errors are printed with their cases or group fixtures.
        pass


def run(tests_dir, *, verbose, write_badges):
    tests_dir = Path(tests_dir)
    suite = unittest.defaultTestLoader.discover(str(tests_dir), top_level_dir=str(tests_dir.parent))
    groups = grouped_suites(suite)
    if not groups:
        print(f"No tests discovered in {tests_dir}.", file=sys.stderr)
        return 5

    def run_groups(result):
        for title, group in groups:
            if result.shouldStop:
                break
            result.start_group(title)
            group.run(result)
            # Each top-level suite tears down its last fixture. Start the next suite fresh.
            result._previousTestClass = None
            result.finish_group()

    color = sys.stderr.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"
    runner = unittest.TextTestRunner(
        verbosity=0, warnings=None if sys.warnoptions else "default", buffer=True,
        resultclass=partial(GroupedResult, verbose=verbose, color=color),
    )
    result = runner.run(run_groups)
    if write_badges:
        try:
            update_badges(tests_dir.parent.parent, result)
        except (OSError, UnicodeError, AlreadyRunningError) as exc:
            print(f"Could not update test badges: {exc}", file=sys.stderr)
            return 1
    return int(not result.wasSuccessful())
