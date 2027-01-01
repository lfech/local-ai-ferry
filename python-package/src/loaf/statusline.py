"""Short, color-coded status lines: "DESCRIPTION: [ok]".

A step's line reads "DESCRIPTION: [working]" while it runs, followed on a terminal by the latest progress of a
step that reports it, such as a model download or an image build, and ends as [ok], [kept] when it found its result
already in place, [skip], [fail] when its work failed, [error] when loaf could not run it, or [abort] on an
interrupt. Everything that the step and its child processes write goes to a log, whose path a failed step shows
with the end of its output. Lines that loaf prints during a step starting with "Note:" or "Warning:" need the
user's attention and always follow the status line; other lines and skip reasons appear only with --verbose,
which also shows the full output as it comes instead of logging it.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager, suppress
import io
import json
from math import isfinite
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from threading import Event, Thread
from time import monotonic
from typing import Any

from . import runtimes

STATES = {"working": None, "ok": 32, "kept": 32, "skip": 33, "warn": 33, "fail": 31, "error": 31, "abort": 31}
# A previous successful run must be at least this long before its duration is worth showing as an estimate.
MIN_ESTIMATE = 15.0
# The durations file of each command log before runtimes.json; a step's first update moves its values there.
TIMINGS_SUFFIX = ".timings.json"


# Load the moving-average durations of a file of the format before runtimes.json.
def load_timings(path: Path) -> dict[str, float]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}

    if not isinstance(data, dict):
        return {}

    return {name: float(seconds) for name, seconds in data.items()
            if isinstance(name, str) and isinstance(seconds, (int, float))
            and isfinite(seconds) and seconds >= 0}



# How much of the end of a step's log the progress text is taken from, once per second.
PROGRESS_TAIL = 4096
# Terminal control sequences, also one that the tail cuts off; a cursor movement separates two redraws of a line.
CONTROL = re.compile(r"\x1b(\[[0-9;?]*[ -/]*([@-~]|$)|\][^\x07\x1b]*(\x07|\x1b\\|$))?")
# BuildKit's plain output: "#12 [service stage 3/5] RUN ..." starts step 3 of a stage's 5, "#12 DONE 0.4s" or
# "#12 CACHED" finishes it, and each of its lines starts with the "#12 " of the operation that it belongs to.
# "#20 [service] exporting to image" ends a service's image.
BUILD_STEP = re.compile(r"#(\d+) \[(.*?) ?(\d+)/(\d+)\] ")
BUILD_EXPORT = re.compile(r"#(\d+) \[([^\] ]+)\] exporting to image")
BUILD_FINISHED = re.compile(r"#(\d+) (DONE|CACHED)\b")
BUILD_LINE = re.compile(r"#\d+ ")
# The longest unfinished output line kept between two reads; a longer one is not counted as a build step.
LINE_LIMIT = 65536
# Ollama names the layer it downloads, "pulling 65b8fcd92af6: 45% ...", which only lengthens the line.
OLLAMA_LAYER = re.compile(r"pulling [0-9a-f]{12,}: ")
# The space between a number and its byte unit, as in "2.1 GB" or "50 MB/s", which the progress text drops.
UNIT_SPACE = re.compile(r"(?<=\d) (?=[kKMGTP]?i?B\b)")


# Keep the printable text of one output line, without progress bars, spinners or repeated spaces.
def _printable(segment: str) -> str:
    kept = "".join(character for character in segment if character.isprintable()
                   and not ("\u2580" <= character <= "\u259f" or "\u2800" <= character <= "\u28ff"))
    return " ".join(kept.split())


# Count BuildKit's finished build steps in a step's output, line by line.
class BuildSteps:
    """The build steps that BuildKit finished, of all steps in the stages that it has started so far.

    BuildKit shows a step that two images share only once, under one of them; the other image's step counts as
    finished when that image's export finishes."""

    def __init__(self):
        self.operations: dict[str, tuple[str, int]] = {}
        self.exports: dict[str, str] = {}
        self.totals: dict[str, int] = {}
        self.finished: set[tuple[str, int]] = set()

    # Note a step's start with its stage's size, an image's export, or the finish of either.
    def feed(self, line: str) -> None:
        if step := BUILD_STEP.match(line):
            operation, stage, number, total = step.groups()
            self.operations[operation] = (stage, int(number))
            self.exports.pop(operation, None)
            self.totals[stage] = int(total)
        elif export := BUILD_EXPORT.match(line):
            self.exports[export[1]] = export[2]
            self.operations.pop(export[1], None)
        elif finished := BUILD_FINISHED.match(line):
            if finished[1] in self.operations:
                self.finished.add(self.operations[finished[1]])
            elif image := self.exports.get(finished[1]):
                self.finished.update((stage, number) for stage, total in self.totals.items()
                                     if stage == image or stage.startswith(f"{image} ")
                                     for number in range(1, total + 1))

    def describe(self) -> str | None:
        return f"{len(self.finished)}/{sum(self.totals.values())} steps done" if self.totals else None


