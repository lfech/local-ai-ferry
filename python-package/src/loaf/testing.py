"""Order verification tests and report one result for each case."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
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
from threading import Event, Lock, RLock, Thread
from time import monotonic
from traceback import format_exc
from typing import Callable
import unittest

from .badges import BadgeResult, update_badges
from .locks import AlreadyRunningError, lock_file, shared_directory
from .statusline import shorten
from .testgroups import END_TO_END_GROUPS, FUNCTIONAL_GROUPS, find_group


COLORS = {"PASS": 32, "OK": 32, "SKIP": 33, "SKIPPED": 33, "XFAIL": 33,
          "FAIL": 31, "ERROR": 31, "XPASS": 31, "FAILED": 31}
FAILURE_STATUSES = {"FAIL", "ERROR", "XPASS"}
COUNT_LABELS = {"PASS": "passed", "FAIL": "failed", "ERROR": "with errors", "SKIP": "skipped",
                "XFAIL": "expected failures", "XPASS": "unexpected passes"}
RUNTIME_FILE = "runtime_measurements.json"
PRECONDITION_GROUP = "Test Precondition"
# A test inherits its group's score, and the host factor scales it from real measurements:
# estimate = capability_score * host_factor. The score is a heuristic work score for the test, not an AI model benchmark.
CAPABILITY_SCORES = {PRECONDITION_GROUP: 0.02,
                     **{group.title: group.score for group in (*FUNCTIONAL_GROUPS, *END_TO_END_GROUPS)}}
DEFAULT_CAPABILITY_SCORE = 0.05
# Seconds past its estimate before the progress line names a running test or fixture.
OVERRUN_SECONDS = 5
# End-to-end tests without class or module fixtures can run concurrently; two workers stay within a 16 GiB host.
DEFAULT_JOBS = 2


# Render an ETA compactly for progress lines and summaries.
def format_duration(seconds):
    """A compact ETA: 42s, 3m20s or 1h05m."""
    if seconds < 60:
        return f"{seconds:.0f}s"

    minutes, seconds = divmod(round(seconds), 60)
    if minutes < 60:
        return f"{minutes}m{seconds:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m"


# A prerequisite is shared by name, so dependent checks can refer to it without repeating work.
@dataclass(frozen=True)
class Precondition:
    """An enabled suite's prerequisite, shared by name across tests."""

    name: str
    check: Callable[[], None]
    requires: tuple["Precondition", ...] = ()


# Wrap one shared prerequisite as a test case that also records failure for its dependents.
class PreconditionCase(unittest.FunctionTestCase):
    record_badge = False

    # Wrap the check function and its shared success set as a FunctionTestCase.
    def __init__(self, condition, passed):
        # Resolve required checks first and remember successes so each check runs only once.
        def check():
            for required in condition.requires:
                if required.name not in passed:
                    raise unittest.SkipTest(f"Requires {required.name}.")
            condition.check()
            passed.add(condition.name)

        super().__init__(check, description=condition.name)

    # Use the prerequisite name itself as the stable test ID.
    def id(self):
        return self.shortDescription()


# Flatten nested suites into their individual cases.
def test_cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from test_cases(item)
        else:
            yield item


# Sort the discovered tests into the groups, each kind of group, each class in it and each test by runtime.
def grouped_suites(suite, measurements=None):
    """Return (title, suite) pairs in the order of testgroups.py: the functional groups, then the end-to-end groups.

    In a group the fastest test runs first and a skipped one last. A class or module with a fixture stays together and
    counts with the runtime of all its tests. fixed_order = True on a class keeps its tests in the alphabetical order of unittest,
    for steps that build on each other.
    """
    measurements = measurements or {}
    classes = {}
    for test in test_cases(suite):
        group, priority = find_group(type(test))
        classes.setdefault(group, {}).setdefault((priority, type(test)), []).append(test)

    ordered = []
    for group in (group for group in (*FUNCTIONAL_GROUPS, *END_TO_END_GROUPS) if group in classes):
        # A test that never ran counts with its group's score.
        def order(tests, group=group):
            return (all(statically_skipped(test) for test in tests),
                    sum(group.score if (seconds := measurements.get(test.id())) is None else seconds for test in tests))

        blocks, modules = [], {}
        for (_, case), tests in sorted(classes[group].items(), key=lambda item: item[0][0]):
            if not getattr(case, "fixed_order", False):
                tests = sorted(tests, key=lambda test: order([test]))
            if module_fixture(case):
                if case.__module__ not in modules:
                    blocks.append(modules.setdefault(case.__module__, []))
                modules[case.__module__] += tests
            elif getattr(case, "fixed_order", False) or class_fixture(case):
                blocks.append(tests)
            else:
                blocks += [[test] for test in tests]
        ordered.append((group.title, unittest.TestSuite(test for tests in sorted(blocks, key=order) for test in tests)))
    return ordered


