"""Order verification tests and report one result for each case."""

import atexit
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass, replace
from functools import partial
import json
from math import isfinite
import os
from pathlib import Path
import re
from shutil import get_terminal_size
import subprocess
import sys
from tempfile import NamedTemporaryFile
from threading import Event, Lock, RLock, Thread
from time import monotonic
from traceback import format_exc
from typing import Callable
import unittest
from uuid import uuid4

from . import runtimes, testgroups
from .badges import BadgeResult, update_badges
from .locks import AlreadyRunningError, lock_file, shared_directory
from .statusline import shorten
from .testgroups import BASELINE, GROUPS, PARTS, PARTS_BY_NAME, RESOURCE_PARTS, find_group, part_of, short_id


COLORS = {"PASS": 32, "OK": 32, "SKIP": 33, "SKIPPED": 33, "XFAIL": 33,
          "FAIL": 31, "ERROR": 31, "XPASS": 31, "FAILED": 31}
FAILURE_STATUSES = {"FAIL", "ERROR", "XPASS"}
COUNT_LABELS = {"PASS": "passed", "FAIL": "failed", "ERROR": "with errors", "SKIP": "skipped",
                "XFAIL": "expected failures", "XPASS": "unexpected passes"}
# The runtimes file in the runtime directory when the caller names none; the launcher names the project's (runtimes.path_for).
RUNTIME_FILE = runtimes.FILE.name
# The test runtimes file in the runtime directory before runtimes.json; a saved run moves its values there.
LEGACY_RUNTIME_FILE = "runtime_measurements.json"
# The tests that failed or erred in the most recent run, for loaf test failed.
FAILED_FILE = "failed.json"
# The most recent selection with words or runtime options, for loaf test last.
LAST_FILE = "last.json"
PRECONDITION_GROUP = "Test Precondition"
# The suite of the tests that no selector of testgroups.py names; test_testgroups fails while there are any.
UNREGISTERED = "Unregistered tests"
# A test inherits its part's score, and the host factor scales it from real measurements:
# estimate = capability_score * host_factor. The score is a heuristic work score for the test, not an AI model benchmark.
PRECONDITION_SCORE = 0.02
# The key under which a class or module fixture's runtime is stored beside the tests.
FIXTURE_SUFFIXES = (".setUpClass", ".setUpModule")
# At most this many drift notes are listed without -v.
DRIFT_LINES = 10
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


# --- Test images (VER-4) ---
# loaf test builds the images that the selected tests declare with @images in a group of its own, before the first
# suite that needs one, so that no build counts as test runtime. The fixtures call the same ensure(), which then
# returns at once; outside loaf test it builds on first use.
IMAGE_GROUP = "Test images"
# The step of runtimes.json under which the image builds keep their durations, apart from the tests.
IMAGE_STEP = "test-images"
# A build that was never measured counts with this many seconds.
IMAGE_SECONDS = 120.0
# A test or fixture sample with at least this much build time inside is not saved: it would teach a wrong runtime.
BUILD_NOTE_SECONDS = 30.0
# The tag of the test images that this process builds and removes again: loaf/luntu:test-1a2b3c4d.
RUN_TAG = f"test-{uuid4().hex[:8]}"


class TestImageError(Exception):
    """A test image whose build failed earlier in this process: its dependents err at once instead of building again."""


# Whether Docker has an image of this reference.
def image_exists(reference):
    try:
        return subprocess.run(["docker", "image", "inspect", reference], capture_output=True).returncode == 0
    except OSError:
        return False


class TestImage:
    """An image that tests need, built once per process by build(reference).

    tag is the reference, or a function that computes it: a kept image has a tag from the hash of its recipe and stays
    until loaf clean; every other tagged image is removed at the end of the run. An image without a tag, a warm-up, only
    fills Docker's build cache and removes what it built itself. override names an environment variable with a prebuilt
    image to use instead. available returns False, or raises SkipTest with its reason, on a host where the image cannot
    be built; its dependents skip.
    """

    def __init__(self, name, build, *, tag=None, keep=False, override=None, available=None):
        self.name, self.build, self.tag, self.keep = name, build, tag, keep
        self.override, self.available = override, available
        self.lock = RLock()
        self.reset()

    # Forget the build, as the end of a run does once it removed the image.
    def reset(self):
        self.reference, self.ready, self.error = None, False, None
        # What the Test images group reports beside PASS: kept, or the variable of a prebuilt image.
        self.note = ""
        # Whether this process built a tagged image that it removes at the end of the run.
        self.built = False

    def ensure(self, owner=None):
        """Build the image once and return its reference (None for a warm-up).

        owner, the test or the class whose fixture asks, has the build time noted when this call built it, so that its
        runtime sample is not saved. A build that failed raises TestImageError here without a second attempt."""
        seconds = self.make()
        if seconds and owner is not None:
            note_build(owner, seconds)
        return self.reference

    # Build unless done; return the seconds that this call spent building.
    def make(self):
        with self.lock:
            if self.error is not None:
                raise TestImageError(f"The test image {self.name} failed to build; see {IMAGE_GROUP}.") from self.error
            if self.ready:
                return 0.0
            if self.available is not None and not self.available():
                raise unittest.SkipTest(f"The test image {self.name} cannot be built on this host.")
            if self.override and os.environ.get(self.override):
                self.reference, self.ready, self.note = os.environ[self.override], True, self.override
                return 0.0
            reference = self.tag() if callable(self.tag) else self.tag
            if self.keep and reference and image_exists(reference):
                self.reference, self.ready, self.note = reference, True, "kept"
                track_image(self)
                return 0.0
            started = monotonic()
            try:
                self.build(reference)
            except unittest.SkipTest:
                raise
            except Exception as exc:
                # The run forgets the failure when it ends, as it forgets a build.
                self.error = exc
                track_image(self)
                raise
            self.reference, self.ready = reference, True
            self.built = reference is not None and not self.keep
            track_image(self)
            return monotonic() - started

    # Remove a tagged image that this process built, and forget it.
    def remove(self):
        with self.lock:
            if self.built:
                try:
                    subprocess.run(["docker", "image", "rm", self.reference], capture_output=True)
                except OSError:
                    pass
            self.reset()


