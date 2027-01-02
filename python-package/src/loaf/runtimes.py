"""One file of measured runtimes that the estimates of loaf's progress displays come from.

runtimes.json in the data folder keeps three sections:
- "steps": per command log, each status line step (OUT-1) with its moving-average duration in seconds;
- "transfers": per kind of byte transfer (hash, unpack, compress, Docker save or load, ...) its moving-average rate in
  bytes per second, which the transfer bars and the backup stages use before their own rate is known;
- "tests": per test case its moving-average runtime, or null for a case that was found but not measured yet.
  loaf test keeps the builds of its test images as the steps of "test-images".

Every measured entry also keeps its last sample, the shortest and longest one, the number of runs and when it last changed.
Writing is best effort: a read-only project, such as the command guard's, or a busy lock never fails a command.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from math import isfinite
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from time import monotonic, sleep
from typing import Any

from . import assets
from .locks import AlreadyRunningError, lock_file, shared_directory

FILE = Path("dist/runtimes.json")
SECTIONS = ("steps", "transfers", "tests")
# The weight of the newest sample in each moving average.
STEP_WEIGHT = 0.3
TRANSFER_WEIGHT = 0.3
TEST_WEIGHT = 0.25
# A transfer sample below these sizes mostly measures its setup, not its rate.
MIN_TRANSFER_BYTES = 1024 * 1024
MIN_TRANSFER_SECONDS = 0.5
# How long a writer waits for another one to finish its update.
LOCK_WAIT = 5.0
ERRORS = (OSError, AlreadyRunningError, ValueError, TypeError, OverflowError, UnicodeError)


# The runtimes file of a project: data/runtimes.json, or dist/runtimes.json of the system deployment.
def path_for(project: Path) -> Path:
    return assets.data_path(project, FILE)


def _number(value: Any) -> float | None:
    return float(value) if type(value) in (int, float) and isfinite(value) and value >= 0 else None


# Keep the valid fields of one entry; an older file stored the bare mean, which becomes an entry with that mean.
def _entry(value: Any) -> dict[str, Any] | None:
    if (mean := _number(value)) is not None:
        return {"mean": mean}
    if not isinstance(value, dict):
        return None
    entry: dict[str, Any] = {key: number for key in ("mean", "last", "min", "max", "rate", "last_rate", "bytes", "seconds")
                             if (number := _number(value.get(key))) is not None}
    if type(value.get("runs")) is int and value["runs"] > 0:
        entry["runs"] = value["runs"]
    if isinstance(value.get("updated"), str):
        entry["updated"] = value["updated"]
    return entry if "mean" in entry or "rate" in entry else None


def _entries(value: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(value, dict):
        return {}
    return {name: entry for name, item in value.items() if isinstance(name, str) and (entry := _entry(item)) is not None}


# Read the file, dropping what is unusable. A missing file is empty; a file that is not a JSON object raises ValueError.
def load(path: Path) -> dict[str, dict]:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise OSError(f"The runtimes file must be a regular file: {path}")
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {section: {} for section in SECTIONS}
    if not isinstance(stored, dict):
        raise ValueError(f"Expected a JSON object of runtimes in {path}.")

    steps = stored.get("steps")
    tests = stored["tests"] if isinstance(stored.get("tests"), dict) else {}
    return {
        "steps": {name: _entries(entries) for name, entries in steps.items()
                  if isinstance(name, str)} if isinstance(steps, dict) else {},
        "transfers": _entries(stored.get("transfers")),
        # A test that was found but never measured keeps null, so that its group's score estimates it.
        "tests": {name: None if item is None else entry for name, item in tests.items()
                  if isinstance(name, str) and (item is None or (entry := _entry(item)) is not None)},
    }


# Read the file for an estimate; an unreadable file gives no estimates.
def load_or_empty(path: Path | None) -> dict[str, dict]:
    try:
        if path is not None:
            return load(path)
    except ERRORS:
        pass
    return {section: {} for section in SECTIONS}


# The moving average of an entry, or None.
def mean(entry: Any) -> float | None:
    return entry.get("mean") if isinstance(entry, dict) else _number(entry)


# Whether an entry's mean is no moving mean of its own samples: the bare mean of an older launcher, which has no run
# count, or a blend of such a mean with samples, which lies outside the range of the samples (a moving mean of samples
# stays inside it). Its next sample replaces the mean instead of entering it.
def stale(entry: Any) -> bool:
    if not isinstance(entry, dict) or entry.get("mean") is None:
        return False
    if "runs" not in entry:
        return True
    low, high, value = entry.get("min"), entry.get("max"), entry["mean"]
    # The rounding of each sample to microseconds may leave the mean just outside the range.
    return low is not None and high is not None and not low - 1e-5 <= value <= high + 1e-5


# The runtime that an entry predicts: its moving mean, or the last sample of a blended one.
def estimate(entry: Any) -> float | None:
    if isinstance(entry, dict) and stale(entry) and entry.get("last") is not None:
        return entry["last"]
    return mean(entry)


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# Fold one duration into an entry: the moving mean, the last, shortest and longest sample, the count and the time.
def sample(entry: dict[str, Any] | None, seconds: float, weight: float) -> dict[str, Any]:
    entry = dict(entry or {})
    previous = entry.get("mean")
    runs = entry.get("runs", 1 if previous is not None else 0)
    entry.update(mean=round(seconds if previous is None else (1 - weight) * previous + weight * seconds, 6),
                 last=round(seconds, 6), min=round(min(entry.get("min", seconds), seconds), 6),
                 max=round(max(entry.get("max", seconds), seconds), 6), runs=runs + 1, updated=_now())
    return entry


# Fold one transfer into an entry: the moving rate in bytes per second, and the size, duration and rate of the last one.
def sample_rate(entry: dict[str, Any] | None, count: int, seconds: float, weight: float = TRANSFER_WEIGHT) -> dict[str, Any]:
    entry = dict(entry or {})
    rate = count / seconds
    previous = entry.get("rate")
    entry.update(rate=round(rate if previous is None else (1 - weight) * previous + weight * rate, 3),
                 last_rate=round(rate, 3), bytes=count, seconds=round(seconds, 6),
                 runs=entry.get("runs", 1 if previous is not None else 0) + 1, updated=_now())
    return entry


# Change the file under its lock: read it again, let change edit it, and replace it atomically.
def update(path: Path, change: Callable[[dict[str, dict]], None]) -> None:
    """Raise OSError or AlreadyRunningError when the file cannot be written. The data folder is not created here."""
    deadline = monotonic() + LOCK_WAIT
    while True:
        try:
            with lock_file(path.with_suffix(".lock"), "Another loaf process is saving runtimes."):
                try:
                    document = load(path)
                except (ValueError, UnicodeError, OverflowError):
                    # An unreadable file only loses its estimates.
                    document = {section: {} for section in SECTIONS}
                change(document)
                _write(path, document)
                return
        except AlreadyRunningError:
            if monotonic() >= deadline:
                raise
            sleep(0.05)


def _write(path: Path, document: dict[str, dict]) -> None:
    # Write beside the target first so readers never see a partially written file.
    with NamedTemporaryFile(mode="w", encoding="utf-8", prefix=".loaf-runtimes-", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump({section: document.get(section, {}) for section in SECTIONS}, handle, sort_keys=True, indent=2)
            handle.write("\n")
            handle.close()
            if shared_directory(path.parent):
                temporary.chmod(0o660)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


# Update the file and report success; a failure only loses this sample.
def try_update(path: Path | None, change: Callable[[dict[str, dict]], None]) -> bool:
    if path is None or not path.parent.is_dir():
        return False
    try:
        update(path, change)
    except ERRORS:
        return False
    return True


# --- Transfers of the running command ---
# The file of the running command, its transfer rates as they were read, and the samples that it has not written yet.
_active: Path | None = None
_rates: dict[str, float] | None = None
_pending: dict[str, list[float]] = {}
_state = Lock()


@contextmanager
def recording(path: Path | None) -> Iterator[None]:
    """Let the transfers in this block read their estimates from path and record their rates in it when it ends."""
    global _active, _rates, _pending
    with _state:
        previous = _active, _rates, _pending
        _active, _rates, _pending = path, None, {}
    try:
        yield
    finally:
        flush()
        with _state:
            _active, _rates, _pending = previous


# Choose the file of a recording block once the command knows its project.
def activate(path: Path | None) -> None:
    global _active, _rates
    with _state:
        _active, _rates = path, None


# The stored rate of a kind of transfer in bytes per second, or None while it has none.
def rate(kind: str | None) -> float | None:
    global _rates
    if kind is None:
        return None
    with _state:
        if _active is None:
            return None
        if _rates is None:
            _rates = {name: entry["rate"] for name, entry in load_or_empty(_active)["transfers"].items()
                      if entry.get("rate")}
        return _rates.get(kind)


# Add a finished transfer to the samples of its kind; all transfers of a kind in one command are one sample.
def note(kind: str | None, count: int, seconds: float) -> None:
    if kind is None or count <= 0 or seconds <= 0:
        return
    with _state:
        if _active is None:
            return
        totals = _pending.setdefault(kind, [0, 0.0])
        totals[0] += count
        totals[1] += seconds


# Write the samples that are large enough to measure a rate.
def flush() -> None:
    global _rates
    with _state:
        path = _active
        samples = {kind: (int(count), seconds) for kind, (count, seconds) in _pending.items()
                   if count >= MIN_TRANSFER_BYTES and seconds >= MIN_TRANSFER_SECONDS}
        _pending.clear()
    if not samples:
        return

    def change(document: dict[str, dict]) -> None:
        for kind, (count, seconds) in samples.items():
            document["transfers"][kind] = sample_rate(document["transfers"].get(kind), count, seconds)

    if try_update(path, change):
        with _state:
            _rates = None


# Remove a file of the format before runtimes.json once its values are in it.
def retire(legacy: Path) -> None:
    try:
        if legacy.is_file() and not legacy.is_symlink():
            os.unlink(legacy)
    except OSError:
        pass