# Skip the tests of the groups whose switch is off. A direct unittest run of such a module does not ask for the switch.
def skip_switched_off(suite):
    for case in {type(test) for test in test_cases(suite)}:
        switch = find_group(case)[0].switch
        if switch and os.environ.get(switch) != "1":
            unittest.skip(f"Set {switch}=1 for the tests of {find_group(case)[0].title.lower()}.")(case)


# Resolve the end-to-end worker count from the argument or the test environment.
def test_jobs(jobs=None):
    if jobs is None:
        try:
            jobs = int(os.environ.get("LOAF_TEST_JOBS", DEFAULT_JOBS))
        except (TypeError, ValueError):
            jobs = DEFAULT_JOBS
    if isinstance(jobs, bool) or not isinstance(jobs, int) or jobs < 1:
        raise ValueError("test jobs must be a positive integer")
    return jobs


def class_fixture(cls):
    for name in ("setUpClass", "tearDownClass"):
        override = getattr(cls, name, None)
        base = getattr(unittest.TestCase, name).__func__
        if override is not None and getattr(override, "__func__", override) is not base:
            return True
    return False


def module_fixture(cls):
    module = sys.modules.get(cls.__module__)
    return bool(module) and any(hasattr(module, name) for name in ("setUpModule", "tearDownModule"))


# A class or module fixture or a fixed order keeps its tests sequential.
def parallel_eligible(test):
    cls = type(test)
    return not (getattr(cls, "fixed_order", False) or class_fixture(cls) or module_fixture(cls)
                or isinstance(test, unittest.IsolatedAsyncioTestCase))


# Keep only end-to-end groups whose cases are all independent enough to run together.
def parallel_groups(groups):
    end_to_end = {group.title for group in END_TO_END_GROUPS}
    eligible = []
    for title, group in groups:
        if title not in end_to_end:
            continue
        cases = list(test_cases(group))
        if (cases and any(not statically_skipped(case) for case in cases)
                and all(parallel_eligible(case) for case in cases)):
            eligible.append((title, cases))
    return eligible


# Read stored runtimes, rejecting an unsafe path and dropping unusable entries.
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


# Merge the current samples into stored timings and replace the file atomically under a lock.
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

        # Write beside the target first so readers never see a partially written file.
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


# A statically skipped test never runs, so it gets no estimate and no precondition checks.
def statically_skipped(test):
    return (getattr(type(test), "__unittest_skip__", False)
            or getattr(getattr(test, test._testMethodName, None), "__unittest_skip__", False))


# Collect the unique preconditions of runnable tests, adding dependencies recursively.
def precondition_suite(suite):
    checks = {}
    passed = set()

    # Add a required condition before the one that depends on it, then deduplicate by name.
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


# Draw a fixed-width bar so that line lengths stay stable while progress changes.
def progress_bar(completed, total):
    filled = 10 * completed // total
    return f"[{'#' * filled}{'-' * (10 - filled)}]"


