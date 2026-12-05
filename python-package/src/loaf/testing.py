"""Order verification tests and report one result for each case."""

from collections import Counter
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass
from functools import partial
import json
from math import isfinite
import os
from pathlib import Path
import re
from shutil import get_terminal_size
import sys
from tempfile import NamedTemporaryFile
from threading import Event, Lock, Thread
from time import monotonic
from traceback import format_exc
from typing import Callable
import unittest

from .badges import BadgeResult, update_badges
from .locks import AlreadyRunningError, lock_file, shared_directory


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
    ("Packaging and documentation", ("test_documentation", "test_release", "test_signing", "test_package")),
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
    ("Model serving and transfer on CPU", ("test_docker_gpu.CpuModelWorkflowTests",)),
    ("Model serving and transfer on GPU", ("test_docker_gpu.GpuModelWorkflowTests",)),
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
RUNTIME_FILE = "runtime_measurements.json"
PRECONDITION_GROUP = "Test Precondition"
# Rough work scores in seconds on the reference host. A test inherits its group's score, and the host factor
# scales it from real measurements: estimate = capability_score * host_factor. The score is a heuristic work
# score for the test, not an AI model benchmark.
CAPABILITY_SCORES = {
    PRECONDITION_GROUP: 0.02,
    "Configuration and CLI": 0.03,
    "Setup and deployment": 0.05,
    "Archives and resources": 0.04,
    "Packaging and documentation": 0.05,
    "WebUI, Open Terminal and MCPO unit tests": 0.03,
    "Other checkout tests": 0.03,
    "Model catalog": 0.05,
    "Docker and Debian package workflows": 15.0,
    "Open Terminal and MCPO workflows": 30.0,
    "Model serving and transfer on CPU": 60.0,
    "Model serving and transfer on GPU": 120.0,
}
DEFAULT_CAPABILITY_SCORE = 0.05


def format_duration(seconds):
    """A compact ETA: 42s, 3m20s or 1h05m."""
    if seconds < 60:
        return f"{seconds:.0f}s"
    minutes, seconds = divmod(round(seconds), 60)
    if minutes < 60:
        return f"{minutes}m{seconds:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m"


@dataclass(frozen=True)
class Precondition:
    """An enabled suite's prerequisite, shared by name across tests."""

    name: str
    check: Callable[[], None]
    requires: tuple["Precondition", ...] = ()


class PreconditionCase(unittest.FunctionTestCase):
    record_badge = False

    def __init__(self, condition, passed):
        def check():
            for required in condition.requires:
                if required.name not in passed:
                    raise unittest.SkipTest(f"Requires {required.name}.")
            condition.check()
            passed.add(condition.name)

        super().__init__(check, description=condition.name)

    def id(self):
        return self.shortDescription()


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


def load_measurements(path):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise OSError(f"Test measurements must be a regular file: {path}")
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(stored, dict):
        raise ValueError("Expected a JSON object with test IDs and runtimes.")
    return {name: seconds for name, seconds in stored.items()
            if seconds is None or (type(seconds) in (int, float) and 0 <= seconds and isfinite(seconds))}


def save_measurements(path, discovered, samples):
    path.parent.mkdir(parents=True, exist_ok=True)
    with lock_file(path.with_suffix(".lock"), "Another test run is saving runtime measurements."):
        try:
            previous = load_measurements(path)
        except (UnicodeError, ValueError, OverflowError):
            previous = {}
        timings = {name: previous.get(name) for name in discovered}
        for name, seconds in samples.items():
            # Exponential moving mean with a quarter of the weight on the newest sample.
            mean_seconds = timings[name] if timings[name] is not None else seconds
            timings[name] = round(0.75 * mean_seconds + 0.25 * seconds, 6)
        with NamedTemporaryFile(mode="w", encoding="utf-8", prefix=".loaf-test-times-",
                                dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            try:
                json.dump(timings, handle, sort_keys=True, indent=2)
                handle.write("\n")
                handle.close()
                if shared_directory(path.parent):
                    temporary.chmod(0o660)
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)


