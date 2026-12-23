"""Turn the signals that end loaf into an exception, so that a transfer puts back what it has replaced (RST-6)."""

from __future__ import annotations

from contextlib import contextmanager
import os
import signal
import stat
import threading

SIGNALS = tuple(getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name))

# Whether somebody asked this process to end, and whether a signal must wait because data is being moved.
_requested = threading.Event()
_held = 0


class Interrupted(KeyboardInterrupt):
    """A signal, or the stop of Luntu's command guard, that ends the running transfer."""

    def __init__(self, number: int = signal.SIGTERM):
        super().__init__("interrupted")
        self.number = number


# Ask the transfer of another thread to end; it does at its next check().
def request() -> None:
    _requested.set()


def requested() -> bool:
    return _requested.is_set()


def check() -> None:
    if _requested.is_set():
        raise Interrupted()


# After a closed terminal every write to it fails, which would end the way back halfway.
def _leave_terminal() -> None:
    null = os.open(os.devnull, os.O_RDWR)
    for descriptor in (0, 1, 2):
        try:
            # isatty() already denies a terminal that is gone.
            if stat.S_ISCHR(os.fstat(descriptor).st_mode):
                os.dup2(null, descriptor)
        except OSError:
            pass
    os.close(null)


def _handle(number, _frame) -> None:
    global _held
    if number == getattr(signal, "SIGHUP", None):
        _leave_terminal()
    if _held or _requested.is_set():
        _requested.set()
        return
    _requested.set()
    raise Interrupted(number)


# A closing terminal and a service manager send several signals: only the first one interrupts, until resume().
@contextmanager
def handled():
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    _requested.clear()
    # nohup ignores SIGHUP on purpose.
    previous = {number: signal.getsignal(number) for number in SIGNALS if signal.getsignal(number) is not signal.SIG_IGN}
    for number in previous:
        signal.signal(number, _handle)
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
        _requested.clear()


# Let nothing interrupt the block. Afterwards check() raises for a signal that came meanwhile.
@contextmanager
def held():
    global _held
    _held += 1
    try:
        yield
    finally:
        _held -= 1


# The data is safe again: the next signal interrupts what follows.
def resume() -> None:
    _requested.clear()
