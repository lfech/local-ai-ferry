"""Progress for service startup and transfer streams on terminals and in logs."""

from contextlib import contextmanager
from math import ceil
from shutil import get_terminal_size
import sys
from threading import Event, Thread
from time import monotonic
from typing import Any, Callable, Iterator, Sequence

from . import runtimes

# Seconds before a transfer's own rate replaces the stored rate of its kind in the ETA.
WARMUP = 2.0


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


# Format a remaining duration for progress lines.
def format_duration(seconds: float) -> str:
    total = max(0, ceil(seconds))
    if total < 60:
        return f"{total} s"
    minutes, remainder = divmod(total, 60)
    if minutes < 60:
        return f"{minutes} min {remainder:02d} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min"


# The stored rate of each kind of transfer that the stages name; None when one of them has none yet.
def stage_rates(stages: Sequence[tuple]) -> dict[str, float] | None:
    rates = {stage[2]: runtimes.rate(stage[2]) for stage in stages if len(stage) > 2}
    return None if any(rate is None for rate in rates.values()) else {kind: rate for kind, rate in rates.items() if rate}


# Track a backup across its stages by the bytes each stage processes and report overall progress with a total ETA.
class StageProgress:
    """Each stage is (name, expected bytes) or (name, expected bytes, kind of transfer). A stage with a kind is estimated
    with the stored rate of that kind (runtimes.rate), any other with rate."""

    def __init__(self, stages: Sequence[tuple], rate: float, report: Callable[[str], None] | None = None,
                 interval: float = 0.5) -> None:
        self.stages: list[dict[str, Any]] = [{"name": stage[0], "total": max(0, int(stage[1])), "processed": 0,
                                              "finished": False, "rate": (runtimes.rate(stage[2]) if len(stage) > 2
                                                                          else None) or rate}
                                             for stage in stages]
        self.rate = rate
        self.report = report
        self.interval = interval
        self.current = 0
        self.last_emit = 0.0
        self.last_text: str | None = None

    # Mark a stage as active and report its start.
    def start(self, index: int) -> None:
        self.current = index
        self.stages[index]["processed"] = 0
        self.stages[index]["finished"] = False
        self._emit(force=True)

    # Correct the expected size of a stage once it is known, for example the staged archive members.
    def set_total(self, index: int, total: int) -> None:
        self.stages[index]["total"] = max(0, int(total))
        self._emit(force=True)

    # Add processed bytes to the current stage.
    def advance(self, count: int) -> None:
        if count and self.stages:
            self.stages[self.current]["processed"] += max(0, int(count))
            self._emit()

    # Mark a stage complete; its estimated size counts fully in the overall percentage.
    def finish(self, index: int | None = None) -> None:
        index = self.current if index is None else index
        self.stages[index]["finished"] = True
        self._emit(force=True)

    # Finish all stages and report 100%.
    def done(self) -> None:
        for stage in self.stages:
            stage["finished"] = True
        self._emit(force=True)

    # The overall percentage, current stage percentage, processed data and total ETA.
    def text(self) -> str:
        if not self.stages:
            return ""
        stage = self.stages[self.current]
        total_bytes = sum(item["total"] for item in self.stages)
        done_bytes = sum(item["total"] if item["finished"] else min(item["processed"], item["total"])
                         for item in self.stages)
        stage_total = stage["total"]
        stage_processed = stage_total if stage["finished"] else min(stage["processed"], stage_total)
        stage_percent = 100 if stage["finished"] or stage_total == 0 else \
            min(100, stage["processed"] * 100 // stage_total)
        overall = 100 if total_bytes == 0 and all(item["finished"] for item in self.stages) else \
            (100 * done_bytes // total_bytes if total_bytes else 0)
        line = (f"{overall}% · Stage {self.current + 1}/{len(self.stages)} {stage['name']}: "
                f"{stage_percent}% ({format_bytes(stage_processed)} / {format_bytes(stage_total)})")
        unfinished = [item for item in self.stages if not item["finished"]]
        if unfinished and all(item["rate"] > 0 for item in unfinished):
            seconds = sum(max(0, item["total"] - min(item["processed"], item["total"])) / item["rate"] for item in unfinished)
            line += f" · Total ETA {format_duration(seconds)}"
        return line

    def _emit(self, *, force: bool = False) -> None:
        if self.report is None:
            return
        now = monotonic()
        if not force and now - self.last_emit < self.interval:
            return
        text = self.text()
        if text == self.last_text:
            return
        self.last_emit = now
        self.last_text = text
        self.report(text)


# Render transfer progress on a terminal or as periodic log lines.
class Progress:
    # Configure the label, optional total, and terminal/log rendering interval.
    def __init__(self, label: str, total: int | None = None, *, docker: bool = False,
                 on_advance: Callable[[int], None] | None = None, kind: str | None = None) -> None:
        """kind names the sort of transfer, such as "hash" or "docker-load": its stored rate estimates the first
        seconds, and a successful transfer adds its own rate (runtimes.note)."""
        self.label = label
        self.total = total
        self.docker = docker
        self.on_advance = on_advance
        self.kind = kind
        self.bytes = 0

        # A wide terminal gets an in-place bar; narrower or logged output gets plain lines.
        self.stream = sys.stderr
        self.columns = get_terminal_size().columns if self.stream.isatty() else 0
        self.terminal = self.columns >= 72
        self.interval = 0.2 if self.terminal else 5.0
        self.width = 0

    # Start timing and, for Docker, begin polling because its pipe can be idle.
    def __enter__(self) -> "Progress":
        self.known_rate = runtimes.rate(self.kind)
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

        finished = monotonic()
        self.render(finished, "failed" if error else "done")
        if not error:
            runtimes.note(self.kind, self.bytes, finished - self.started)

    # Redraw at the configured interval while Docker's progress pipe is quiet.
    def refresh(self) -> None:
        # Docker can prepare layers or finalize a load while its pipe is idle.
        while not self.finished.wait(self.interval):
            self.render(monotonic())

    # Accumulate bytes and redraw when enough time has passed.
    def advance(self, count: int) -> None:
        self.bytes += count
        if self.on_advance is not None:
            self.on_advance(count)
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
            # Until the transfer's own average settles, the stored rate of its kind estimates it, marked with ~.
            average = transferred / elapsed if elapsed >= WARMUP and transferred else 0
            if remaining and not status and average:
                timing = f"ETA {remaining / average:.0f}s"
            elif remaining and not status and self.known_rate:
                timing = f"ETA ~{remaining / self.known_rate:.0f}s"
            elif remaining and not status and rate:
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
