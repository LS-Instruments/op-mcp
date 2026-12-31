"""An exclusive lock on an open file, on every system (#507).

``flock`` on macOS and Linux, a byte range lock on Windows, which has no
``fcntl``. Both belong to the open file and end when it is closed, also when
the process dies. The locked byte is far past the end of the file, because
Windows refuses other processes reading a locked one.
"""

import os
import sys
import time

if sys.platform == "win32":
    import msvcrt

    _BYTE = 1 << 30
    _POLL = 0.05  # seconds

    def try_lock(fd: int) -> bool:
        """Take the lock if nobody holds it; whether it was taken."""
        position = os.lseek(fd, 0, os.SEEK_CUR)
        os.lseek(fd, _BYTE, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except PermissionError:
            return False
        finally:
            os.lseek(fd, position, os.SEEK_SET)
        return True

    def lock(fd: int) -> None:
        """Take the lock, waiting for whoever holds it."""
        while not try_lock(fd):
            time.sleep(_POLL)

else:
    import fcntl

    def try_lock(fd: int) -> bool:
        """Take the lock if nobody holds it; whether it was taken."""
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True

    def lock(fd: int) -> None:
        """Take the lock, waiting for whoever holds it."""
        fcntl.flock(fd, fcntl.LOCK_EX)