# Find the latest progress in the end of a step's output.
def progress(tail: str, build: BuildSteps | None = None) -> str | None:
    """The last line that the step's tools printed or redrew, or for BuildKit's output the count of its finished
    build steps; None when there is no news, such as BuildKit output before its first build step."""
    lines = [text for text in map(_printable, re.split(r"[\r\n]", CONTROL.sub("\n", tail))) if text]
    if not lines:
        return None
    if not BUILD_LINE.match(lines[-1]):
        return UNIT_SPACE.sub("", OLLAMA_LAYER.sub("", lines[-1], count=1))

    return build.describe() if build else None


# Results that a step reports by returning one of these instead of None.
RESULT_STATES = ("ok", "kept", "skip", "warn")
ATTENTION = ("Note:", "Warning:")
TAIL_LINES = 20


# Decide whether a stream supports color based on tty, NO_COLOR and TERM.
def color(stream) -> bool:
    try:
        tty = stream.isatty()
    except (AttributeError, ValueError):
        return False

    return tty and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"


# Render the bracketed state, adding an ANSI color when the stream allows it.
def label(state: str, stream=None) -> str:
    """The bracketed state, colored on a terminal."""
    code = STATES[state]
    text = f"[{state}]"

    return f"\x1b[{code}m{text}\x1b[0m" if code and color(sys.stdout if stream is None else stream) else text


# Combine a description, state label and optional detail into one line (OUT-1).
def line(description: str, state: str, detail: str = "", stream=None) -> str:
    return f"{description}: {label(state, stream)}" + (f" {detail}" if detail else "")


# Make paths under the working directory relative without touching similar-looking text.
def shorten(text: str) -> str:
    """Write the paths below the working directory relative to it, so that they stay valid where they are shown."""
    try:
        base = os.getcwd()
    except OSError:
        return text

    if base == os.sep:
        return text

    return re.sub(rf"(?<![\w./-]){re.escape(base + os.sep)}(?=\S)", "", text)


# Distinguish a deliberate abort or failed work from an internal execution error.
def failure_state(exc: BaseException) -> str:
    """fail: the work itself failed, as a command or a check reports; error: loaf could not do it."""
    if isinstance(exc, KeyboardInterrupt):
        return "abort"

    return "fail" if isinstance(exc, (subprocess.CalledProcessError, ValueError)) else "error"


# Capture stdout for the summary while forwarding it to the step log.
class _Results(io.TextIOBase):
    """Standard output during a step: kept for the summary and copied to the log."""

    encoding = "utf-8"

    # Keep the log handle and a text buffer for the summary.
    def __init__(self, log):
        self.log, self.text = log, io.StringIO()

    # Advertise write support required by TextIOBase.
    def writable(self):
        return True

    # Keep the text in memory and append the same bytes to the log.
    def write(self, text):
        self.text.write(text)
        self.log.write(text.encode("utf-8", "replace"))
        return len(text)

    # Claim stdout's descriptor number for child processes.
    def fileno(self):
        return 1


# Forward stderr to the step log without keeping it for the summary (OUT-2).
class _Log(io.TextIOBase):
    """Standard error during a step."""

    encoding = "utf-8"

    # Keep the log handle; stderr is never summarized.
    def __init__(self, log):
        self.log = log

    # Advertise write support required by TextIOBase.
    def writable(self):
        return True

    # Append stderr bytes to the log without buffering them for a summary.
    def write(self, text):
        self.log.write(text.encode("utf-8", "replace"))
        return len(text)

    # Claim stderr's descriptor number for child processes.
    def fileno(self):
        return 2