def statically_skipped(test):
    return (getattr(type(test), "__unittest_skip__", False)
            or getattr(getattr(test, test._testMethodName, None), "__unittest_skip__", False))


def precondition_suite(suite):
    checks = {}
    passed = set()

    def add(condition):
        if condition.name not in checks:
            for required in condition.requires:
                add(required)
            checks[condition.name] = PreconditionCase(condition, passed)

    for test in test_cases(suite):
        if not statically_skipped(test):
            for condition in getattr(test, "preconditions", ()):
                add(condition)
    return unittest.TestSuite(checks.values())


def progress_bar(completed, total):
    filled = 10 * completed // total
    return f"[{'#' * filled}{'-' * (10 - filled)}]"


class TestProgress:
    def __init__(self, groups, measurements, *, show_groups=True):
        self.groups = {title: tuple(test.id() for test in group) for title, group in groups}
        self.remaining = {name for names in self.groups.values() for name in names}
        self.discovered = self.remaining.copy()
        self.show_groups = show_groups
        self.capability = {}
        for title, group in groups:
            score = CAPABILITY_SCORES.get(title, DEFAULT_CAPABILITY_SCORE)
            for test in group:
                self.capability[test.id()] = 0 if statically_skipped(test) else score
        self.measurements = {name: seconds for name, seconds in measurements.items()
                             if seconds is not None and name in self.capability}
        self.predictions = {name: 0 if score == 0 else self.measurements.get(name)
                            for name, score in self.capability.items()}
        self.unmeasured = {name for name, seconds in self.predictions.items() if seconds is None}
        self.scored = {name for name, score in self.capability.items() if score > 0}
        self.samples = {}
        self.stream = sys.stderr
        self.terminal = self.stream.isatty() and os.environ.get("TERM") != "dumb"
        self.lock = Lock()
        self.done = Event()
        self.section = ()
        self.counts = Counter()
        self.total_counts = Counter()
        self.current = None
        self.last_update = float("-inf")
        self.display = None

    def __enter__(self):
        if self.unmeasured:
            print(f"Note: real runtime measurements do not exist for {len(self.unmeasured)}/{len(self.scored)} "
                  "test cases. Estimates may be imprecise.", file=self.stream, flush=True)
        self.reporter = Thread(target=self.refresh, daemon=True)
        self.reporter.start()
        return self

    def __exit__(self, *_):
        self.done.set()
        self.reporter.join()
        self._clear_display()
        self.stream.flush()

    def refresh(self):
        while not self.done.wait(1 if self.terminal else 5):
            self.render()

    def start_group(self, title):
        with self.lock:
            self.section = self.groups[title]
            self.counts.clear()
        self.render(force=True)

    def start_test(self, name):
        with self.lock:
            self.current = (name, monotonic())

    def finish_test(self, name, label):
        with self.lock:
            if label != "SKIP" and self.current is not None:
                self.samples[name] = monotonic() - self.current[1]
            self.current = None
            self.count({name}, label)
        self.render()

    def count(self, names, label):
        completed = len(self.remaining.intersection(names))
        self.remaining.difference_update(names)
        outcome = "failed" if label in FAILURE_STATUSES else "skipped" if label == "SKIP" else "ok"
        self.counts[outcome] += completed
        self.total_counts[outcome] += completed

    def fixture(self, name, label):
        phase, _, subject = name.removesuffix(")").partition(" (")
        if phase in ("setUpClass", "setUpModule"):
            with self.lock:
                self.count({case for case in self.section if case.startswith(subject + ".")}, label)

    def finish_group(self):
        self.render(force=True, final=True)

    @contextmanager
    def diagnostic_output(self):
        with self.lock:
            self._clear_display()
            yield

    def _clear_display(self, columns=None):
        if self.display is not None:
            rows, previous_columns = self.display
            if (columns or self.terminal_columns()) == previous_columns:
                self.stream.write("\r\x1b[2K" + "\x1b[1A\r\x1b[2K" * (rows - 1))
            else:
                # A resize can reflow the previous output. Start below it.
                self.stream.write("\n")
            self.display = None

    def terminal_columns(self):
        try:
            columns = os.get_terminal_size(self.stream.fileno()).columns
        except OSError:
            columns = 0
        return columns or get_terminal_size().columns

    def host_factor(self):
        """Seconds per capability score on this host.

        The proportional model measured = host_factor * capability_score is fitted through the origin by least
        squares, H = sum(c * t) / sum(c^2), over the stored and current measurements. It is 1.0 before the first
        measurement, so the capability scores themselves are the rough first estimate.
        """
        pairs = [(self.capability[name], seconds) for name, seconds in self.measurements.items()]
        pairs += [(self.capability[name], seconds) for name, seconds in self.samples.items()
                  if name in self.capability and self.capability[name] > 0]
        denominator = sum(score * score for score, _ in pairs)
        return sum(score * seconds for score, seconds in pairs) / denominator if denominator else 1.0

    def estimate(self, name):
        """A real moving-average measurement, else the group's capability score scaled to this host."""
        measured = self.predictions[name]
        return measured if measured is not None else self.capability[name] * self.host_factor()

    def eta(self, scope, remaining, now):
        seconds = sum(self.estimate(name) for name in remaining)
        if self.current and self.current[0] in remaining:
            seconds -= min(self.estimate(self.current[0]), now - self.current[1])
        return format_duration(max(0.0, seconds))

    def render(self, *, force=False, final=False):
        with self.lock:
            now = monotonic()
            if not self.section or (not force and now - self.last_update < (0.2 if self.terminal else 5)):
                return
            remaining = self.remaining.intersection(self.section)
            total = len(self.section)
            completed = total - len(remaining)
            counts = "  ".join(f"{self.counts[label]} {label}" for label in ("ok", "skipped", "failed"))
            section = (f"  {progress_bar(completed, total)} {completed}/{total} | {counts}"
                       f"  ETA {self.eta(self.section, remaining, now)}")
            discovered = len(self.discovered)
            finished = discovered - len(self.remaining)
            overall_counts = "  ".join(f"{self.total_counts[label]} {label}"
                                       for label in ("ok", "skipped", "failed"))
            overall = (f"Total {progress_bar(finished, discovered)} {finished}/{discovered} | "
                       f"{overall_counts}  ETA {self.eta(self.discovered, self.remaining, now)}")
            columns = self.terminal_columns() if self.terminal else 0
            if self.show_groups:
                combined = f"{section} | {overall}"
                lines = ((section, f"  {overall}") if columns and len(combined) >= columns
                         else (combined,))
            else:
                lines = (overall,)
            self._clear_display(columns)
            self.stream.write("\n".join(lines))
            if columns and not final and all(len(line) < columns for line in lines):
                self.display = (len(lines), columns)
            else:
                self.stream.write("\n")
            self.stream.flush()
            self.last_update = now
            if final:
                self.section = ()


