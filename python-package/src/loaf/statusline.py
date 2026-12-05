"""Short, color-coded status lines: "DESCRIPTION: [ok]".

A step's line reads "DESCRIPTION: [working]" while it runs and ends as [ok], [kept] when it found its result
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

STATES = {"working": None, "ok": 32, "kept": 32, "skip": 33, "warn": 33, "fail": 31, "error": 31, "abort": 31}
# A previous successful run must be at least this long before its duration is worth showing as an estimate.
MIN_ESTIMATE = 15.0
TIMINGS_SUFFIX = ".timings.json"


# Load the moving-average durations of the steps that already succeeded once.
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


# Save the durations atomically so an interrupted write cannot leave a half JSON file.
def save_timings(path: Path, timings: dict[str, float]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps(timings, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        pass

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


# Combine a description, state label and optional detail into one line.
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


# Forward stderr to the step log without keeping it for the summary.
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


# Manage per-command logs and render each step as a single status line.
class Steps:
    """Run steps behind status lines. The first step of a command replaces the previous log at log_path."""

    # Remember the requested log path and verbosity; the active path starts unset.
    def __init__(self, log_path: Path, *, verbose: bool = False):
        self.requested, self.verbose = log_path, verbose
        self.path = None
        self.timings_path = log_path.with_suffix(TIMINGS_SUFFIX)
        self.timings = load_timings(self.timings_path)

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
        previous = self.timings.get(description)
        self.timings[description] = elapsed if previous is None else previous * 0.7 + elapsed * 0.3
        save_timings(self.timings_path, self.timings)

    # Run a step, returning its state and converting accepted errors into a skip.
    def run(self, description: str, action: Callable[[], object], *,
            skip: Callable[[Exception], bool] = lambda _: False) -> str:
        """Return the step's state: ok, the result state that action returns, or skip when skip accepts its error.

        Any other error ends the line as fail, error or abort and propagates.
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
        timer = _Timer(description, out, estimate) if tty else None
        try:
            with timer or _nothing(), self._captured(log, results):
                state = action()
        except Exception as exc:
            # An accepted error ends the step as a skip; all other errors are reported and re-raised.
            if skip(exc):
                log.write(f"Skip: {exc}\n".encode("utf-8", "replace"))
                self._finish(out, tty, description, "skip", results)
                log.close()
                return "skip"

            self._finish(out, tty, description, failure_state(exc), results, everything=True)
            log.close()
            self._tail(start)
            raise
        except BaseException as exc:
            self._finish(out, tty, description, failure_state(exc), results, everything=True)
            log.close()
            raise

        log.close()
        state = state if state in RESULT_STATES else "ok"
        self._finish(out, tty, description, state, results)
        if state == "ok":
            self._record(description, monotonic() - started)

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
    def __init__(self, description: str, stream, estimate: float | None = None):
        self.description = description
        self.estimate = estimate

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
            text = (f"\r\x1b[K{self.description}: [{'#' * filled}{'-' * (10 - filled)}] "
                    f"{percent}% ETA {remaining // 60}:{remaining % 60:02d}")
        else:
            elapsed = f" {seconds // 60}:{seconds % 60:02d}" if seconds >= 5 else ""
            text = f"\r\x1b[K{self.description}: [working{elapsed}]"

        with suppress(OSError):
            os.write(self.descriptor, text.encode())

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
