"""tests/hang_guard.py: a unit test that hangs names itself (#443).

Each check runs pytest on a few tests that spin past a short deadline, in a
child process with the guard loaded and HANG_SECONDS lowered, and reads the
child's stderr: the guard writes there, past the capture of the tests' own
output.
"""

import re
import subprocess
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SECONDS = 0.2  # the lowered deadline; each test spins three times as long

CONFTEST = f"""
import hang_guard

hang_guard.HANG_SECONDS = {SECONDS}
pytest_plugins = ["hang_guard"]
"""

SPINNING = f"""
import time

import pytest


def _spin():
    end = time.monotonic() + {3 * SECONDS}
    while time.monotonic() < end:
        pass


def test_unit_spins():
    _spin()


async def test_async_unit_spins():
    _spin()


@pytest.mark.integration
def test_integration_spins():
    _spin()
"""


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
        timeout=60,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    return run


def _named(stderr: str) -> list[str]:
    """The tests the guard's lines name."""
    return re.findall(r"test_spinning\.py::(\w+) has run for over 0\.2 s", stderr)


def test_a_unit_test_past_the_deadline_names_itself_and_dumps_its_stack(tmp_path):
    stderr = _run(tmp_path).stderr
    assert sorted(_named(stderr)) == ["test_async_unit_spins", "test_unit_spins"]
    # faulthandler's dump: once for each unit test, none for the integration
    # test, and the test's own frame in it (the async test's coroutine runs
    # in the event loop's frames, on the same thread).
    assert stderr.count("Timeout (0:00:00.200000)!") == 2, stderr
    assert re.search(r"line \d+ in test_unit_spins\n", stderr), stderr
    assert re.search(r"line \d+ in test_async_unit_spins\n", stderr), stderr
    assert "test_integration_spins" not in stderr


def test_pytests_own_faulthandler_timeout_takes_over(tmp_path):
    """A run that sets faulthandler_timeout gets pytest's dump for every
    test, the integration test too, and nothing from the guard."""
    stderr = _run(tmp_path, "-o", f"faulthandler_timeout={SECONDS}").stderr
    assert _named(stderr) == []
    assert stderr.count("Timeout (0:00:00.200000)!") == 3, stderr
    assert re.search(r"line \d+ in test_integration_spins\n", stderr), stderr