def log_error(path, error):
    print(f"Could not write test log to {path}: {error}", file=sys.stderr, flush=True)


@contextmanager
def open_test_log(path):
    with ExitStack() as lock:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor = lock.enter_context(lock_file(path, "Another test run is writing the test log."))
            os.ftruncate(descriptor, 0)
            log = os.fdopen(descriptor, "w", encoding="utf-8", errors="backslashreplace", buffering=1, closefd=False)
        except (OSError, AlreadyRunningError) as exc:
            log_error(path, exc)
            yield None
            return
        print(f"Detailed test log at {path}", file=sys.stderr, flush=True)
        try:
            yield log
        finally:
            try:
                log.close()
            except OSError as exc:
                log_error(path, exc)


class TestOutput:
    """Share result summaries with the log while progress writes directly to the terminal."""

    def __init__(self, terminal, log):
        self.terminal = terminal
        self.log = log
        self.error = None

    def write(self, text):
        self.terminal.write(text)
        self.record(text)

    def flush(self):
        self.terminal.flush()

    def record(self, text):
        if self.log is not None:
            try:
                self.log.write(re.sub(r"\x1b\[[0-9;]*m", "", text))
            except OSError as exc:
                self.error = exc
                self.log = None


class GroupedResult(BadgeResult):
    def __init__(self, stream, descriptions, verbosity, *, verbose, color, progress):
        super().__init__(stream, descriptions, verbosity)
        self.verbose = verbose
        self.color = color
        self.progress = progress
        self.case = None
        self.fixtures = {}
        self.traced_output_lengths = (0, 0)

    def status(self, label):
        return f"\x1b[{COLORS[label]}m{label}\x1b[0m" if self.color else label

    def start_group(self, title):
        self.group = Counter()
        if self.verbose >= 1:
            self.stream.writeln(f"\n{title}")
            self.stream.flush()
        if self.progress:
            self.progress.start_group(title)

    def finish_group(self):
        self.show_fixtures()
        if self.progress:
            self.progress.finish_group()
        if self.verbose >= 1:
            label = ("FAILED" if self.group.keys() & FAILURE_STATUSES else
                     "SKIPPED" if self.group.keys() == {"SKIP"} else "OK")
            counts = ", ".join(f"{self.group[status]} {description}"
                               for status, description in COUNT_LABELS.items() if self.group[status])
            self.stream.writeln(f"  {self.status(label)} ({counts})")
            self.stream.flush()

    def startTest(self, test):
        self.show_fixtures()
        self.case = test
        self.before = tuple(map(len, self.outcomes()))
        super().startTest(test)
        if self.progress:
            self.progress.start_test(test.id())
        if self.verbose >= 2:
            self.stream.write(f"  {test.id()} ... ")
            self.stream.flush()

    def outcomes(self):
        return self.errors, self.failures, self.unexpectedSuccesses, self.expectedFailures, self.skipped

    def stopTest(self, test):
        errors, failures, unexpected, expected, skipped = (
            items[start:] for items, start in zip(self.outcomes(), self.before)
        )
        if errors or failures:
            label = "ERROR" if errors else "FAIL"
            diagnostics = ((event.id().removeprefix(test.id()).strip(), trace) for event, trace in (*errors, *failures))
            self.show_result(test.id(), label, diagnostics=diagnostics)
        elif unexpected or expected:
            label = "XPASS" if unexpected else "XFAIL"
            self.show_result(test.id(), label)
        elif skipped and test not in self.passed:
            label = "SKIP"
            reasons = ", ".join(dict.fromkeys(reason for _, reason in skipped))
            self.show_result(test.id(), label, reasons)
        else:
            label = "PASS"
            note = f"skipped subtests={len(skipped)}" if skipped else ""
            self.show_result(test.id(), label, note)
        if self.progress:
            self.progress.finish_test(test.id(), label)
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
            if self.progress:
                self.progress.fixture(name, label)
            note = ", ".join(dict.fromkeys(details)) if label == "SKIP" else ""
            diagnostics = (("", trace) for trace in details) if label == "ERROR" else ()
            self.show_result(name, label, note, diagnostics=diagnostics)
        self.fixtures.clear()

    def show_result(self, name, label, note="", *, diagnostics=()):
        self.group[label] += 1
        suffix = f" ({note})" if note else ""
        if self.verbose >= 2 or label in FAILURE_STATUSES:
            with self.progress.diagnostic_output() if self.progress else nullcontext():
                if self.case is None or self.verbose < 2:
                    self.stream.write(f"  {name} ... ")
                self.stream.writeln(self.status(label) + suffix)
                for subject, trace in diagnostics:
                    self.show_details(subject, trace)
                self.stream.flush()
        else:
            self.stream.record(f"  {name} ... {label}{suffix}\n")

    def show_details(self, name, details):
        if name:
            self.stream.writeln(f"    {name}")
        for line in details.splitlines():
            self.stream.writeln(f"    {line}" if line else "")

    def _restoreStdout(self):
        if self.buffer and self.stream.log is not None:
            # Failure traces include only the output captured at the time of the failure.
            offsets = self.traced_output_lengths if self._mirrorOutput else (0, 0)
            buffers = self._stdout_buffer, self._stderr_buffer
            for name, buffer, offset in zip(("Stdout", "Stderr"), buffers, offsets):
                text = buffer.getvalue()[offset:]
                if text:
                    self.stream.record(f"\n{name}:\n{text}")
                    if not text.endswith("\n"):
                        self.stream.record("\n")
        self.traced_output_lengths = (0, 0)
        # Keep buffered test output off the terminal outside the printed tracebacks.
        self._mirrorOutput = False
        super()._restoreStdout()

    def _exc_info_to_string(self, err, test):
        if self.buffer and self.stream.log is not None:
            self.traced_output_lengths = (len(self._stdout_buffer.getvalue()), len(self._stderr_buffer.getvalue()))
        if isinstance(test, PreconditionCase) and issubclass(err[0], AssertionError):
            if self.stream.log is not None:
                self.stream.record(f"\n{test.id()} traceback\n{super()._exc_info_to_string(err, test)}")
            return str(err[1])
        return super()._exc_info_to_string(err, test)

    def printErrors(self):
        # Errors are printed with their cases or group fixtures.
        pass


