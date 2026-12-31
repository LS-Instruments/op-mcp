"""The lock the test harness and the agent evals share (#507)."""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import file_lock
import pytest


@pytest.fixture
def path(tmp_path):
    return tmp_path / "x.lock"


def _open(path):
    return os.open(path, os.O_RDWR | os.O_CREAT, 0o600)


def test_one_holder_at_a_time(path):
    first, second = _open(path), _open(path)
    assert file_lock.try_lock(first)
    assert not file_lock.try_lock(second)
    os.close(first)  # releases it
    assert file_lock.try_lock(second)
    os.close(second)


def test_lock_waits_for_the_holder(path):
    first, second = _open(path), _open(path)
    file_lock.lock(first)
    waiter = threading.Thread(target=file_lock.lock, args=(second,), daemon=True)
    waiter.start()
    time.sleep(0.2)
    assert waiter.is_alive()
    os.close(first)
    waiter.join(timeout=10)
    assert not waiter.is_alive()
    os.close(second)


def test_another_process_is_kept_out_until_the_holder_dies(path):
    code = (
        "import os, sys, time, file_lock\n"
        "file_lock.lock(os.open(sys.argv[1], os.O_RDWR | os.O_CREAT))\n"
        "print('locked', flush=True)\n"
        "time.sleep(60)\n"
    )
    holder = subprocess.Popen(
        [sys.executable, "-c", code, str(path)],
        cwd=Path(file_lock.__file__).parent,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        assert holder.stdout.readline() == "locked\n"
        mine = _open(path)
        assert not file_lock.try_lock(mine)
        path.read_bytes()  # the lock keeps nobody from reading
    finally:
        holder.kill()
        holder.communicate()
    file_lock.lock(mine)
    os.close(mine)
