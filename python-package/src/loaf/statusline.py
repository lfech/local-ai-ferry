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
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from threading import Event, Thread
from time import monotonic

STATES = {"working": None, "ok": 32, "kept": 32, "skip": 33, "warn": 33, "fail": 31, "error": 31, "abort": 31}
# Results that a step reports by returning one of these instead of None.
RESULT_STATES = ("ok", "kept", "skip", "warn")
ATTENTION = ("Note:", "Warning:")
TAIL_LINES = 20


def color(stream) -> bool:
    try:
        tty = stream.isatty()
    except (AttributeError, ValueError):
        return False
    return tty and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"


def label(state: str, stream=None) -> str:
    """The bracketed state, colored on a terminal."""
    code = STATES[state]
    text = f"[{state}]"
    return f"\x1b[{code}m{text}\x1b[0m" if code and color(sys.stdout if stream is None else stream) else text


def line(description: str, state: str, detail: str = "", stream=None) -> str:
    return f"{description}: {label(state, stream)}" + (f" {detail}" if detail else "")


def shorten(text: str) -> str:
    """Write the paths below the working directory relative to it, so that they stay valid where they are shown."""
    try:
        base = os.getcwd()
    except OSError:
        return text
    if base == os.sep:
        return text
    return re.sub(rf"(?<![\w./-]){re.escape(base + os.sep)}(?=\S)", "", text)


def failure_state(exc: BaseException) -> str:
    """fail: the work itself failed, as a command or a check reports; error: loaf could not do it."""
    if isinstance(exc, KeyboardInterrupt):
        return "abort"
    return "fail" if isinstance(exc, (subprocess.CalledProcessError, ValueError)) else "error"


class _Results(io.TextIOBase):
    """Standard output during a step: kept for the summary and copied to the log."""

    encoding = "utf-8"

    def __init__(self, log):
        self.log, self.text = log, io.StringIO()

    def writable(self):
        return True

    def write(self, text):
        self.text.write(text)
        self.log.write(text.encode("utf-8", "replace"))
        return len(text)

    def fileno(self):
        return 1


class _Log(io.TextIOBase):
    """Standard error during a step."""

    encoding = "utf-8"

    def __init__(self, log):
        self.log = log

    def writable(self):
        return True

    def write(self, text):
        self.log.write(text.encode("utf-8", "replace"))
        return len(text)

    def fileno(self):
        return 2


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
        if append:
            raise
        descriptor, name = tempfile.mkstemp(prefix=f"loaf-{path.stem}-", suffix=path.suffix)
        path = Path(name)
    return os.fdopen(descriptor, "ab" if append else "wb", buffering=0), path


class Steps:
    """Run steps behind status lines. The first step of a command replaces the previous log at log_path."""

    def __init__(self, log_path: Path, *, verbose: bool = False):
        self.requested, self.verbose = log_path, verbose
        self.path = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def log(self):
        if self.path is None:
            return self._open(open_log(self.requested))
        try:
            return self._open(open_log(self.path, append=True))
        except OSError:
            return self._open(open_log(self.requested))

    def _open(self, opened):
        log, self.path = opened
        return log

    def run(self, description: str, action: Callable[[], object], *,
            skip: Callable[[Exception], bool] = lambda _: False) -> str:
        """Return the step's state: ok, the result state that action returns, or skip when skip accepts its error.

        Any other error ends the line as fail, error or abort and propagates.
        """
        out = sys.stdout
        tty = not self.verbose and _isatty(out)
        if self.verbose:
            print(line(description, "working", stream=out), flush=True)
            return self._verbose(description, action, skip, out)
        log = self.log()
        log.write(f"\n== {description}\n".encode())
        start = log.tell()
        results = _Results(log)
        timer = _Timer(description, out) if tty else None
        try:
            with timer or _nothing(), self._captured(log, results):
                state = action()
        except Exception as exc:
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
        return state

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

    def _finish(self, out, tty, description, state, results, *, everything=False):
        out.write(("\r\x1b[K" if tty else "") + line(description, state, stream=out) + "\n")
        for text in shorten(results.text.getvalue()).splitlines():
            if everything or text.startswith(ATTENTION):
                out.write(f"  {text}\n")
        out.flush()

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

    def _tail(self, start: int) -> None:
        if self.path is None:
            return
        with suppress(OSError), self.path.open("rb") as log:
            log.seek(start)
            lines = log.read().decode("utf-8", "replace").splitlines()
            for text in lines[-TAIL_LINES:]:
                print(f"  | {text}", file=sys.stderr)
        print(shorten(f"Full output: {self.path}"), file=sys.stderr, flush=True)


def _isatty(stream) -> bool:
    try:
        return stream.isatty()
    except (AttributeError, ValueError):
        return False


@contextmanager
def _nothing():
    yield


class _Timer:
    """The elapsed time behind [working] on a terminal, redrawn every second on the terminal's own descriptor."""

    def __init__(self, description: str, stream):
        self.description = description
        try:
            self.descriptor = os.dup(stream.fileno())
        except (AttributeError, OSError, ValueError, io.UnsupportedOperation):
            self.descriptor = None
            stream.write(f"{description}: [working]")
            stream.flush()

    def __enter__(self):
        if self.descriptor is None:
            return self
        self.finished, self.started = Event(), monotonic()
        self.draw()
        self.thread = Thread(target=self.redraw, daemon=True)
        self.thread.start()
        return self

    def draw(self) -> None:
        seconds = int(monotonic() - self.started)
        elapsed = f" {seconds // 60}:{seconds % 60:02d}" if seconds >= 5 else ""
        with suppress(OSError):
            os.write(self.descriptor, f"\r\x1b[K{self.description}: [working{elapsed}]".encode())

    def redraw(self) -> None:
        while not self.finished.wait(1):
            self.draw()

    def __exit__(self, *_):
        if self.descriptor is None:
            return None
        self.finished.set()
        self.thread.join()
        os.close(self.descriptor)
        return None