# Track remaining work, measured and estimated time, and render a live two-line progress display.
class TestProgress:
    # Seed counters and derive per-test capability scores from the configured groups.
    def __init__(self, groups, measurements, *, show_groups=True):
        self.groups = {title: tuple(test.id() for test in group) for title, group in groups}
        self.remaining = {name for names in self.groups.values() for name in names}
        self.discovered = self.remaining.copy()
        self.show_groups = show_groups

        # Static skips score zero; every other test inherits the work score of its group.
        self.capability = {}
        for title, group in groups:
            score = CAPABILITY_SCORES.get(title, DEFAULT_CAPABILITY_SCORE)
            for test in group:
                self.capability[test.id()] = 0 if statically_skipped(test) else score

        # Prefer a stored measurement; fall back to a host-scaled capability estimate.
        self.measurements = {name: seconds for name, seconds in measurements.items()
                             if seconds is not None and name in self.capability}
        self.predictions = {name: 0 if score == 0 else self.measurements.get(name)
                            for name, score in self.capability.items()}
        self.unmeasured = {name for name, seconds in self.predictions.items() if seconds is None}
        self.scored = {name for name, score in self.capability.items() if score > 0}
        self.samples = {}

        # Progress is only animated on a real terminal; logs get periodic plain lines.
        self.stream = sys.stderr
        self.terminal = self.stream.isatty() and os.environ.get("TERM") != "dumb"

        # Protected state is shared by the test runner and the redraw thread.
        self.lock = Lock()
        self.done = Event()
        self.section = ()
        self.counts = Counter()
        self.total_counts = Counter()
        self.current = None
        self.running = {}
        self.parallel = False
        # When the last test or group ended: a class or module fixture may run until the next test starts.
        self.between = None
        self.last_update = float("-inf")
        self.display = None
        self.display_width = 0

    # Warn once, then start the background redraw thread.
    def __enter__(self):
        if self.unmeasured:
            print(f"Note: real runtime measurements do not exist for {len(self.unmeasured)}/{len(self.scored)} "
                  "test cases. Estimates may be imprecise.", file=self.stream, flush=True)

        self.reporter = Thread(target=self.refresh, daemon=True)
        self.reporter.start()
        return self

    # Stop the redraw thread and remove any partial display before leaving.
    def __exit__(self, *_):
        self.done.set()
        self.reporter.join()

        self._clear_display()
        self.stream.flush()

    # Redraw faster on a terminal; logs only need occasional lines.
    def refresh(self):
        while not self.done.wait(1 if self.terminal else 5):
            self.render()

    # Switch the summary to a new group and reset its per-group counters.
    def start_group(self, title):
        with self.lock:
            first = not self.section
            self.section = self.groups[title]
            self.counts.clear()
            self.between = monotonic()

        if self.show_groups or first:
            self.render(force=True)

    # Remember when the current test started so its runtime can be sampled later.
    def start_test(self, name):
        with self.lock:
            started = monotonic()
            self.running[name] = started
            self.current = (name, started)
            self.between = None

    # Record a non-skipped sample, clear the current test, and count the outcome.
    def finish_test(self, name, label):
        with self.lock:
            started = self.running.pop(name, None)
            if label != "SKIP" and started is not None:
                self.samples[name] = monotonic() - started
            self.current = None
            self.between = monotonic()
            self.count({name}, label)

        self.render()

    # Classify a result as ok, skipped or failed and remove it from the remaining set.
    def count(self, names, label):
        completed = len(self.remaining.intersection(names))
        self.remaining.difference_update(names)

        outcome = "failed" if label in FAILURE_STATUSES else "skipped" if label == "SKIP" else "ok"
        self.counts[outcome] += completed
        self.total_counts[outcome] += completed

    # A failed class or module fixture counts all of its cases at once.
    def fixture(self, name, label):
        phase, _, subject = name.removesuffix(")").partition(" (")

        if phase in ("setUpClass", "setUpModule"):
            with self.lock:
                self.count({case for case in self.section if case.startswith(subject + ".")}, label)

    # Force a final render and release the group section.
    def finish_group(self):
        if self.show_groups or not self.remaining:
            self.render(force=True, final=True)

    # Pause the display while diagnostics write directly to the terminal.
    @contextmanager
    def diagnostic_output(self):
        with self.lock:
            self._clear_display()
            yield

    # Erase the previous display only when its width still matches; otherwise start a fresh line.
    def _clear_display(self, columns=None):
        if self.display is not None:
            rows, previous_columns = self.display
            if self.terminal:
                if (columns or self.terminal_columns()) == previous_columns:
                    self.stream.write("\r\x1b[2K" + "\x1b[1A\r\x1b[2K" * (rows - 1))
                else:
                    # A resize can reflow the previous output. Start below it.
                    self.stream.write("\n")
            else:
                self.stream.write("\r" + " " * self.display_width + "\r")

            self.display = None

    # Prefer the stream's own width, falling back to the process terminal.
    def terminal_columns(self):
        try:
            columns = os.get_terminal_size(self.stream.fileno()).columns
        except OSError:
            columns = 0

        return columns or get_terminal_size().columns

    # Fit one host-wide scale factor from all known capability score and runtime pairs.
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

    # Use the stored estimate if present, otherwise scale the capability score to this host.
    def estimate(self, name):
        """A real moving-average measurement, else the group's capability score scaled to this host."""
        measured = self.predictions[name]
        return measured if measured is not None else self.capability[name] * self.host_factor()

    # Estimate the remaining wall time, discounting the part of running tests already spent.
    def eta(self, scope, remaining, now):
        seconds = sum(self.estimate(name) for name in remaining)

        for name, started in self.running.items():
            if name in remaining:
                seconds -= min(self.estimate(name), now - started)

        return format_duration(max(0.0, seconds))

    # The ETA stands still while a test runs past its estimate or a fixture runs, so show that time instead.
    def overrun(self, now):
        if self.running:
            overruns = ((now - started - self.estimate(name), started)
                        for name, started in self.running.items())
            elapsed = [(over, started) for over, started in overruns if over >= OVERRUN_SECONDS]
            if elapsed:
                _, started = max(elapsed)
                return f" | test running {format_duration(now - started)}"
        elif self.between is not None and now - self.between >= OVERRUN_SECONDS:
            return f" | fixture running {format_duration(now - self.between)}"
        return ""

    # Split long lines into pieces narrower than the terminal, because a wrapped line cannot be redrawn in place.
    def fit_lines(self, lines, columns):
        width = columns - 1
        if width < 1:
            return lines

        fitted = []
        for line in lines:
            while len(line) > width:
                fitted.append(line[:width])
                line = line[width:]
            fitted.append(line)
        return tuple(fitted)

    # Compose the section and overall lines, redrawing only when the interval or width allows.
    def render(self, *, force=False, final=False):
        with self.lock:
            now = monotonic()
            if ((not self.section and not self.parallel and not final)
                    or (not force and now - self.last_update < (0.2 if self.terminal else 5))):
                return

            discovered = len(self.discovered)
            width = len(str(discovered))
            finished = discovered - len(self.remaining)
            overall_counts = "  ".join(f"{self.total_counts[label]:>{width}} {label}"
                                       for label in ("ok", "skipped", "failed"))
            overall = (f"Total {progress_bar(finished, discovered)} "
                       f"{finished:>{width}}/{discovered:>{width}} | {overall_counts} | "
                       f"ETA {self.eta(self.discovered, self.remaining, now)}"
                       f"{'' if final else self.overrun(now)}")

            columns = self.terminal_columns() if self.terminal else 0
            if self.parallel or not self.section:
                lines = (f"  {overall}",)
            else:
                remaining = self.remaining.intersection(self.section)
                total = len(self.section)
                completed = total - len(remaining)
                counts = "  ".join(f"{self.counts[label]:>{width}} {label}"
                                   for label in ("ok", "skipped", "failed"))
                section = (f"  Suite {progress_bar(completed, total)} "
                           f"{completed:>{width}}/{total:>{width}} | {counts} | "
                           f"ETA {self.eta(self.section, remaining, now)}")
                # The total has a line of its own, however wide the terminal is.
                lines = (section, f"  {overall}") if self.show_groups else (f"  {overall}",)

            if self.terminal and columns:
                lines = self.fit_lines(lines, columns)

            # Remember the displayed line count so the next redraw can overwrite it.
            self._clear_display(columns)
            if self.terminal:
                self.stream.write("\n".join(lines))
                if columns and not final:
                    self.display = (len(lines), columns)
                else:
                    self.stream.write("\n")
            elif self.show_groups:
                self.stream.write("\n".join(lines))
                self.stream.write("\n")
            else:
                self.stream.write("\r" + lines[0])
                self.display_width = len(lines[0])
                self.display = (1, 0) if not final else None
                if final:
                    self.stream.write("\n")
            self.stream.flush()
            self.last_update = now
            if final:
                self.section = ()


