"""What a child process needs from this computer when a test gives it an
environment of its own (#507): on Windows, Python can't load its networking
without SYSTEMROOT (WinError 10106). Empty on macOS and Linux."""

import os
import sys

import pytest

SYSTEM_ENV = {
    name: os.environ[name]
    for name in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP", "USERPROFILE")
    if name in os.environ and os.name == "nt"
}


def posix_only(why: str) -> None:
    """Skip the running test on Windows, which has no `why` (#507)."""
    if sys.platform == "win32":
        pytest.skip(f"Windows has no {why}")
