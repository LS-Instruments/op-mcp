"""tests/hang_guard.py: a unit test that hangs names itself (#443).

Each check runs pytest on a few tests that spin past a short deadline, in a
child process with the guard loaded and HANG_SECONDS and DUMP_DELAY lowered,
and reads the child's stderr: the guard writes there, past the capture of
the tests' own output.
"""

import datetime
import re
import subprocess
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
# Binary fractions, so the timeout in faulthandler's header is exact.
SECONDS = 0.125  # the lowered deadline
DUMP_DELAY = 0.25  # the lowered delay from the line to the dump
SPIN = SECONDS + DUMP_DELAY + 0.125  # each test spins past the dump
CASES = 4  # tests of each kind: each dump is a chance for a thread to exit

CONFTEST = f"""
import hang_guard

hang_guard.HANG_SECONDS = {SECONDS}
hang_guard.DUMP_DELAY = {DUMP_DELAY}
pytest_plugins = ["hang_guard"]
"""

SPINNING = f"""
import asyncio
import time

import pytest


def _spin():
    end = time.monotonic() + {SPIN}
    while time.monotonic() < end:
        pass


@pytest.mark.parametrize("case", range({CASES}))
def test_unit_spins(case):
    _spin()


async def test_async_unit_spins():
    _spin()


@pytest.mark.parametrize("case", range({CASES}))
async def test_async_unit_yields(case):
    end = time.monotonic() + {SPIN}
    while time.monotonic() < end:
        await asyncio.sleep(0)


@pytest.mark.integration
def test_integration_spins():
    _spin()
"""

UNIT_TESTS = sorted(
    [f"test_unit_spins[{case}]" for case in range(CASES)]
    + ["test_async_unit_spins"]
    + [f"test_async_unit_yields[{case}]" for case in range(CASES)]
)

NOTE = re.compile(
    rf"test_spinning\.py::([\w\[\]]+) has run for over {re.escape(f'{SECONDS:g}')} s"
    r".*\n(.*)"  # and the line after it
)


def _timeout(seconds: float) -> str:
    """The header of faulthandler's dump after a timeout of seconds."""
    return f"Timeout ({datetime.timedelta(seconds=seconds)})!"


def _run(directory: Path, *options: str) -> subprocess.CompletedProcess[str]:
    (directory / "pytest.ini").write_text(
        "[pytest]\nasyncio_mode = auto\n"
        "asyncio_default_fixture_loop_scope = function\nmarkers = integration\n"
    )
    (directory / "conftest.py").write_text(CONFTEST)
    (directory / "test_spinning.py").write_text(SPINNING)
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *options],
        cwd=directory,
        env={"PYTHONPATH": str(TESTS)},  # none of the run's PYTEST_ADDOPTS
        capture_output=True,
        text=True,
        timeout=60,  # a dump that never ends hangs the child
    )
    assert run.returncode == 0, run.stdout + run.stderr
    return run


def test_a_unit_test_past_the_deadline_names_itself_and_dumps_its_stack(tmp_path):
    stderr = _run(tmp_path).stderr
    notes = NOTE.findall(stderr)
    # One line for each unit test, none for the integration test, and each
    # line followed by its own dump, not inside it.
    assert sorted(name for name, _ in notes) == UNIT_TESTS, stderr
    assert all(after.startswith("Timeout (") for _, after in notes), stderr
    assert stderr.count(_timeout(SECONDS + DUMP_DELAY)) == len(UNIT_TESTS), stderr
    # The test's own frame is in its dump (an async test that yields is
    # dumped in the event loop's frames, on the same thread), and no thread
    # left while the watchdog dumped it. (The main thread runs on during its
    # dump, so a frame of it may read as "<invalid frame>": faulthandler's
    # own race, harmless.)
    assert re.search(r"line \d+ in test_unit_spins\n", stderr), stderr
    assert re.search(r"line \d+ in test_async_unit_spins\n", stderr), stderr
    assert "test_integration_spins" not in stderr
    assert "<freed thread state>" not in stderr


def test_pytests_own_faulthandler_timeout_takes_over(tmp_path):
    """A run that sets faulthandler_timeout gets pytest's dump for every
    test, the integration test too, and nothing from the guard."""
    stderr = _run(
        tmp_path,
        "-o",
        f"faulthandler_timeout={SECONDS}",
        "test_spinning.py::test_unit_spins[0]",
        "test_spinning.py::test_integration_spins",
    ).stderr
    assert NOTE.findall(stderr) == []
    assert stderr.count(_timeout(SECONDS)) == 2, stderr
    assert re.search(r"line \d+ in test_integration_spins\n", stderr), stderr