# Report a log write failure without disturbing the test run.
def log_error(path, error):
    print(f"Could not write test log to {path}: {error}", file=sys.stderr, flush=True)


# Open the detailed log under a lock, degrading to no log when it is unavailable.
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


# Mirror terminal output into the log while keeping the terminal's own formatting.
class TestOutput:
    """Share result summaries with the log while progress writes directly to the terminal."""

    # Keep the two sinks, any pending log error and the lock shared by concurrent test workers.
    def __init__(self, terminal, log):
        self.terminal = terminal
        self.log = log
        self.error = None
        self.lock = RLock()

    # Write through to the terminal, then record the same text.
    def write(self, text):
        with self.lock:
            self.terminal.write(text)
            self.record(text)

    # Flush only the terminal; the log is line-buffered.
    def flush(self):
        with self.lock:
            self.terminal.flush()

    # Strip color escapes before logging and disable logging if a write fails.
    def record(self, text):
        with self.lock:
            if self.log is not None:
                try:
                    self.log.write(re.sub(r"\x1b\[[0-9;]*m", "", text))
                except OSError as exc:
                    self.error = exc
                    self.log = None


# Report one result per case, attribute fixture failures to their cases, and feed the progress display.
class GroupedResult(BadgeResult):
    # Store reporting options and per-case scratch state.
    def __init__(self, stream, descriptions, verbosity, *, verbose, color, progress, log_path=None):
        super().__init__(stream, descriptions, verbosity)
        self.verbose = verbose
        self.color = color
        self.progress = progress
        self.log_path = log_path
        self.case = None
        self.fixtures = {}
        self.group = Counter()
        self.overall = Counter()
        self.traced_output_lengths = (0, 0)

    # Color a result label only when color output is enabled.
    def status(self, label):
        return f"\x1b[{COLORS[label]}m{label}\x1b[0m" if self.color else label

    # Announce a group heading when verbose output lists groups.
    def print_heading(self, title):
        if self.verbose >= 1:
            with getattr(self.stream, "lock", nullcontext()):
                self.stream.writeln(f"\n{title}")
                self.stream.flush()

    # Print the outcome summary of a group from its status counts, with its title when the heading is further up.
    def print_summary(self, counts, title=""):
        if self.verbose >= 1:
            label = ("FAILED" if counts.keys() & FAILURE_STATUSES else
                     "SKIPPED" if counts.keys() == {"SKIP"} else "OK")
            details = ", ".join(f"{counts[status]} {description}"
                                for status, description in COUNT_LABELS.items() if counts[status])
            with getattr(self.stream, "lock", nullcontext()):
                self.stream.writeln(f"  {title}{': ' if title else ''}{self.status(label)} ({details})")
                self.stream.flush()

    # Reset per-group counts and announce the group.
    def start_group(self, title):
        self.group = Counter()
        self.print_heading(title)
        if self.progress:
            self.progress.start_group(title)

    # Flush deferred fixtures, finish the progress group, and print the group summary.
    def finish_group(self):
        self.show_fixtures()
        if self.progress:
            self.progress.finish_group()
        self.overall += self.group
        self.print_summary(self.group)

    # Remember the outcome counts before the test so stopTest can see what it added.
    def startTest(self, test):
        self.show_fixtures()
        self.case = test
        self.before = tuple(map(len, self.outcomes()))
        super().startTest(test)
        if self.progress:
            self.progress.start_test(test.id())

    # The outcome lists that startTest snapshots and stopTest diffs.
    def outcomes(self):
        return self.errors, self.failures, self.unexpectedSuccesses, self.expectedFailures, self.skipped

    # Classify only the outcomes added during this test and report one final result.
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

    # An error outside a running test belongs to a fixture and is reported at group end.
    def addError(self, test, err):
        super().addError(test, err)
        if self.case is None:
            self.fixtures.setdefault((test.id(), "ERROR"), []).append(self.errors[-1][1])

    # Likewise, hold fixture skips until the group is finished.
    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        if self.case is None:
            self.fixtures.setdefault((test.id(), "SKIP"), []).append(reason)

    # Report and clear the fixture results collected for the current group.
    def show_fixtures(self):
        for (name, label), details in self.fixtures.items():
            if self.progress:
                self.progress.fixture(name, label)
            note = ", ".join(dict.fromkeys(details)) if label == "SKIP" else ""
            diagnostics = (("", trace) for trace in details) if label == "ERROR" else ()
            self.show_result(name, label, note, diagnostics=diagnostics)
        self.fixtures.clear()

    # Print a result on the terminal when notable, otherwise only record it in the log.
    def show_result(self, name, label, note="", *, diagnostics=()):
        self.group[label] += 1
        suffix = f" ({note})" if note else ""
        if self.verbose >= 2 or label in FAILURE_STATUSES:
            with self.progress.diagnostic_output() if self.progress else nullcontext():
                with getattr(self.stream, "lock", nullcontext()):
                    self.stream.writeln(f"  {name} ... {self.status(label)}{suffix}")
                    details = list(diagnostics)
                    for subject, trace in details:
                        self.show_details(subject, trace)
                    if details and self.log_path:
                        self.stream.writeln(f"  Full output: {shorten(str(self.log_path))}")
                    self.stream.flush()
        else:
            self.stream.record(f"  {name} ... {label}{suffix}\n")

    # Indent traceback text under a pipe, like the status-line output tail, and keep blank lines empty.
    def show_details(self, name, details):
        if name:
            self.stream.writeln(f"    {name}")
        for line in details.splitlines():
            self.stream.writeln(f"    | {line}" if line else "")

    # Record the captured output lengths used by a failure trace, then restore standard behavior.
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

    # Keep precondition assertion messages short, but log their traceback separately.
    def _exc_info_to_string(self, err, test):
        if self.buffer and self.stream.log is not None:
            self.traced_output_lengths = (len(self._stdout_buffer.getvalue()), len(self._stderr_buffer.getvalue()))
        if isinstance(test, PreconditionCase) and issubclass(err[0], AssertionError):
            if self.stream.log is not None:
                self.stream.record(f"\n{test.id()} traceback\n{super()._exc_info_to_string(err, test)}")
            return str(err[1])
        return super()._exc_info_to_string(err, test)

    # Suppress the default trailing error dump; each error was already shown with its case.
    def printErrors(self):
        # Errors are printed with their cases or group fixtures.
        pass


