"""Publish test results and refresh the README badges whose suites ran."""

from collections import Counter
from datetime import datetime
from itertools import count
import os
from pathlib import Path
import platform
import re
import shutil
from tempfile import TemporaryDirectory
import unittest

from . import assets
from .config import TEST_FLAGS
from .testgroups import END_TO_END_GROUPS, FUNCTIONAL_GROUPS, find_group


# The label of each badge of testgroups.py: one for all tests that always run, and the others for the opt-in suites.
BADGES = {
    "cli": "CLI baseline",
    "inference": "GPU/CPU inference",
    "core": "Core services",
    "optional": "Optional services",
    "research": "Research",
    "browser": "Browser Workflow",
}
TEST_RECORD = "docs/records/testing.md"
BADGE_LINK = re.compile(
    r"(?m)^\[!\[[^\]\n]*\]\(docs/badges/([a-z-]+)\.svg\)\]"
    r"\(docs/records/(?:testing|verification)\.md(?:#[^)\n]+)?\)"
)


class BadgeResult(unittest.TextTestResult):
    # Track which tests started and passed so subtests can be folded into one method.
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.started = set()
        self.passed = set()

    # A test can opt out of the badges with record_badge = False.
    def startTest(self, test):
        super().startTest(test)

        if getattr(test, "record_badge", True):
            self.started.add(test)

    def addSuccess(self, test):
        super().addSuccess(test)

        self.passed.add(test)

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)

        if err is None:
            self.passed.add(test)

    def suite_counts(self) -> dict[str, tuple[int, int]]:
        """The passed and executed tests of each suite that ran, by its title."""
        # unittest reports subtest outcomes separately. Count each test
        # method once and include it if any of its subtests ran.
        failed = {
            getattr(test, "test_case", test)
            for test, _ in (*self.failures, *self.errors, *self.expectedFailures)
        } | set(self.unexpectedSuccesses)

        skipped = {test for test, _ in self.skipped}
        skipped_subtests = {getattr(test, "test_case", test) for test, _ in self.skipped}
        unattempted = skipped | (skipped_subtests - self.passed)
        ran = self.started - (unattempted - failed)
        totals = Counter(find_group(type(test))[0].title for test in ran)
        passes = Counter(find_group(type(test))[0].title for test in (ran & self.passed) - failed)

        return {group.title: (passes[group.title], totals[group.title])
                for group in (*FUNCTIONAL_GROUPS, *END_TO_END_GROUPS) if totals[group.title]}


# Render one two-cell SVG badge. The wider of label and timestamp sets the left width.
def badge_svg(label: str, timestamp: str, text: str, *, passed: bool) -> str:
    left = max(6 * len(timestamp), 7 * len(label)) + 12
    right = 7 * len(text) + 10
    width = left + right
    color = "#1a7f37" if passed else "#b42318"

    return f"""\
<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="32" viewBox="0 0 {width} 32" role="img" aria-labelledby="title">
  <title id="title">{label} · {timestamp} — {text}</title>
  <clipPath id="badge"><rect width="{width}" height="32" rx="3"/></clipPath>
  <g clip-path="url(#badge)">
    <rect width="{width}" height="32" fill="#424a53"/>
    <rect x="{left}" width="{right}" height="32" fill="{color}"/>
  </g>
  <g fill="#fff" font-family="Verdana, Arial, sans-serif" font-size="11" text-anchor="middle">
    <text x="{left / 2:g}" y="13">{label}</text>
    <text x="{left / 2:g}" y="25" font-size="9.5" fill="#e5e7eb">{timestamp}</text>
    <text x="{left + right / 2:g}" y="20">{text}</text>
  </g>
</svg>
"""


# Publish the record of every suite that ran, and the badges that add them up (VER-2).
def update_badges(project: Path, result: BadgeResult) -> None:
    suites = result.suite_counts()
    if not suites:
        print("No executed tests to record in the README badges.")
        return

    # Hold the existing checkout lock only while publishing the results.
    from .locks import PROJECT_LOCK, project_lock

    with project_lock(project / PROJECT_LOCK):
        now = datetime.now().astimezone()
        directory = project / "docs/badges"
        directory.mkdir(parents=True, exist_ok=True)
        record_path = project / TEST_RECORD
        record_path.parent.mkdir(exist_ok=True)
        record = record_path.read_text(encoding="utf-8") if record_path.exists() else "# Test run record\n"

        # Pick a heading that no earlier run already used, so anchors stay unique.
        title = f"{now:%Y-%m-%d %H:%M:%S %z} — Test badge run"
        for number in count(1):
            heading = title if number == 1 else f"{title} {number}"
            if f"## {heading}\n" not in record:
                break

        timestamp = f"{now:%Y-%m-%d %H:%M}"
        if number > 1:
            timestamp += f" #{number}"
        anchor = re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-")
        outcome = "passed" if result.wasSuccessful() else "failed"
        flags = ", ".join(f"`{name}=1`" for name in map(str.upper, TEST_FLAGS) if os.environ.get(name) == "1")
        entry = [
            f"## {heading}", "",
            f"`loaf test --badges` {outcome} on {platform.system()} with Python {platform.python_version()}.",
            f"Unittest reported {result.testsRun} cases and {len(result.skipped)} skips.",
            f"Enabled test options were {flags}." if flags else "All opt-in test options were disabled.", "",
            "| Suite | Passed / executed |", "| --- | ---: |",
            *(f"| {title} | {passed}/{total} |" for title, (passed, total) in suites.items()),
        ]

        contents = {}
        links = {}

        # Build one badge file and one README link per badge whose suites ran.
        for badge, label in BADGES.items():
            counts = [suites[group.title] for group in (*FUNCTIONAL_GROUPS, *END_TO_END_GROUPS)
                      if group.badge == badge and group.title in suites]
            if not counts:
                continue
            passed, total = map(sum, zip(*counts))
            text = f"{passed}/{total} passed"
            contents[directory / f"{badge}.svg"] = badge_svg(label, timestamp, text, passed=passed == total)
            alt = f"{label} · {timestamp} — {text}"
            links[badge] = f"[![{alt}](docs/badges/{badge}.svg)]({TEST_RECORD}#{anchor})"

        # Insert the new entry above the newest existing one.
        first_entry = re.search(r"(?m)^## ", record)
        at = first_entry.start() if first_entry else len(record)
        new_record = record[:at].rstrip() + "\n\n" + "\n".join(entry) + "\n"

        # Publish the record first so that a README link always has a target.
        contents = {record_path: new_record + ("\n" if record[at:] else "") + record[at:], **contents}
        readme_path = project / "README.md"
        if readme_path.is_file():
            readme = readme_path.read_bytes().decode("utf-8")
            updated = BADGE_LINK.sub(lambda match: links.get(match[1], match[0]), readme)
            if updated != readme:
                contents[readme_path] = updated

        # Stage on the same filesystem so each replace stays atomic.
        scratch = assets.disk_temp_dir()
        if scratch.stat().st_dev != project.stat().st_dev:
            scratch = project
        with TemporaryDirectory(prefix=".loaf-badges-", dir=scratch) as folder:
            staged = {}
            for index, (path, text) in enumerate(contents.items()):
                temporary = Path(folder) / str(index)
                temporary.write_text(text, encoding="utf-8", newline="")
                if path.is_file():
                    shutil.copymode(path, temporary)
                staged[path] = temporary
            for path, temporary in staged.items():
                temporary.replace(path)

    print("Updated test badges for " + ", ".join(BADGES[badge] for badge in links) + ".")