def run(tests_dir, *, verbose, write_badges, runtime_dir, badges_dir, log_file):
    path = Path(log_file)
    with nullcontext() if verbose else open_test_log(path) as log:
        output = TestOutput(sys.stderr, log)
        try:
            return run_suite(tests_dir, verbose=verbose, write_badges=write_badges,
                             runtime_dir=runtime_dir, badges_dir=badges_dir, output=output)
        except BaseException:
            output.record(format_exc())
            raise
        finally:
            if output.error is not None:
                log_error(path, output.error)


def run_suite(tests_dir, *, verbose, write_badges, runtime_dir, badges_dir, output):
    tests_dir = Path(tests_dir)
    # A standalone runtime installs its test packages into a private target.
    private = Path(runtime_dir) / "packages"
    if private.is_dir() and str(private) not in sys.path:
        sys.path.insert(0, str(private))
    suite = unittest.defaultTestLoader.discover(str(tests_dir), top_level_dir=str(tests_dir.parent))
    groups = grouped_suites(suite)
    if not groups:
        print(f"No tests discovered in {tests_dir}.", file=output)
        return 5
    preconditions = precondition_suite(suite)
    if preconditions.countTestCases():
        groups.insert(0, (PRECONDITION_GROUP, preconditions))

    def run_groups(result):
        for title, group in groups:
            if result.shouldStop:
                break
            result.start_group(title)
            group.run(result)
            # Each top-level suite tears down its last fixture. Start the next suite fresh.
            result._previousTestClass = None
            result.finish_group()
            if title == PRECONDITION_GROUP and not result.wasSuccessful():
                result.stream.writeln("  Fix the failed preconditions and rerun loaf test.")
                break

    progress = None
    if verbose < 2:
        path = Path(runtime_dir) / RUNTIME_FILE
        try:
            measurements = load_measurements(path)
        except (OSError, UnicodeError, ValueError, OverflowError) as exc:
            print(f"Could not read test runtimes from {path}: {exc}", file=output)
            measurements = {}
        progress = TestProgress(groups, measurements, show_groups=verbose >= 1)
    color = sys.stderr.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"
    runner = unittest.TextTestRunner(
        stream=output, verbosity=0, warnings=None if sys.warnoptions else "default", buffer=True,
        resultclass=partial(GroupedResult, verbose=verbose, color=color, progress=progress),
    )
    if progress:
        with progress:
            result = runner.run(run_groups)
        try:
            save_measurements(path, progress.discovered, progress.samples)
        except (OSError, AlreadyRunningError) as exc:
            print(f"Could not save test runtimes to {path}: {exc}", file=output)
    else:
        result = runner.run(run_groups)
    if write_badges:
        try:
            project = Path(badges_dir)
            project.mkdir(parents=True, exist_ok=True)
            update_badges(project, result)
        except (OSError, UnicodeError, AlreadyRunningError) as exc:
            print(f"Could not update test badges: {exc}", file=output)
            return 1
    return int(not result.wasSuccessful())