# Run the suite with an optional detailed log and preserve unexpected exceptions in it (VER-1).
def run(tests_dir, *, verbose, write_badges, runtime_dir, badges_dir, log_file, jobs=None):
    path = Path(log_file)
    runtime = Path(runtime_dir)
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        lock = lock_file(runtime / ".test.lock", "Another test run is running. Wait for it to finish.")
        with lock:
            with nullcontext() if verbose else open_test_log(path) as log:
                output = TestOutput(sys.stderr, log)
                try:
                    return run_suite(tests_dir, verbose=verbose, write_badges=write_badges,
                                     runtime_dir=runtime_dir, badges_dir=badges_dir, output=output,
                                     log_path=None if verbose else path, jobs=jobs)
                except KeyboardInterrupt:
                    print("Interrupted.", file=output)
                    return 130
                except BaseException:
                    output.record(format_exc())
                    raise
                finally:
                    if output.error is not None:
                        log_error(path, output.error)
    except (OSError, AlreadyRunningError) as exc:
        print(f"Error: {exc}", file=sys.stderr, flush=True)
        return 1


# Merge one worker's unittest outcome into the main result.
def merge_result(result, worker):
    result.testsRun += worker.testsRun
    result.errors.extend(worker.errors)
    result.failures.extend(worker.failures)
    result.skipped.extend(worker.skipped)
    result.expectedFailures.extend(worker.expectedFailures)
    result.unexpectedSuccesses.extend(worker.unexpectedSuccesses)
    result.started.update(worker.started)
    result.passed.update(worker.passed)


