"""Progress for service startup and transfer streams on terminals and in logs."""

from contextlib import contextmanager
from shutil import get_terminal_size
import sys
from threading import Event, Thread
from time import monotonic
from typing import Iterator


# Emit periodic elapsed-time lines only for non-terminal output, where Compose is not redrawing itself.
@contextmanager
def wait_status(message: str, interval: float = 10) -> Iterator[None]:
    """Report elapsed time during a service readiness wait in logs and other non-terminal output.

    On a terminal, Compose redraws its progress display, which shows each service's elapsed time.
    A line printed in between would shift that display and duplicate its lines.
    """
    if sys.stderr.isatty():
        yield
        return

    finished = Event()
    started = monotonic()

    # Print elapsed time on the interval until the context exits.
    def report() -> None:
        while not finished.wait(interval):
            print(f"{message} ({monotonic() - started:.0f}s elapsed).", file=sys.stderr, flush=True)

    reporter = Thread(target=report, daemon=True)
    reporter.start()

    try:
        yield
    finally:
        finished.set()
        reporter.join()


# Format a byte count with binary units and the precision appropriate to its size.
def format_bytes(size: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024:
            digits = 0 if unit == "B" else 1
            return f"{size:.{digits}f} {unit}"
        size /= 1024

    return f"{size:.1f} TiB"


# Render transfer progress on a terminal or as periodic log lines.
class Progress:
    # Configure the label, optional total, and terminal/log rendering interval.
    def __init__(self, label: str, total: int | None = None, *, docker: bool = False) -> None:
        self.label = label
        self.total = total
        self.docker = docker
        self.bytes = 0

        # A wide terminal gets an in-place bar; narrower or logged output gets plain lines.
        self.stream = sys.stderr
        self.columns = get_terminal_size().columns if self.stream.isatty() else 0
        self.terminal = self.columns >= 72
        self.interval = 0.2 if self.terminal else 5.0
        self.width = 0

    # Start timing and, for Docker, begin polling because its pipe can be idle.
    def __enter__(self) -> "Progress":
        self.started = monotonic()
        self.last_update = self.started
        self.last_bytes = 0

        # Logs only need a single line for short file operations. A terminal redraws the start in place.
        if self.terminal or self.docker:
            self.render(self.started)

        if self.docker:
            self.finished = Event()
            self.reporter = Thread(target=self.refresh, daemon=True)
            self.reporter.start()

        return self

    # Finish the transfer, marking it failed when the context exited with an error.
    def __exit__(self, error, *_):
        if self.docker:
            self.finished.set()
            self.reporter.join()

        self.render(monotonic(), "failed" if error else "done")

    # Redraw at the configured interval while Docker's progress pipe is quiet.
    def refresh(self) -> None:
        # Docker can prepare layers or finalize a load while its pipe is idle.
        while not self.finished.wait(self.interval):
            self.render(monotonic())

    # Accumulate bytes and redraw when enough time has passed.
    def advance(self, count: int) -> None:
        self.bytes += count
        if self.docker:
            return

        now = monotonic()
        if now - self.last_update >= self.interval:
            self.render(now)

    # Render a transfer line with rate, ETA and an optional terminal bar.
    def render(self, now: float, status: str = "") -> None:
        transferred = self.bytes
        elapsed = now - self.started

        if self.docker and not status:
            duration = now - self.last_update
            rate = (transferred - self.last_bytes) / duration if duration else 0
        else:
            rate = transferred / elapsed if elapsed else 0

        self.last_update = now
        self.last_bytes = transferred
        timing = f"{elapsed:.1f}s"
        amount = format_bytes(transferred)

        if self.total is not None:
            remaining = max(0, self.total - transferred)
            # Floor the percentage so it reaches 100 only after all bytes move.
            percent = 100 * min(transferred, self.total) // self.total if self.total else 100
            amount = f"{percent:3}% {amount}/{format_bytes(self.total)}"
            if remaining and rate and not status:
                timing = f"ETA {remaining / rate:.0f}s"

        label = f"{self.label}: "
        line = f"{amount}  {format_bytes(rate)}/s  {timing}"
        if status:
            line += f"  {status}"
        elif self.docker and not rate:
            line += "  waiting for Docker"

        if self.terminal:
            slots = min(10, self.columns - len(label) - len(line) - 4)
            if self.total is not None and slots > 0:
                filled = percent * slots // 100
                label += f"[{'#' * filled}{'-' * (slots - filled)}] "

        text = label + line
        if self.terminal:
            # A wrapped line could not be redrawn in place: cut the label first, keeping the numbers.
            if len(text) > self.columns - 1:
                keep = max(0, self.columns - 2 - len(line))
                text = (label[:keep].rstrip() + "… " + line)[:self.columns - 1]
            self.stream.write("\r" + text.ljust(self.width) + ("\n" if status else ""))
            self.width = len(text)
        else:
            self.stream.write(text + "\n")

        self.stream.flush()


# Wrap a stream so tarfile reads and writes advance a Progress counter.
class TrackedStream:
    """Count bytes as tarfile reads or writes a wrapped stream."""

    # Keep the wrapped stream and the progress sink it feeds.
    def __init__(self, stream, progress: Progress) -> None:
        self.stream = stream
        self.progress = progress

    # Forward reads and count the bytes actually returned.
    def read(self, size: int) -> bytes:
        data = self.stream.read(size)
        self.progress.advance(len(data))
        return data

    # Forward writes and count the bytes actually accepted.
    def write(self, data: bytes) -> int:
        written = self.stream.write(data)
        self.progress.advance(written)
        return written
