"""op-mcp as a real process, for tests that go over a real transport (#276).

- ``server_env``: the environment of the child: only what it needs (``PATH``,
  ``SYSTEMROOT`` on Windows, ``COVERAGE_*``), the package on ``PYTHONPATH``
  and the OpenProject settings given. (No FastMCP banner to turn off: op-mcp
  shows none, #520.) Nothing from the developer's own environment or
  ``.env`` leaks in: the child also runs in an empty directory.
- ``StdioServer``: ``python -m openproject_mcp`` (what ``op-mcp`` runs),
  started by the client over the stdio transport, stderr to a file.
- ``HttpServer``: ``python -m openproject_mcp --transport http`` on
  127.0.0.1 and a free port, stderr to a file. Started when entered: ready
  once ``GET /health`` answers, within a deadline; stopped with terminate,
  then kill if it hasn't exited after 10 s.
- ``connect``: a ``fastmcp.Client`` with timeouts, so a server that hangs
  fails the test instead of the run.
- ``session``: ``connect``, entered, for a given server: an exception raised
  while it opens, runs or closes carries that server's log as a note.

Both server classes have ``server_log()``, the child's stderr. It reaches a
failure's report in two ways: ``session`` adds it to the exception (a server
that dies on startup, held in a local variable or by a fixture whose setup
fails), and tests/conftest.py adds it to the report of a failed test that has
a fixture with ``server_log()`` among its arguments.
"""

import http.client
import os
import re
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

from fastmcp import Client
from fastmcp.client.transports import StdioTransport, StreamableHttpTransport

ROOT = Path(__file__).resolve().parent.parent

# A request, and the start of a session (which, over stdio, includes starting
# the process). Generous for a slow CI runner; they only bound a hang.
CALL_TIMEOUT = timedelta(seconds=20)
INIT_TIMEOUT = timedelta(seconds=30)
STARTUP_DEADLINE = 30.0  # seconds for the HTTP server to answer /health
STOP_TIMEOUT = 10.0
BIND_ATTEMPTS = 3

# The system's words, or Windows' error number (its words are translated).
PORT_TAKEN = re.compile(r"address already in use|\b10048\b", re.IGNORECASE)
_KEPT = ("PATH", "SYSTEMROOT")


def server_env(
    openproject_url: str, openproject_key: str, **extra: str
) -> dict[str, str]:
    """The child's whole environment: see the module docstring. ``extra``
    adds variables (e.g. ``MCP_API_KEYS``)."""
    kept = {
        name: value
        for name, value in os.environ.items()
        if name in _KEPT or name.startswith("COVERAGE_")
    }
    return {
        **kept,
        "PYTHONPATH": str(ROOT),
        "OPENPROJECT_URL": openproject_url,
        "OPENPROJECT_API_KEY": openproject_key,
        "LOG_LEVEL": "WARNING",
        # As in the tests and CI (tests/conftest.py).
        "FASTMCP_MCP_CAMELCASE_COMPAT": "false",
        **extra,
    }


def _empty_dir(workdir: Path) -> Path:
    """An empty directory for the child to run in: no .env to read."""
    cwd = workdir / "cwd"
    cwd.mkdir(parents=True, exist_ok=True)
    return cwd


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return "(no log)"


class StdioServer:
    """op-mcp over stdio: each ``transport()`` starts a new process, which
    lives as long as the client's session. It runs in an empty directory
    under ``workdir``; its stderr goes to ``workdir/server.log``."""

    def __init__(self, env: dict[str, str], workdir: Path) -> None:
        self.env = env
        self.cwd = _empty_dir(workdir)
        self.log = workdir / "server.log"

    def transport(self) -> StdioTransport:
        return StdioTransport(
            command=sys.executable,
            args=["-m", "openproject_mcp"],
            env=self.env,
            cwd=str(self.cwd),
            keep_alive=False,
            log_file=self.log,
        )

    def server_log(self) -> str:
        return f"stdio server stderr ({self.log}):\n{_read(self.log)}"


def _free_port() -> int:
    """A port free now. Another process may take it before the server binds
    it; HttpServer then retries on a new one."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def _healthy(port: int) -> bool:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        connection.request("GET", "/health")
        response = connection.getresponse()
        return response.status == 200 and b'"ok"' in response.read()
    except OSError:
        return False
    finally:
        connection.close()


class HttpServer:
    """op-mcp over streamable HTTP on 127.0.0.1, for a ``with`` block:

    with HttpServer(env, workdir) as server:
        client = connect(server.transport("key"), "auto")
    """

    def __init__(self, env: dict[str, str], workdir: Path) -> None:
        self.env = env
        self.cwd = _empty_dir(workdir)
        self.log = workdir / "server.log"
        self.port = 0
        self._process: subprocess.Popen[bytes] | None = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def url(self) -> str:
        """The MCP endpoint."""
        return f"{self.base_url}/mcp"

    def transport(self, key: str | None = None) -> StreamableHttpTransport:
        """A transport to the server, sending ``key`` as a bearer token."""
        return StreamableHttpTransport(self.url, auth=key)

    def server_log(self) -> str:
        return f"HTTP server stderr ({self.log}):\n{_read(self.log)}"

    def __enter__(self) -> HttpServer:
        for attempt in range(1, BIND_ATTEMPTS + 1):
            if self._start():
                return self
            log = _read(self.log)
            if attempt == BIND_ATTEMPTS or not PORT_TAKEN.search(log):
                raise RuntimeError(
                    f"op-mcp did not start over HTTP (attempt {attempt}):\n{log}"
                )
        raise AssertionError("unreachable")

    def _start(self) -> bool:
        """Start on a new free port: True once healthy, False if the process
        exited first; RuntimeError if it hangs past the deadline."""
        self.port = _free_port()
        with self.log.open("wb") as log:
            self._process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "openproject_mcp",
                    "--transport",
                    "http",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(self.port),
                ],
                env=self.env,
                cwd=self.cwd,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        deadline = time.monotonic() + STARTUP_DEADLINE
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                return False
            if _healthy(self.port):
                return True
            time.sleep(0.05)
        self.stop()
        raise RuntimeError(
            f"op-mcp did not answer /health within {STARTUP_DEADLINE:.0f} s:\n"
            f"{_read(self.log)}"
        )

    def stop(self) -> None:
        process, self._process = self._process, None
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(STOP_TIMEOUT)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(STOP_TIMEOUT)

    def __exit__(self, *exc_info: object) -> None:
        self.stop()


def connect(
    transport: StdioTransport | StreamableHttpTransport, era: str
) -> Client[Any]:
    """A client in ``era`` ("auto" or "legacy", tests/conftest.py ERAS) whose
    connect and calls time out instead of hanging."""
    return Client(transport, mode=era, timeout=CALL_TIMEOUT, init_timeout=INIT_TIMEOUT)


@asynccontextmanager
async def session(
    server: StdioServer | HttpServer,
    transport: StdioTransport | StreamableHttpTransport,
    era: str,
) -> AsyncIterator[Client[Any]]:
    """``connect(transport, era)``, entered: ``transport`` is one of
    ``server``'s. An exception raised while the session opens, while the
    ``async with`` block runs or while it closes gets ``server``'s log as a
    note, so the report shows why a server that died on startup did: the
    client only sees "Connection closed"."""
    try:
        async with connect(transport, era) as client:
            yield client
    except Exception as exc:
        exc.add_note(server.server_log())
        raise