# Discover, group, and execute the suite, then persist timings and badges.
def run_suite(tests_dir, *, verbose, write_badges, runtime_dir, badges_dir, output, log_path=None, jobs=None):
    tests_dir = Path(tests_dir)
    # A standalone runtime installs its test packages into a private target.
    private = Path(runtime_dir) / "packages"
    if private.is_dir() and str(private) not in sys.path:
        sys.path.insert(0, str(private))

    # Earlier runtimes decide the order and the estimates.
    path = Path(runtime_dir) / RUNTIME_FILE
    try:
        measurements = load_measurements(path)
    except (OSError, UnicodeError, ValueError, OverflowError) as exc:
        print(f"Could not read test runtimes from {path}: {exc}", file=output)
        measurements = {}

    suite = unittest.defaultTestLoader.discover(str(tests_dir), top_level_dir=str(tests_dir.parent))
    skip_switched_off(suite)
    groups = grouped_suites(suite, measurements)
    if not groups:
        print(f"No tests discovered in {tests_dir}.", file=output)
        return 5

    # Shared preconditions run as their own leading group so failures stop the run early.
    preconditions = precondition_suite(suite)
    if preconditions.countTestCases():
        groups.insert(0, (PRECONDITION_GROUP, preconditions))

    jobs = test_jobs(jobs)
    eligible = parallel_groups(groups)
    parallel = jobs > 1 and sum(len(cases) for _, cases in eligible) > 1

    progress = None
    if verbose < 2:
        progress = TestProgress(groups, measurements, show_groups=verbose >= 1)

    # Color only on a terminal that did not opt out.
    color = sys.stderr.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"

    # Run independent end-to-end groups together, with longer cases scheduled first.
    def run_parallel(result, selected):
        tasks = []
        for title, cases in selected:
            group, _ = find_group(type(cases[0]))
            for test in cases:
                seconds = measurements.get(test.id())
                tasks.append((group.score if seconds is None else seconds, title, test))
        tasks.sort(key=lambda item: -item[0])

        group_counts = {title: Counter() for title, _ in selected}
        if result.verbose >= 1:
            for title, _ in selected:
                result.print_heading(title)
        if progress:
            progress.parallel = True
            progress.section = ()
            progress.render(force=True)

        def work(title, test):
            worker = GroupedResult(result.stream, True, 0, verbose=verbose, color=color, progress=progress,
                                   log_path=log_path)
            worker.buffer = True
            worker.tb_locals = False
            test.run(worker)
            return title, worker

        pool = ThreadPoolExecutor(max_workers=min(jobs, len(tasks)), thread_name_prefix="loaf-test")
        futures = {pool.submit(work, title, test): (title, test) for _, title, test in tasks}
        try:
            for future in as_completed(futures):
                title, worker = future.result()
                group_counts[title].update(worker.group)
                merge_result(result, worker)
        except BaseException:
            for future in futures:
                future.cancel()
            raise
        finally:
            pool.shutdown(wait=True)

        # End the line of the live counter first: the summaries would overwrite it.
        if progress:
            progress.render(force=True, final=True)
            progress.parallel = False
        for title, _ in selected:
            result.overall += group_counts[title]
            result.print_summary(group_counts[title], title)

    # Run groups in order, starting each fresh and aborting after a failed precondition group.
    def run_groups(result):
        if not parallel:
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
            return

        parallel_titles = {title for title, _ in eligible}
        sequence = []
        for title, group in groups:
            if title in parallel_titles:
                if not any(item[0] is None for item in sequence):
                    sequence.append((None, eligible))
            else:
                sequence.append((title, group))

        for title, value in sequence:
            if result.shouldStop:
                break
            if title is None:
                run_parallel(result, value)
                continue

            result.start_group(title)
            value.run(result)
            result._previousTestClass = None
            result.finish_group()

            if title == PRECONDITION_GROUP and not result.wasSuccessful():
                result.stream.writeln("  Fix the failed preconditions and rerun loaf test.")
                break

    # The suites one after the other, then what they add up to.
    def run_all(result):
        run_groups(result)
        if result.overall:
            result.print_heading("Total")
            result.print_summary(result.overall)

    runner = unittest.TextTestRunner(
        stream=output, verbosity=0, warnings=None if sys.warnoptions else "default", buffer=True,
        resultclass=partial(GroupedResult, verbose=verbose, color=color, progress=progress,
                             log_path=log_path),
    )
    try:
        if progress:
            with progress:
                result = runner.run(run_all)
            try:
                save_measurements(path, progress.discovered, progress.samples)
            except (OSError, AlreadyRunningError) as exc:
                print(f"Could not save test runtimes to {path}: {exc}", file=output)
        else:
            result = runner.run(run_all)
    except KeyboardInterrupt:
        # Keep the timings of the tests that finished, then leave without a traceback.
        if progress:
            try:
                save_measurements(path, progress.discovered, progress.samples)
            except (OSError, AlreadyRunningError) as exc:
                print(f"Could not save test runtimes to {path}: {exc}", file=output)
        print("Interrupted.", file=output)
        return 130

    # Badge updates are best effort: a failure is reported but does not hide the test result.
    if write_badges:
        try:
            project = Path(badges_dir)
            project.mkdir(parents=True, exist_ok=True)
            update_badges(project, result)
        except (OSError, UnicodeError, AlreadyRunningError) as exc:
            print(f"Could not update test badges: {exc}", file=output)
            return 1
    return int(not result.wasSuccessful())
