"""The groups and parts of loaf test: what a test verifies and what it needs.

Every test has a group, by its module or class in GROUPS, and a part. The part is baseline unless an
@optional(PART) decorator on the test method or class names an optional part. loaf test runs the baseline; part words
add optional tests, group words and test names narrow the selection.
"""

from functools import wraps
import inspect
from typing import Any, NamedTuple
import unittest


# What a test verifies. Its selectors name test modules or test classes; a class never straddles two groups.
class Group(NamedTuple):
    id: str
    title: str
    selectors: tuple[str, ...]


# What a test needs. The score is the rough runtime of one test in seconds on the reference host, for tests that were
# never measured; suite names the prerequisites that testdeps.py checks for the part.
class Part(NamedTuple):
    name: str
    title: str
    score: float
    suite: str
    needs: str


BASELINE = "baseline"
# A baseline test finishes within this many seconds on the reference host and needs no Docker.
BASELINE_LIMIT = 0.5
# The drift note names a baseline test above twice the limit and an extended test below half of it, so that a test near the
# limit does not flap between the parts.
DRIFT_ABOVE = 2 * BASELINE_LIMIT
DRIFT_BELOW = BASELINE_LIMIT / 2

# The groups in the order in which their tests run within a part.
GROUPS = (
    Group("config", "Configuration and credentials", (
        "test_secrets", "test_vault", "test_exportcrypt", "test_config", "test_pins")),
    Group("setup", "Setup and deployment", (
        "test_installcache", "test_deployment", "test_cleanup", "test_cleanup_dist", "test_locks", "test_setup", "test_runtimes",
        "test_readiness", "test_docker.ComposeContractTests", "test_docker.BuiltImageTests",
        "test_docker.ShellHelperTests", "test_docker.DockerTests")),
    Group("cli", "Command line", (
        "test_launcher", "test_cli_dispatch", "test_integrations", "test_completion", "test_docker.CommandRunnerTests")),
    Group("models", "Models and inference", (
        "test_acceleration", "test_models", "test_docker.ModelScratchTests", "test_catalog", "test_docker_gpu")),
    Group("services", "Chat services and tools", (
        "test_open_webui_filter", "test_terminal_server", "test_mcpo", "test_mcpo_docker", "test_mcpo_payload",
        "test_mcpo_runtime", "test_packagelocks", "test_basepull", "test_docker_native_accounts",
        "test_docker.OptionalServiceContractTests")),
    Group("luntu", "Luntu gate and operations", (
        "test_host_commands", "test_luntu_gate", "test_guard", "test_commands", "test_backups", "test_dockerproxy",
        "test_proxypolicies")),
    Group("research", "Research and training", (
        "test_research", "test_training", "test_swift_export", "test_luntu_autobatch", "test_luntu_backend",
        "test_luntu_presets", "test_luntu_runner", "test_dataprep", "test_docker_swift")),
    Group("lotse", "Lotse", ("test_lotse", "test_luntu_lotse")),
    Group("transfer", "Archives, export and import", (
        "test_resources", "test_transfer", "test_restore_destinations", "test_restore_secrets",
        "test_transfer_failures", "test_interrupted_import", "test_power_loss")),
    Group("packaging", "Packaging, release and documentation", (
        "test_documentation", "test_release", "test_inventory", "test_requirements", "test_signing",
        "test_signing_executable", "test_package", "test_debian", "test_testing_runner", "test_testdeps",
        "test_testgroups")),
    Group("workflow", "User workflow in a browser", ("test_browser_workflow",)),
)
# The parts in the order in which they run. A test is in the one part that names what it needs most; the part's
# prerequisites cover the rest, so gpu implies Docker.
PARTS = (
    Part(BASELINE, "Baseline", 0.02, BASELINE, f"the Docker-free host and the test packages; at most {BASELINE_LIMIT:g} s"),
    Part("extended", "Extended", 0.8, BASELINE, f"the Docker-free host and the test packages; over {BASELINE_LIMIT:g} s"),
    Part("docker", "Docker", 0.5, "docker", "Docker Engine, Compose, built images and dpkg-deb; no internet"),
    Part("network", "Network", 60.0, "network", "the internet (Hugging Face, npm, PyPI); MCPO also Docker"),
    Part("cpu", "CPU workflows", 30.0, "cpu", "Docker, images, model serving and the research worker on the CPU"),
    Part("gpu", "GPU workflows", 25.0, "gpu", "the same on the configured GPU"),
    Part("browser", "Browser workflow", 190.0, "browser", "Docker, an NVIDIA GPU, the internet and Chromium"),
    # Its two tests share one pool of machines: 213 s for the small profile on the reference host, 382 s with --full.
    Part("power-loss", "Power loss", 105.0, "power-loss", "a virtual machine (QEMU); the internet for the first build"),
)
PART_NAMES = tuple(part.name for part in PARTS)
PARTS_BY_NAME = {part.name: part for part in PARTS}
GROUP_IDS = tuple(group.id for group in GROUPS)
# The parts whose tests need more than the host: a plain unittest run skips them unless the runner enabled them.
RESOURCE_PARTS = tuple(name for name in PART_NAMES if name not in (BASELINE, "extended"))
SELECTORS = {selector: (group, priority) for group in GROUPS for priority, selector in enumerate(group.selectors)}