# Declare the images that a test class or method needs: @images(SWIFT_CPU, LUNTU). loaf test builds them first.
def images(*declared):
    def mark(target):
        target.loaf_images = (*vars(target).get("loaf_images", ()), *declared) if isinstance(target, type) \
            else (*getattr(target, "loaf_images", ()), *declared)
        return target
    return mark


# The images of a test: those of its method, then those of its class and its bases.
def test_images(test):
    method = getattr(type(test), getattr(test, "_testMethodName", ""), None)
    return (*getattr(method, "loaf_images", ()), *getattr(type(test), "loaf_images", ()))


# What one loaf test run keeps of its images: the ones it made ready and the build time noted inside tests.
class ImageRun:
    def __init__(self):
        self.images = []
        self.notes = Counter()
        self.lock = Lock()


# The run in progress, or None; the images that a plain process made are removed when it exits.
_image_run: ImageRun | None = None
_loose_images: list[TestImage] = []


def track_image(image):
    with (_image_run.lock if _image_run else nullcontext()):
        (_image_run.images if _image_run else _loose_images).append(image)


def remove_images(made):
    for image in reversed(made):
        image.remove()
    made.clear()


atexit.register(remove_images, _loose_images)


def note_build(owner, seconds):
    """Note that a test (self) or a class fixture (cls) spent seconds building an image, so that its sample is not
    saved. Outside loaf test it does nothing."""
    run = _image_run
    if run is None:
        return
    key = f"{owner.__module__}.{owner.__qualname__}.setUpClass" if isinstance(owner, type) else owner.id()
    with run.lock:
        run.notes[key] += seconds


# Start the images of a run, and end them: remove what it built, also after Ctrl-C, and give an outer run its own back.
@contextmanager
def image_run():
    global _image_run
    previous, _image_run = _image_run, ImageRun()
    try:
        yield _image_run
    finally:
        try:
            remove_images(_image_run.images)
        finally:
            _image_run = previous


# One image of the Test images group.
class ImageCase(unittest.FunctionTestCase):
    record_badge = False

    def __init__(self, image):
        self.image = image

        def build():
            image.make()
            self.loaf_note = image.note

        super().__init__(build, description=image.name)
        self.loaf_note = ""

    def id(self):
        return self.shortDescription()


# The images that the runnable tests declare, each once, in the order in which the tests need them.
def image_suite(tests):
    found = {}
    for test in tests:
        if not statically_skipped(test):
            for image in test_images(test):
                found.setdefault(id(image), image)
    return unittest.TestSuite(ImageCase(image) for image in found.values())


# The predicted build time of each image from runtimes.json: the last build, else the mean, else IMAGE_SECONDS. A build
# takes seconds with a warm cache and many minutes with a cold one, and the cache's state usually lasts from one run to
# the next, so the last build predicts better than a mean.
def image_estimates(path):
    stored = runtimes.load_or_empty(path)["steps"].get(IMAGE_STEP, {})
    return {name: seconds for name, entry in stored.items()
            if (seconds := entry.get("last", entry.get("mean"))) is not None}


def image_prediction(estimates, image):
    return estimates.get(image.name, IMAGE_SECONDS)


# Flatten nested suites into their individual cases.
def test_cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from test_cases(item)
        else:
            yield item


# The title of the suite of a group's tests in a part: the group's title, and the part for an optional one, with its
# profile for a part that has one.
def suite_title(part: str, group_title: str) -> str:
    if part == BASELINE:
        return group_title
    profile = testgroups.profile(part)
    return f"{group_title} ({part}, {profile})" if profile else f"{group_title} ({part})"