# Open an owner-only log, falling back to a private temporary file when the path is unusable.
def open_log(path: Path, *, append: bool = False):
    """An owner-only log at path, or a private temporary file when path cannot be written."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if append:
            descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0))
        else:
            path.unlink(missing_ok=True)
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except OSError:
        # A fresh log may fall back; an append must not silently switch files.
        if append:
            raise
        descriptor, name = tempfile.mkstemp(prefix=f"loaf-{path.stem}-", suffix=path.suffix)
        path = Path(name)

    return os.fdopen(descriptor, "ab" if append else "wb", buffering=0), path


# Manage per-command logs and render each step as a single status line (OUT-1, OUT-2, OUT-3).
class Steps:
    """Run steps behind status lines. The first step of a command replaces the previous log at log_path."""

    # Remember the requested log path and verbosity; the active path starts unset.
    def __init__(self, log_path: Path, *, verbose: bool = False, runtimes_path: Path | None = None):
        """runtimes_path is the project's runtimes file (runtimes.path_for); by default it lies beside the log. The steps
        of a log are measured under the log's name."""
        self.requested, self.verbose = log_path, verbose
        self.path: Path | None = None
        self.runtimes_path = runtimes_path or log_path.with_name(runtimes.FILE.name)
        self.name = log_path.stem
        self.entries: dict[str, dict] = dict(runtimes.load_or_empty(self.runtimes_path)["steps"].get(self.name, {}))
        # The durations of an older launcher count until the step's first update moves them.
        self.legacy_path = log_path.with_suffix(TIMINGS_SUFFIX)
        self.legacy = {name: seconds for name, seconds in load_timings(self.legacy_path).items()
                       if name not in self.entries}

    # The moving-average duration of each step that succeeded before.
    @property
    def timings(self) -> dict[str, float]:
        return {**self.legacy, **{name: entry["mean"] for name, entry in self.entries.items() if "mean" in entry}}

    # The context manager needs no setup beyond construction.
    def __enter__(self):
        return self

    # Logs are closed per step, so leaving the context needs no teardown.
    def __exit__(self, *_):
        return None

    # First step truncates the requested log; later steps append to the active one.
    def log(self):
        if self.path is None:
            return self._open(open_log(self.requested))

        try:
            return self._open(open_log(self.path, append=True))
        except OSError:
            return self._open(open_log(self.requested))

    # Adopt the opened log so subsequent steps know where to append.
    def _open(self, opened):
        log, self.path = opened
        return log

    # Fold one successful duration into the moving average used for the next run's estimate.
    def _record(self, description: str, elapsed: float) -> None:
        legacy = self.legacy

        def change(document: dict) -> None:
            steps = document["steps"].setdefault(self.name, {})
            for name, seconds in legacy.items():
                steps.setdefault(name, {"mean": seconds})
            steps[description] = runtimes.sample(steps.get(description), elapsed, runtimes.STEP_WEIGHT)
            self.entries = dict(steps)

        if runtimes.try_update(self.runtimes_path, change):
            if legacy:
                runtimes.retire(self.legacy_path)
            self.legacy = {}
        else:
            # The estimate still improves within this command.
            self.entries[description] = runtimes.sample(
                self.entries.get(description) or ({"mean": legacy[description]} if description in legacy else None),
                elapsed, runtimes.STEP_WEIGHT)

    # The step's duration and its estimate at the end of its log section, for a later look at slow steps.
    def _log_runtime(self, log, description: str, state: str, elapsed: float) -> None:
        text = f"-- {state} after {elapsed:.1f} s"
        entry = self.entries.get(description) or ({"mean": self.legacy[description]} if description in self.legacy else None)
        if entry is not None:
            text += f" (estimate {entry['mean']:.1f} s"
            if entry.get("runs"):
                text += f" from {entry['runs']} run{'s' if entry['runs'] != 1 else ''}"
            if "min" in entry and "max" in entry:
                text += f", {entry['min']:.1f}-{entry['max']:.1f} s"
            text += ")"
        with suppress(OSError, ValueError):
            log.write((text + "\n").encode())

    # Run a step, returning its state and converting accepted errors into a skip.
    def run(self, description: str, action: Callable[[], Any], *,
            skip: Callable[[Exception], bool] = lambda _: False, show_progress: bool = False) -> str:
        """Return the step's state: ok, the result state that action returns, or skip when skip accepts its error.

        Any other error ends the line as fail, error or abort and propagates. show_progress adds the latest line of
        the step's output, such as a download's percentage, behind [working] on a terminal.
        """
        out = sys.stdout
        tty = not self.verbose and _isatty(out)
        started = monotonic()

        if self.verbose:
            print(line(description, "working", stream=out), flush=True)
            state = self._verbose(description, action, skip, out)
            if state == "ok":
                self._record(description, monotonic() - started)
            return state

        # Start a new log section and remember where its failure-tail should begin.
        log = self.log()
        log.write(f"\n== {description}\n".encode())
        start = log.tell()
        results = _Results(log)
        estimate = self.timings.get(description)
        timer = _Timer(description, out, estimate, (self.path, start) if show_progress and self.path else None) if tty else None
        try:
            with timer or _nothing(), self._captured(log, results):
                state = action()
        except Exception as exc:
            # An accepted error ends the step as a skip; all other errors are reported and re-raised.
            if skip(exc):
                log.write(f"Skip: {exc}\n".encode("utf-8", "replace"))
                self._log_runtime(log, description, "skip", monotonic() - started)
                self._finish(out, tty, description, "skip", results)
                log.close()
                return "skip"

            self._finish(out, tty, description, failure_state(exc), results, everything=True)
            self._log_runtime(log, description, failure_state(exc), monotonic() - started)
            log.close()
            self._tail(start)
            raise
        except BaseException as exc:
            self._finish(out, tty, description, failure_state(exc), results, everything=True)
            self._log_runtime(log, description, failure_state(exc), monotonic() - started)
            log.close()
            raise

        elapsed = monotonic() - started
        state = state if state in RESULT_STATES else "ok"
        self._log_runtime(log, description, state, elapsed)
        log.close()
        self._finish(out, tty, description, state, results)
        if state == "ok":
            self._record(description, elapsed)

        return state

    # Verbose mode streams output live and only prints the final state.
    def _verbose(self, description, action, skip, out) -> str:
        try:
            state = action()
        except Exception as exc:
            if skip(exc):
                print(line(description, "skip", str(exc), stream=out), flush=True)
                return "skip"
            print(line(description, failure_state(exc), stream=out), flush=True)
            raise
        except BaseException as exc:
            print(line(description, failure_state(exc), stream=out), flush=True)
            raise

        state = state if state in RESULT_STATES else "ok"
        print(line(description, state, stream=out), flush=True)

        return state

    # Replace a terminal timer line, then show attention lines or the full captured output on failure.
    def _finish(self, out, tty, description, state, results, *, everything=False):
        out.write(("\r\x1b[K" if tty else "") + line(description, state, stream=out) + "\n")

        for text in shorten(results.text.getvalue()).splitlines():
            if everything or text.startswith(ATTENTION):
                out.write(f"  {text}\n")

        out.flush()

    # Redirect both Python streams and the underlying file descriptors, then restore them.
    @contextmanager
    def _captured(self, log, results: _Results):
        """Point the standard streams of loaf and of its child processes at the log."""
        streams = sys.stdout, sys.stderr
        for stream in streams:
            with suppress(OSError, ValueError):
                stream.flush()

        try:
            saved = os.dup(1), os.dup(2)
        except OSError:
            saved = None

        if saved:
            os.dup2(log.fileno(), 1)
            os.dup2(log.fileno(), 2)

        sys.stdout, sys.stderr = results, _Log(log)
        try:
            yield
        finally:
            sys.stdout, sys.stderr = streams

            if saved:
                os.dup2(saved[0], 1)
                os.dup2(saved[1], 2)
                for descriptor in saved:
                    os.close(descriptor)

    # Print the last lines of this step's log and point at the complete file.
    def _tail(self, start: int) -> None:
        if self.path is None:
            return

        with suppress(OSError), self.path.open("rb") as log:
            log.seek(start)
            lines = log.read().decode("utf-8", "replace").splitlines()
            for text in lines[-TAIL_LINES:]:
                print(f"  | {text}", file=sys.stderr)

        # OUT-3
        print(shorten(f"Full output: {self.path}"), file=sys.stderr, flush=True)


