"""A unit test that hangs names itself (#443).

A pytest plugin, loaded by tests/conftest.py. Each test not marked
``integration`` that runs longer than HANG_SECONDS, its fixtures' setup and
teardown included, gets two things on stderr, at most once each, and then
goes on:

- a line with its node ID, so a run in ``-q`` mode, whose output shows no
  names, still says which test it is. A Python thread writes it, so it needs
  the GIL: a test that holds the GIL in C code, such as a regular expression
  that backtracks without end, gets the line only once it lets go, if ever,
  and the line may then follow the dump, or the next test's output;
- DUMP_DELAY seconds later, if the test still runs, faulthandler's dump of
  every thread's stack. faulthandler's watchdog is a C thread: it dumps on
  time even when the test holds the GIL, and the dump shows the test
  function's frame (its file and line), which names the test when the line
  can't.

An async test that yields to the event loop on each turn may be dumped in
the loop's own frames; the line names it all the same.

The line comes first and the dump after it, so the two don't interleave.
The thread that writes the line lives for the whole run: faulthandler's
watchdog reads the list of threads without a lock, so a thread that exits
while it dumps can make it spin for good, and the test then never ends.
Threads a test starts and stops itself still carry that risk; it is
faulthandler's own, the same with pytest's ``faulthandler_timeout``.

Integration tests are left alone: their fixtures boot or reuse an OpenProject
container, which can take many minutes. pytest's own ``faulthandler_timeout``
ini option can't make that distinction (it covers every test), so it stays
off; a run that sets it (``-o faulthandler_timeout=60``) gets pytest's dump
for every test instead of this one.

Both are written to a copy of the terminal's stderr, taken before any test
runs, as pytest's faulthandler plugin does: a test's own stderr is captured
and shown only when it fails, and a hung test doesn't.
"""

import faulthandler
import os
import sys
import threading
import time
from collections.abc import Generator

import pytest

HANG_SECONDS = 120.0
DUMP_DELAY = 1.0  # the dump comes this long after the line


class _Watcher(threading.Thread):
    """Writes a test's line at its deadline; one thread for the whole run."""

    def __init__(self, fd: int) -> None:
        super().__init__(name="hang_guard", daemon=True)
        self._fd = fd
        self._changed = threading.Condition()
        self._deadline: float | None = None  # on time.monotonic()'s clock
        self._note = b""
        self._stopped = False

    def run(self) -> None:
        with self._changed:
            while not self._stopped:
                if self._deadline is None:
                    self._changed.wait()
                elif (left := self._deadline - time.monotonic()) > 0:
                    self._changed.wait(left)
                else:
                    os.write(self._fd, self._note)
                    self._deadline = None

    def arm(self, seconds: float, note: str) -> None:
        with self._changed:
            self._deadline = time.monotonic() + seconds
            self._note = note.encode()
            self._changed.notify()

    def disarm(self) -> None:
        with self._changed:
            self._deadline = None
            self._changed.notify()

    def stop(self) -> None:
        with self._changed:
            self._stopped = True
            self._changed.notify()
        self.join()


_STDERR = pytest.StashKey[int]()
_WATCHER = pytest.StashKey[_Watcher]()


def pytest_configure(config: pytest.Config) -> None:
    # pytest has suspended its capture here, so fd 2 is the terminal's (or
    # whatever the run's stderr goes to).
    try:
        fileno = sys.stderr.fileno()
    except AttributeError, ValueError:  # a stderr without a file descriptor
        assert sys.__stderr__ is not None
        fileno = sys.__stderr__.fileno()
    fd = config.stash[_STDERR] = os.dup(fileno)
    watcher = config.stash[_WATCHER] = _Watcher(fd)
    watcher.start()


def pytest_unconfigure(config: pytest.Config) -> None:
    # Every test has cancelled its dump by now, so the watcher may exit.
    watcher = config.stash.get(_WATCHER, None)
    if watcher is not None:
        watcher.stop()
        del config.stash[_WATCHER]
    fd = config.stash.get(_STDERR, None)
    if fd is not None:
        os.close(fd)
        del config.stash[_STDERR]


def _pytest_dumps(config: pytest.Config) -> bool:
    """The run set pytest's own faulthandler_timeout."""
    return float(config.getini("faulthandler_timeout") or 0) > 0


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(
    item: pytest.Item, nextitem: pytest.Item | None
) -> Generator[None, object, object]:
    if item.get_closest_marker("integration") or _pytest_dumps(item.config):
        return (yield)
    fd = item.config.stash[_STDERR]
    watcher = item.config.stash[_WATCHER]
    seconds = HANG_SECONDS
    note = (
        f"\n{item.nodeid} has run for over {seconds:g} s; if it still runs "
        f"in {DUMP_DELAY:g} s, faulthandler dumps the stack of every thread "
        "(tests/hang_guard.py, #443).\n"
    )
    watcher.arm(seconds, note)
    faulthandler.dump_traceback_later(seconds + DUMP_DELAY, exit=False, file=fd)
    try:
        return (yield)
    finally:
        faulthandler.cancel_dump_traceback_later()
        watcher.disarm()


@pytest.hookimpl(tryfirst=True)
def pytest_enter_pdb(config: pytest.Config) -> None:
    """Nothing while someone is at the debugger."""
    faulthandler.cancel_dump_traceback_later()
    watcher = config.stash.get(_WATCHER, None)
    if watcher is not None:
        watcher.disarm()