# Sort the selected tests into suites: each part in the order of testgroups.PARTS, in it each group, each class in it and
# each test by runtime.
def grouped_suites(suite, measurements=None):
    """Return (title, suite) pairs: the baseline, then the optional parts, each in the group order of testgroups.py.

    In a suite the fastest test runs first and a skipped one last. A class or module with a fixture stays together and
    counts with the runtime of all its tests. fixed_order = True on a class keeps its tests in the alphabetical order of unittest,
    for steps that build on each other. Tests in no group run last in their part, as unregistered tests.
    """
    measurements = measurements or {}
    classes = {}
    for test in test_cases(suite):
        group, priority = find_group(type(test)) or (None, 0)
        classes.setdefault((part_of(test), group), {}).setdefault((priority, type(test)), []).append(test)

    ordered = []
    for part in PARTS:
        for group in (*GROUPS, None):
            if (part.name, group) not in classes:
                continue

            # A test that never ran counts with its part's score.
            def order(tests, score=part.score):
                return (all(statically_skipped(test) for test in tests),
                        sum(score if (seconds := measurements.get(test.id())) is None else seconds for test in tests))

            blocks, modules = [], {}
            for (_, case), tests in sorted(classes[part.name, group].items(), key=lambda item: item[0][0]):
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
            title = suite_title(part.name, group.title if group else UNREGISTERED)
            ordered.append((title, unittest.TestSuite(test for tests in sorted(blocks, key=order) for test in tests)))
    return ordered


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


# Keep only the suites of resource parts whose cases are all independent enough to run together.
def parallel_groups(groups):
    eligible = []
    for title, group in groups:
        cases = list(test_cases(group))
        if (cases and title != PRECONDITION_GROUP and part_of(cases[0]) in RESOURCE_PARTS
                and any(not statically_skipped(case) for case in cases)
                and all(parallel_eligible(case) for case in cases)):
            eligible.append((title, cases))
    return eligible


# Read the file of test runtimes that an older launcher wrote: test IDs with seconds or null.
def load_legacy_measurements(path):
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


# The test runtimes file of an older launcher in the runtime directory, while it exists.
def legacy_file(runtime_dir):
    legacy = Path(runtime_dir) / LEGACY_RUNTIME_FILE
    return legacy if legacy.exists() or legacy.is_symlink() else None


# Read the estimated runtime of each test from the tests of the runtimes file, or from the older file while it has none:
# the moving mean, or the last sample of a blended entry (runtimes.stale).
def load_measurements(path, legacy=None):
    """A test that was found but not measured yet maps to None. Unusable entries are dropped."""
    tests = runtimes.load(path)["tests"]
    if not tests and legacy is not None:
        return load_legacy_measurements(legacy)
    return {name: runtimes.estimate(entry) for name, entry in tests.items()}


# Replace a small JSON file of the runtime folder atomically, so that readers never see a partial file.
def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", prefix=f".loaf-{path.stem}-", dir=path.parent,
                            delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(value, handle, sort_keys=True, indent=2)
            handle.write("\n")
            handle.close()
            if shared_directory(path.parent):
                temporary.chmod(0o660)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