# Treat any object that cannot answer isatty as a non-terminal.
def _isatty(stream) -> bool:
    try:
        return stream.isatty()
    except (AttributeError, ValueError):
        return False


# A no-op context manager used when the terminal timer is disabled.
@contextmanager
def _nothing():
    yield


# Redraw a [working] line with elapsed time on a duplicated terminal descriptor.
class _Timer:
    """The elapsed time behind [working] on a terminal, redrawn every second on the terminal's own descriptor."""

    # Duplicate the descriptor so timer output does not disturb buffered streams.
    def __init__(self, description: str, stream, estimate: float | None = None,
                 source: tuple[Path, int] | None = None):
        """source is the step's log and where its output starts, to show its latest progress."""
        self.description = description
        self.estimate = estimate
        self.source = source
        self.detail = ""
        # The build steps counted in the log up to offset, and the start of a line that was still being written.
        self.build, self.offset, self.rest = BuildSteps(), source[1] if source else 0, b""

        self.descriptor: int | None
        try:
            self.descriptor = os.dup(stream.fileno())
        except (AttributeError, OSError, ValueError, io.UnsupportedOperation):
            self.descriptor = None
            stream.write(f"{description}: [working]")
            stream.flush()

    # Start the redraw thread only when a terminal descriptor exists.
    def __enter__(self):
        if self.descriptor is None:
            return self

        self.finished, self.started = Event(), monotonic()
        self.draw()
        self.thread = Thread(target=self.redraw, daemon=True)
        self.thread.start()

        return self

    # Show a rough bar and ETA once a previous successful run was long enough; otherwise show elapsed time.
    def draw(self) -> None:
        seconds = int(monotonic() - self.started)
        if self.estimate is not None and self.estimate >= MIN_ESTIMATE:
            percent = min(99, 100 * seconds // int(self.estimate))
            filled = min(10, percent // 10)
            remaining = max(0, int(self.estimate) - seconds)
            state = f"[{'#' * filled}{'-' * (10 - filled)}] {percent}% ETA {remaining // 60}:{remaining % 60:02d}"
        else:
            elapsed = f" {seconds // 60}:{seconds % 60:02d}" if seconds >= 5 else ""
            state = f"[working{elapsed}]"

        # The line must fit the terminal's width: a wrapped line could not be redrawn. A long description is cut
        # first, so the state stays visible; the progress detail fills what is left.
        self.detail = self.latest() or self.detail
        if self.descriptor is None:
            return
        try:
            columns = os.get_terminal_size(self.descriptor).columns
        except OSError:
            columns = 80
        description = self.description
        fits = columns - 1 - len(": ") - len(state)
        if len(description) > fits:
            description = description[:max(0, fits - 1)].rstrip() + "…"
        text = f"{description}: {state}"[:max(0, columns - 1)]
        room = columns - 1 - len(text) - 1
        if self.detail and room >= 10:
            text += " " + (self.detail if len(self.detail) <= room else self.detail[:room - 1].rstrip() + "…")

        with suppress(OSError):
            os.write(self.descriptor, f"\r\x1b[K{text}".encode())

    # Count the build steps in the log's new lines, then read the latest progress from the end of the log.
    def latest(self) -> str | None:
        if self.source is None:
            return None

        path, start = self.source
        try:
            with path.open("rb") as log:
                log.seek(self.offset)
                lines, _, rest = (self.rest + log.read()).rpartition(b"\n")
                self.offset, self.rest = log.tell(), rest[-LINE_LIMIT:]
                for line in lines.decode("utf-8", "replace").splitlines():
                    self.build.feed(line)
                log.seek(max(start, self.offset - PROGRESS_TAIL))
                return progress(log.read(PROGRESS_TAIL).decode("utf-8", "replace"), self.build)
        except OSError:
            return None

    # Redraw once per second until the context exits.
    def redraw(self) -> None:
        while not self.finished.wait(1):
            self.draw()

    # Stop the redraw thread and release the duplicated descriptor.
    def __exit__(self, *_):
        if self.descriptor is None:
            return None

        self.finished.set()
        self.thread.join()
        os.close(self.descriptor)
        return None
