"""A unit test that hangs names itself (#443).

A pytest plugin, loaded by tests/conftest.py. Each test not marked
``integration`` that runs longer than HANG_SECONDS, its fixtures' setup and
teardown included, gets two things on stderr, once each, and then goes on:

- a line with its node ID, so a run in ``-q`` mode, whose output shows no
  names, still says which test it is;
- faulthandler's dump of every thread's stack. faulthandler's watchdog is a
  C thread: it dumps even when the test holds the GIL, such as a regular
  expression that backtracks without end.

An async test that yields to the event loop on each turn may be dumped in
the loop's own frames; the line names it all the same.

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
from collections.abc import Generator

import pytest

HANG_SECONDS = 120.0

_STDERR = pytest.StashKey[int]()
_TIMER = pytest.StashKey[threading.Timer]()


def pytest_configure(config: pytest.Config) -> None:
    # pytest has suspended its capture here, so fd 2 is the terminal's (or
    # whatever the run's stderr goes to).
    try:
        fileno = sys.stderr.fileno()
    except AttributeError, ValueError:  # a stderr without a file descriptor
        assert sys.__stderr__ is not None
        fileno = sys.__stderr__.fileno()
    config.stash[_STDERR] = os.dup(fileno)


def pytest_unconfigure(config: pytest.Config) -> None:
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
    seconds = HANG_SECONDS
    note = (
        f"\n{item.nodeid} has run for over {seconds:g} s; faulthandler dumps "
        "the stack of every thread (tests/hang_guard.py, #443).\n"
    )
    timer = threading.Timer(seconds, os.write, (fd, note.encode()))
    timer.name, timer.daemon = "hang_guard", True
    item.config.stash[_TIMER] = timer
    timer.start()
    faulthandler.dump_traceback_later(seconds, exit=False, file=fd)
    try:
        return (yield)
    finally:
        faulthandler.cancel_dump_traceback_later()
        timer.cancel()


@pytest.hookimpl(tryfirst=True)
def pytest_enter_pdb(config: pytest.Config) -> None:
    """Nothing while someone is at the debugger."""
    faulthandler.cancel_dump_traceback_later()
    timer = config.stash.get(_TIMER, None)
    if timer is not None:
        timer.cancel()