# Merge the current samples into the tests of the runtimes file, keeping the discovered tests; return the new estimates.
# fresh: the samples replace the stored moving means instead of entering them (loaf test --fresh-runtimes); a sample
# replaces a stale mean anyway. images: the build times of the Test images group, for the step test-images.
def save_measurements(path, discovered, samples, legacy=None, fresh=False, images=None):
    """Raise OSError or AlreadyRunningError when the file cannot be written. A legacy file is removed once its
    values are in the runtimes file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        previous = load_legacy_measurements(legacy) if legacy is not None else {}
    except (OSError, UnicodeError, ValueError, OverflowError):
        previous = {}
    saved = {}

    def change(document):
        stored = document["tests"] or {name: None if seconds is None else {"mean": seconds}
                                       for name, seconds in previous.items()}
        tests = {name: stored.get(name) for name in discovered}
        for name, seconds in samples.items():
            # Exponential moving mean with a quarter of the weight on the newest sample.
            # A fresh sample starts the mean again; the run count and range go on.
            entry = tests.get(name)
            if entry is not None and (fresh or runtimes.stale(entry)):
                entry = {key: value for key, value in entry.items() if key != "mean"}
            tests[name] = runtimes.sample(entry, seconds, runtimes.TEST_WEIGHT)
        document["tests"] = tests
        if images:
            builds = document["steps"].setdefault(IMAGE_STEP, {})
            for name, seconds in images.items():
                builds[name] = runtimes.sample(builds.get(name), seconds, runtimes.STEP_WEIGHT)
        saved.update({name: runtimes.estimate(entry) for name, entry in tests.items()})

    runtimes.update(path, change)
    if legacy is not None:
        runtimes.retire(legacy)
        runtimes.retire(legacy.with_suffix(".lock"))
    return saved


# Read a JSON file of the runtime folder that loaf test wrote, or the default when there is none or it is unusable.
def read_json(path, default):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return default


# The tests that failed or erred in the most recent run, by their names from the test module on.
def load_failed(runtime_dir):
    names = read_json(Path(runtime_dir) / FAILED_FILE, [])
    return [name for name in names if isinstance(name, str)] if isinstance(names, list) else []


# The most recent selection with words or runtime options: its words and options as loaf test took them.
def load_last(runtime_dir):
    stored = read_json(Path(runtime_dir) / LAST_FILE, None)
    if not isinstance(stored, dict) or not isinstance(stored.get("words"), list) \
            or not all(isinstance(word, str) for word in stored["words"]):
        return None
    options = {key: stored.get(key) for key in ("min_runtime", "max_runtime", "max_total_runtime")}
    if not all(value is None or (type(value) in (int, float) and isfinite(value) and value >= 0)
               for value in options.values()):
        return None
    full = stored.get("full", False)
    if not isinstance(full, bool):
        return None
    return {"words": stored["words"], **options, "full": full}


def save_last(runtime_dir, words, options, full=False):
    write_json(Path(runtime_dir) / LAST_FILE, {"words": list(words), **options, "full": full})


# The names of the tests that failed, erred or passed unexpectedly; a failed class or module fixture names its class
# or module, which selects all of its tests.
def failed_names(result):
    names = []
    for test in (*(test for test, _ in (*result.errors, *result.failures)), *result.unexpectedSuccesses):
        test = getattr(test, "test_case", test)
        # A failed precondition or image is no test; the dependents of an image err themselves and are named.
        if isinstance(test, (PreconditionCase, ImageCase)):
            continue
        name = test.id()
        if fixture := re.fullmatch(r"\w+ \((.+)\)", name):
            name = fixture[1]
        names.append(short_id(name))
    return list(dict.fromkeys(names))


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


# What loaf test runs: parts, narrowed by groups and test names, then filtered by the estimated runtimes.
@dataclass(frozen=True)
class TestSelection:
    parts: tuple[str, ...] = (BASELINE,)
    groups: tuple[str, ...] = ()
    names: tuple[str, ...] = ()
    min_runtime: float | None = None
    max_runtime: float | None = None
    max_total_runtime: float | None = None
    failed: bool = False
    dry_run: bool = False
    # The full profile of the parts that have one, as loaf test --full selects it.
    full: bool = False
    # loaf test --fresh-runtimes: this run's runtimes replace the stored moving means of the tests that ran.
    fresh_runtimes: bool = False

    # The selection that the launcher passes to the runner as one JSON argument.
    @classmethod
    def from_json(cls, text):
        data = json.loads(text) if text else {}
        return cls(**{key: tuple(value) if isinstance(value, list) else value for key, value in data.items()})

    @property
    def default(self):
        return self == TestSelection(dry_run=self.dry_run, fresh_runtimes=self.fresh_runtimes)


# Seconds per capability score on this host.
def fit_host_factor(pairs):
    """The proportional model measured = host_factor * capability_score, fitted through the origin by least squares:
    H = sum(c * t) / sum(c^2). It is 1.0 before the first measurement, so the scores themselves are the first estimate."""
    denominator = sum(score * score for score, _ in pairs)
    return sum(score * seconds for score, seconds in pairs) / denominator if denominator else 1.0


# The work score of a test: zero for a static skip, else the score of its part.
def capability(test):
    # An image is predicted from its own builds (image_estimates), never from a part's score.
    if statically_skipped(test) or isinstance(test, ImageCase):
        return 0
    if isinstance(test, PreconditionCase):
        return PRECONDITION_SCORE
    return PARTS_BY_NAME[part_of(test)].score


# The keys under which the class and module fixtures of a test store their runtime.
def fixture_keys(test):
    case = type(test)
    keys = []
    if module_fixture(case):
        keys.append(f"{case.__module__}.setUpModule")
    if class_fixture(case):
        keys.append(f"{case.__module__}.{case.__qualname__}.setUpClass")
    return tuple(keys)


# The estimated runtime of each test: its moving mean, else its part's score scaled to this host.
class Estimates:
    def __init__(self, tests, measurements):
        self.measurements = measurements
        self.capability = {test.id(): capability(test) for test in tests}
        self.factor = fit_host_factor([(self.capability[name], seconds) for name, seconds in measurements.items()
                                       if seconds is not None and self.capability.get(name, 0) > 0])
        self.fixtures = {}
        self.fixture_capability = {}
        for test in tests:
            keys = fixture_keys(test)
            self.fixtures[test.id()] = keys
            for key in keys:
                self.fixture_capability[key] = max(self.fixture_capability.get(key, 0), self.capability[test.id()])

    def measured(self, name):
        return self.capability.get(name, 0) == 0 or self.measurements.get(name) is not None

    def __call__(self, name):
        if self.capability.get(name, 0) == 0:
            return 0.0
        seconds = self.measurements.get(name)
        return seconds if seconds is not None else self.capability[name] * self.factor

    # A fixture that never ran counts like one test of its part.
    def fixture(self, key):
        seconds = self.measurements.get(key)
        return seconds if seconds is not None else self.fixture_capability.get(key, 0) * self.factor

    # What a test costs when it runs alone: its estimate and the fixtures of its class and module.
    def alone(self, name):
        return self(name) + sum(self.fixture(key) for key in self.fixtures.get(name, ()))


# The measurement keys of the tests of a part with profiles and of their fixtures: a full run keeps its runtimes under
# KEY[full], beside those of the small profile.
def profiled_keys(tests):
    return {key for test in tests if testgroups.profile(part_of(test)) is not None
            for key in (test.id(), *fixture_keys(test))}


# The runtimes that a run estimates with: in the full profile those stored under KEY[full] for the profiled keys.
def profile_measurements(measurements, tests):
    if not testgroups.FULL:
        return measurements
    view = dict(measurements)
    for key in profiled_keys(tests):
        view[key] = measurements.get(key + testgroups.FULL_SUFFIX)
    return view


# Whether a test is one of the named ones: its module, class or method, from the test module on.
def named(test_id, names):
    short = short_id(test_id)
    return any(short == name or short.startswith(name + ".") for name in names)


def select(tests, estimates, selection):
    """Return the selected tests in discovery order and the test names that match no test.

    The selection is parts ∩ groups ∩ names. Then --min-runtime keeps the tests estimated above it, --max-runtime those
    at most at it, each with the fixtures that it needs when it runs alone, and --max-total-runtime the longest prefix of the tests sorted by estimate, ties by id, whose sum
    with the fixtures of their classes and modules, once each, stays within it.
    """
    parts, groups, names = set(selection.parts), set(selection.groups), selection.names
    chosen = []
    for test in tests:
        found = find_group(type(test))
        if (part_of(test) in parts and (not groups or (found is not None and found[0].id in groups))
                and (not names or named(test.id(), names))):
            chosen.append(test)
    unmatched = [name for name in names if not any(named(test.id(), (name,)) for test in tests)]

    if selection.min_runtime is not None:
        chosen = [test for test in chosen if estimates.alone(test.id()) > selection.min_runtime]
    if selection.max_runtime is not None:
        chosen = [test for test in chosen if estimates.alone(test.id()) <= selection.max_runtime]
    if selection.max_total_runtime is not None:
        total, kept, fixtures = 0.0, set(), set()
        for test in sorted(chosen, key=lambda test: (estimates(test.id()), test.id())):
            keys = [key for key in fixture_keys(test) if key not in fixtures]
            cost = estimates(test.id()) + sum(estimates.fixture(key) for key in keys)
            if total + cost > selection.max_total_runtime + 1e-9:
                break
            total += cost
            fixtures.update(keys)
            kept.add(test.id())
        chosen = [test for test in chosen if test.id() in kept]
    return chosen, unmatched


# The predicted runtime of tests with the fixtures of their classes and modules, once each.
def predicted_seconds(tests, estimates):
    fixtures = {key for test in tests for key in fixture_keys(test)}
    return sum(estimates(test.id()) for test in tests) + sum(estimates.fixture(key) for key in fixtures)


# A runtime for the selection summary: tenths below a minute.
def format_seconds(seconds):
    return f"{seconds:.1f}s" if seconds < 60 else format_duration(seconds)


# Name the baseline tests that became slow and the extended tests that became fast, from their moving means.
def drift_notes(tests, timings, *, verbose=False):
    above, below = [], []
    for test in tests:
        seconds = timings.get(test.id())
        if seconds is None or statically_skipped(test):
            continue
        part = part_of(test)
        if part == BASELINE and seconds > testgroups.DRIFT_ABOVE:
            above.append((seconds, short_id(test.id())))
        elif part == "extended" and seconds < testgroups.DRIFT_BELOW:
            below.append((seconds, short_id(test.id())))

    lines = []
    for items, text in (
            (above, f'baseline tests take more than {testgroups.DRIFT_ABOVE:g} s; mark them @optional("extended")'),
            (below, f'extended tests take less than {testgroups.DRIFT_BELOW:g} s; remove their @optional("extended")')):
        if not items:
            continue
        lines.append(f"Note: {len(items)} {text}:")
        items.sort(reverse=True)
        shown = items if verbose else items[:DRIFT_LINES]
        lines += [f"  {name} ({seconds:.2f} s)" for seconds, name in shown]
        if len(shown) < len(items):
            lines.append(f"  and {len(items) - len(shown)} more; -v lists them all.")
    return lines


# Print what a selection would run: tests per group and part, the predicted time, the test images with their predicted
# build time, and with -v each image and test. images: (name, predicted seconds, whether a build was measured).
def print_selection(selected, discovered, estimates, selection, stream, *, verbose=0, images=()):
    parts = [part.name for part in PARTS if any(part_of(test) == part.name for test in selected)]
    rows = {}
    for test in selected:
        found = find_group(type(test))
        title = found[0].title if found else UNREGISTERED
        rows.setdefault(title, Counter())[part_of(test)] += 1
    order = [group.title for group in GROUPS] + [UNREGISTERED]
    width = max([len("Group"), len("Predicted time"), *map(len, rows)])
    columns = [max(len(part), 6) for part in parts]

    def line(label, cells):
        return "  ".join([f"{label:<{width}}", *(f"{cell:>{size}}" for cell, size in zip(cells, [*columns, 6]))])

    print(f"Selected {len(selected)} of {len(discovered)} tests: "
          + ("parts " + ", ".join(map(testgroups.part_label, selection.parts))) + ".", file=stream)
    if selected:
        print(line("Group", [*parts, "Total"]), file=stream)
        for title in (title for title in order if title in rows):
            counts = rows[title]
            print(line(title, [*(str(counts[part] or "-") for part in parts), str(sum(counts.values()))]), file=stream)
        totals = [sum(part_of(test) == part for test in selected) for part in parts]
        print(line("Total", [*map(str, totals), str(len(selected))]), file=stream)
        times = [predicted_seconds([test for test in selected if part_of(test) == part], estimates) for part in parts]
        print(line("Predicted time", [*map(format_seconds, times), format_seconds(predicted_seconds(selected, estimates))]),
              file=stream)
    # The builds count apart from the tests, so that a selection by runtime does not depend on the build cache.
    if images:
        print(f"{IMAGE_GROUP}: {len(images)}, predicted {format_duration(sum(seconds for _, seconds, _ in images))}",
              file=stream)
    unmeasured = [test for test in selected if not estimates.measured(test.id())]
    if unmeasured:
        print(f"{len(unmeasured)} tests have no measurement and count with their part's estimate (marked *).",
              file=stream)
    if verbose:
        for name, seconds, measured in images:
            print(f"  {seconds:9.3f}s{' ' if measured else '*'} {'image':<10} {name}", file=stream)
        for test in sorted(selected, key=lambda test: (estimates(test.id()), test.id())):
            mark = " " if estimates.measured(test.id()) else "*"
            print(f"  {estimates(test.id()):9.3f}s{mark} {part_of(test):<10} {short_id(test.id())}", file=stream)
    for note in drift_notes(selected, estimates.measurements, verbose=verbose >= 1):
        print(note, file=stream)


# Time the class and module fixtures of the selected tests under their keys while the run lasts. A fixture that raised,
# also with a skip, goes into failed: its sample measures no fixture that worked.
@contextmanager
def timed_fixtures(tests, samples, failed=None):
    restore = []
    failed = set() if failed is None else failed

    def wrap(owner, name, key, call):
        def timed(*args):
            started = monotonic()
            try:
                return call(*args)
            except BaseException:
                failed.add(key(*args))
                raise
            finally:
                subject = key(*args)
                samples[subject] = samples.get(subject, 0.0) + monotonic() - started
        timed.loaf_timed = True
        restore.append((owner, name, vars(owner).get(name) if isinstance(owner, type) else getattr(owner, name)))
        return timed

    for case in {type(test) for test in tests}:
        if class_fixture(case):
            for name in ("setUpClass", "tearDownClass"):
                method = getattr(case, name)
                if getattr(method.__func__, "loaf_timed", False):
                    continue
                timed = wrap(case, name, lambda cls: f"{cls.__module__}.{cls.__qualname__}.setUpClass",
                             method.__func__)
                setattr(case, name, classmethod(timed))
        module = sys.modules.get(case.__module__)
        if module_fixture(case):
            for name in ("setUpModule", "tearDownModule"):
                function = getattr(module, name, None)
                if function is not None and not getattr(function, "loaf_timed", False):
                    key = f"{case.__module__}.setUpModule"
                    setattr(module, name, wrap(module, name, lambda key=key: key, function))
    try:
        yield
    finally:
        for owner, name, original in reversed(restore):
            if original is None:
                delattr(owner, name)
            else:
                setattr(owner, name, original)


# Draw a fixed-width bar so that line lengths stay stable while progress changes.
def progress_bar(completed, total):
    filled = 10 * completed // total
    return f"[{'#' * filled}{'-' * (10 - filled)}]"


# Track remaining work, measured and estimated time, and render a live two-line progress display.
class TestProgress:
    # Seed counters and derive per-test capability scores from the parts. images: the predicted build time of each image
    # of the Test images group, which counts in the ETA but neither in the host factor nor in the note.
    def __init__(self, groups, measurements, *, show_groups=True, images=None):
        self.groups = {title: tuple(test.id() for test in group) for title, group in groups}
        self.remaining = {name for names in self.groups.values() for name in names}
        self.discovered = self.remaining.copy()
        self.show_groups = show_groups

        # Static skips score zero; every other test inherits the work score of its part.
        self.capability = {}
        # A class or module fixture counts until the first of its tests starts.
        self.fixtures = {}
        for title, group in groups:
            for test in group:
                self.capability[test.id()] = capability(test)
                if keys := fixture_keys(test):
                    self.fixtures[test.id()] = keys
        self.fixture_seconds = {key: seconds for keys in self.fixtures.values() for key in keys
                                if (seconds := measurements.get(key))}
        self.started_fixtures = set()

        # Prefer a stored measurement; fall back to a host-scaled capability estimate.
        self.measurements = {name: seconds for name, seconds in measurements.items()
                             if seconds is not None and name in self.capability}
        self.predictions = {name: 0 if score == 0 else self.measurements.get(name)
                            for name, score in self.capability.items()}
        self.predictions.update({name: seconds for name, seconds in (images or {}).items() if name in self.capability})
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
            self.started_fixtures.update(self.fixtures.get(name, ()))
            self.current = (name, started)
            self.between = None

    # Record the sample of a test that passed or failed as expected, clear the current test, and count the outcome. A
    # failed, erred or skipped test keeps its estimate: its runtime says little about a run that works.
    def finish_test(self, name, label):
        with self.lock:
            started = self.running.pop(name, None)
            if label in ("PASS", "XFAIL") and started is not None:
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
        """Seconds per capability score on this host, fitted over the stored and current measurements."""
        pairs = [(self.capability[name], seconds) for name, seconds in self.measurements.items()]
        pairs += [(self.capability[name], seconds) for name, seconds in self.samples.items()
                  if name in self.capability and self.capability[name] > 0]
        return fit_host_factor(pairs)

    # Use the stored estimate if present, otherwise scale the capability score to this host.
    def estimate(self, name):
        """A real moving-average measurement, else the group's capability score scaled to this host."""
        measured = self.predictions[name]
        return measured if measured is not None else self.capability[name] * self.host_factor()

    # Estimate the remaining wall time, discounting the part of running tests already spent.
    def eta(self, scope, remaining, now):
        seconds = sum(self.estimate(name) for name in remaining)
        fixtures = {key for name in remaining for key in self.fixtures.get(name, ())} - self.started_fixtures
        seconds += sum(self.fixture_seconds.get(key, 0) for key in fixtures)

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
            # A test image says whether it was kept from an earlier run or came prebuilt.
            note = f"skipped subtests={len(skipped)}" if skipped else getattr(test, "loaf_note", "")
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
def run(tests_dir, *, verbose, write_badges, runtime_dir, badges_dir, log_file, jobs=None, selection=None,
        runtimes_file=None):
    if isinstance(selection, str):
        selection = TestSelection.from_json(selection)
    path = Path(log_file)
    runtime = Path(runtime_dir)
    # A dry run only reads: it needs neither the test lock nor the log.
    if selection is not None and selection.dry_run:
        return run_suite(tests_dir, verbose=verbose, write_badges=False, runtime_dir=runtime_dir, badges_dir=badges_dir,
                         output=TestOutput(sys.stderr, None), selection=selection, runtimes_file=runtimes_file)
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        lock = lock_file(runtime / ".test.lock", "Another test run is running. Wait for it to finish.")
        with lock:
            with nullcontext() if verbose else open_test_log(path) as log:
                output = TestOutput(sys.stderr, log)
                try:
                    return run_suite(tests_dir, verbose=verbose, write_badges=write_badges,
                                     runtime_dir=runtime_dir, badges_dir=badges_dir, output=output,
                                     log_path=None if verbose else path, jobs=jobs, selection=selection,
                                     runtimes_file=runtimes_file)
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