# The parts whose tests come in two profiles: small by default, full with loaf test --full, as a release check takes
# them. A test reads FULL when it starts, and the runtimes of a full run are kept under TEST_ID[full].
PROFILED_PARTS = ("browser", "power-loss")
FULL_SUFFIX = "[full]"
# Whether loaf test --full selected the full profile in this process.
FULL = False


# The profile in which the tests of a part run: small or full, None for a part without profiles.
def profile(part: str) -> str | None:
    return ("full" if FULL else "small") if part in PROFILED_PARTS else None


# A part's name with its profile, for the selection, the run summary and the test record: power-loss (small).
def part_label(part: str) -> str:
    return f"{part} ({name})" if (name := profile(part)) else part


# The parts that loaf test selected in this process. loaf test deselects every other test; a test of a resource part
# that runs anyway, in a plain python -m unittest run, skips at call time.
ENABLED: set[str] = set()


# The group of a test class and the class's place in the table, or None for a class that no selector names.
def find_group(case: type) -> tuple[Group, int] | None:
    module = case.__module__.rsplit(".", 1)[-1]
    return SELECTORS.get(f"{module}.{case.__name__}") or SELECTORS.get(module)


# The part of a test: its method's decorator, then its class's, else the baseline.
def part_of(test) -> str:
    method = getattr(type(test), getattr(test, "_testMethodName", ""), None)
    return getattr(method, "loaf_part", None) or getattr(type(test), "loaf_part", None) or BASELINE


# The name of a test as loaf test takes it: from its test_ module on.
def short_id(test_id: str) -> str:
    names = test_id.split(".")
    start = next((index for index, name in enumerate(names) if name.startswith("test_")), 0)
    return ".".join(names[start:])


# Skip unless loaf test enabled the part, and name the command that runs the test.
def require(part: str, subject: str) -> None:
    if part not in ENABLED:
        raise unittest.SkipTest(f"Run: loaf test {part} {subject}")


def _subject(case: type, method: str = "") -> str:
    module = case.__module__.rsplit(".", 1)[-1]
    return ".".join(name for name in (module, case.__name__, method) if name)


# Wrap a test method or setUp so that it skips at call time unless its part is enabled.
def _guarded(function, part, *, method: bool):
    def subject(self):
        return _subject(type(self), self._testMethodName if method else "")

    if inspect.iscoroutinefunction(function):
        @wraps(function)
        async def guarded(self, *args, **kwargs):
            require(part, subject(self))
            return await function(self, *args, **kwargs)
    else:
        @wraps(function)
        def guarded(self, *args, **kwargs):
            require(part, subject(self))
            return function(self, *args, **kwargs)
    return guarded


# Guard a class: setUp before every test, and setUpClass when the class has a fixture of its own.
def _guard_class(case: Any, part: str) -> None:
    case.setUp = _guarded(case.setUp, part, method=False)
    fixture = case.setUpClass.__func__
    if fixture is not vars(unittest.TestCase)["setUpClass"].__func__:
        def setUpClass(cls):
            require(part, _subject(cls))
            fixture(cls)
        case.setUpClass = classmethod(wraps(fixture)(setUpClass))


def optional(part: str):
    """Put a test method or class into an optional part: @optional("extended"), @optional("docker").

    loaf test runs it only when the part is selected. In a plain unittest run a test of a resource part skips at call
    time, an extended test runs.
    """
    if part not in PART_NAMES or part == BASELINE:
        raise ValueError(f"@optional takes one of {', '.join(PART_NAMES[1:])}, not {part!r}.")

    def mark(target):
        if part in RESOURCE_PARTS:
            if isinstance(target, type):
                _guard_class(target, part)
            else:
                target = _guarded(target, part, method=True)
        target.loaf_part = part
        return target

    return mark