# Discover, select, group and execute the suite, then persist timings, failures and badges.
def run_suite(tests_dir, *, verbose, write_badges, runtime_dir, badges_dir, output, log_path=None, jobs=None,
              selection=None, runtimes_file=None):
    selection = selection or TestSelection()
    tests_dir = Path(tests_dir)
    # A standalone runtime installs its test packages into a private target.
    private = Path(runtime_dir) / "packages"
    if private.is_dir() and str(private) not in sys.path:
        sys.path.insert(0, str(private))

    # Earlier runtimes decide the order and the estimates.
    path = Path(runtimes_file) if runtimes_file else Path(runtime_dir) / RUNTIME_FILE
    try:
        measurements = load_measurements(path, legacy_file(runtime_dir))
    except (OSError, UnicodeError, ValueError, OverflowError) as exc:
        print(f"Could not read test runtimes from {path}: {exc}", file=output)
        measurements = {}

    suite = unittest.defaultTestLoader.discover(str(tests_dir), top_level_dir=str(tests_dir.parent))
    discovered = list(test_cases(suite))
    if not discovered:
        print(f"No tests discovered in {tests_dir}.", file=output)
        return 5

    if selection.failed:
        names = load_failed(runtime_dir)
        if not names:
            print("The most recent run had no failed tests.", file=output)
            return 0
        selection = replace(selection, names=tuple(names))
    # The tests read the profile when they start; a run inside a test run gives the outer run its profile back.
    full = testgroups.FULL
    testgroups.FULL = selection.full
    try:
        return run_profile(discovered, suite, measurements, path, selection, verbose=verbose, write_badges=write_badges,
                           runtime_dir=runtime_dir, badges_dir=badges_dir, output=output, log_path=log_path, jobs=jobs)
    finally:
        testgroups.FULL = full


# Select the tests in the profile of the run, then run them with their parts enabled.
def run_profile(discovered, suite, stored, path, selection, *, verbose, write_badges, runtime_dir, badges_dir, output,
                log_path, jobs):
    measurements = profile_measurements(stored, discovered)
    estimates = Estimates(discovered, measurements)
    selected, unmatched = select(discovered, estimates, selection)
    if unmatched and not selection.failed:
        print(f"Error: No test is named {', '.join(unmatched)}.", file=output)
        return 2
    if selection.dry_run:
        # The dry run predicts the builds from the last ones; it asks Docker nothing.
        builds = image_estimates(path)
        planned = [(case.image.name, image_prediction(builds, case.image), case.image.name in builds)
                   for case in image_suite(selected)]
        print_selection(selected, discovered, estimates, selection, sys.stdout, verbose=verbose, images=planned)
        return 0
    if not selected:
        print("No test matches the selection. 'loaf test --dry-run' shows what a selection holds.", file=output)
        return 5
    if not selection.default:
        print(f"Selected {len(selected)} of {len(discovered)} tests.", file=output)
    if selection.full and not profiled_keys(selected):
        print(f"Note: --full changes only the parts {', '.join(testgroups.PROFILED_PARTS)}, which the selection does "
              "not hold.", file=output)

    # Only the selected tests run; those of a resource part may run because their part is enabled. A run inside a test
    # run, as the runner's own tests make, gives the outer run its parts back.
    enabled = set(testgroups.ENABLED)
    testgroups.ENABLED.clear()
    testgroups.ENABLED.update(part_of(test) for test in selected)
    try:
        return run_selected(selected, discovered, suite, measurements, estimates, path, verbose=verbose,
                            write_badges=write_badges, runtime_dir=runtime_dir, badges_dir=badges_dir, output=output,
                            log_path=log_path, jobs=jobs, fresh_runtimes=selection.fresh_runtimes)
    finally:
        testgroups.ENABLED.clear()
        testgroups.ENABLED.update(enabled)


# Group and run the selected tests, then persist timings, failures and badges.
def run_selected(selected, discovered, suite, measurements, estimates, path, *, verbose, write_badges, runtime_dir,
                 badges_dir, output, log_path, jobs, fresh_runtimes=False):
    groups = grouped_suites(unittest.TestSuite(selected), measurements)
    # Measurements of deselected tests and of fixtures stay; those of removed tests go.
    preconditions = precondition_suite(unittest.TestSuite(selected))
    kept = [*(test.id() for test in discovered), *(test.id() for test in precondition_suite(suite)),
            *{key for test in discovered for key in fixture_keys(test)},
            *sorted(key + testgroups.FULL_SUFFIX for key in profiled_keys(discovered))]
    # A full run keeps the runtimes of the profiled tests under KEY[full].
    full_keys = profiled_keys(selected) if testgroups.FULL else set()

    # Shared preconditions run as their own leading group so failures stop the run early.
    if preconditions.countTestCases():
        groups.insert(0, (PRECONDITION_GROUP, preconditions))

    jobs = test_jobs(jobs)
    eligible = parallel_groups(groups)
    concurrent = jobs > 1 and sum(len(cases) for _, cases in eligible) > 1

    # The images of the selected tests build in a group of their own after the baseline part, right before the first
    # suite that needs one, or before the parallel batch when a suite in it needs one; never beside a suite (VER-4).
    image_cases = image_suite(selected)
    if image_cases.countTestCases():
        def needs_images(group):
            return any(test_images(test) for test in test_cases(group) if not statically_skipped(test))

        batch = {title for title, _ in eligible} if concurrent else set()
        first = next(index for index, (_, group) in enumerate(groups) if needs_images(group))
        if any(needs_images(group) for title, group in groups if title in batch):
            first = min(first, next(index for index, (title, _) in enumerate(groups) if title in batch))
        groups.insert(first, (IMAGE_GROUP, image_cases))
    builds = image_estimates(path)
    image_names = {case.id() for case in image_cases}

    progress = None
    if verbose < 2:
        progress = TestProgress(groups, measurements, show_groups=verbose >= 1,
                                images={case.id(): image_prediction(builds, case.image) for case in image_cases})

    # Color only on a terminal that did not opt out.
    color = sys.stderr.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"

    # Run independent end-to-end groups together, with longer cases scheduled first.
    def run_parallel(result, parallel):
        tasks = []
        for title, cases in parallel:
            for test in cases:
                tasks.append((estimates(test.id()), title, test))
        tasks.sort(key=lambda item: -item[0])

        group_counts = {title: Counter() for title, _ in parallel}
        if result.verbose >= 1:
            for title, _ in parallel:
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
        for title, _ in parallel:
            result.overall += group_counts[title]
            result.print_summary(group_counts[title], title)

    # Run groups in order, starting each fresh and aborting after a failed precondition group.
    def run_groups(result):
        if not concurrent:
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
    fixture_samples, failed_fixtures = {}, set()

    # Keep the timings of the tests that ran, of their fixtures and of the image builds, and name the tests that drifted
    # out of their part. A sample with a build inside it is not saved (BUILD_NOTE_SECONDS).
    def save(built, notes=True):
        if not progress:
            return
        samples = {name: seconds for name, seconds in {**progress.samples, **fixture_samples}.items()
                   if name not in failed_fixtures}
        images = {name: samples.pop(name) for name in image_names if name in samples}
        dropped = sorted(name for name in samples if built.notes[name] >= BUILD_NOTE_SECONDS)
        for name in dropped:
            del samples[name]
        try:
            samples = {name + (testgroups.FULL_SUFFIX if name in full_keys else ""): seconds
                       for name, seconds in samples.items()}
            timings = save_measurements(path, kept, samples, legacy_file(runtime_dir), fresh=fresh_runtimes,
                                        images=images)
        except (OSError, AlreadyRunningError) as exc:
            print(f"Could not save test runtimes to {path}: {exc}", file=output)
            return
        if dropped:
            print(f"Note: {len(dropped)} runtimes were not saved: images were built inside them: "
                  f"{', '.join(map(short_id, dropped))}", file=output)
        if notes:
            for note in drift_notes(selected, timings, verbose=verbose >= 1):
                print(note, file=output)

    built = ImageRun()
    try:
        # The run removes the images that it built when it ends, also after Ctrl-C; the kept ones stay.
        with image_run() as built, timed_fixtures(selected, fixture_samples, failed_fixtures):
            if progress:
                with progress:
                    result = runner.run(run_all)
            else:
                result = runner.run(run_all)
            save(built)
    except KeyboardInterrupt:
        # Keep the timings of the tests that finished, then leave without a traceback.
        save(built, notes=False)
        print("Interrupted.", file=output)
        return 130

    # A failed precondition keeps the failures of the run before it for loaf test failed.
    if not any(isinstance(test, PreconditionCase) for test, _ in (*result.errors, *result.failures)):
        try:
            write_json(Path(runtime_dir) / FAILED_FILE, failed_names(result))
        except OSError as exc:
            print(f"Could not save the failed tests: {exc}", file=output)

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
