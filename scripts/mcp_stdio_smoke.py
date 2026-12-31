"""Start op-mcp over stdio and complete an MCP handshake (issue #207).

Used by .github/workflows/install-smoke.yml to check that a clean install
really runs, not only that ``op-mcp --version`` prints: run it with the Python
of the environment op-mcp was installed into, e.g.

    uvx --python 3.14 --from op-mcp==1.0.1 python scripts/mcp_stdio_smoke.py --expect-version 1.0.1

It starts the ``op-mcp`` command next to that Python (as an MCP client would),
or the command given after ``--`` (the Claude Desktop extension's, #203:
``... --expect-version 2.0.0 -- uv run --directory <bundle> src/op_mcp_bundle.py``),
connects (``initialize``, or the newer sessionless discovery) and sends ``tools/list``, and checks the server's name, version
and tools. No OpenProject is needed: the settings are placeholders, and
listing tools makes no API call. Only the public fastmcp client API is used,
so the script works with any op-mcp release (on Windows from 2.2.0: earlier
ones log an emoji that Windows shows as an escape).

It also sends accents, an emoji and Japanese through a tool and back, and
reads the server's start-up log (stderr): both must be UTF-8, whatever the system's
encoding is. On Windows it is another one (#616, #634).

With ``--test-connection`` (scripts/release_candidate_checks.py, #566) the
server gets this process's OPENPROJECT_URL and OPENPROJECT_API_KEY instead,
and the script also calls ``test_connection``, which must answer without an
error.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import os
import re
import shutil
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

# A read-only tool every release has had; its presence shows the tool modules loaded.
EXPECTED_TOOL = "test_connection"
TIMEOUT_SECONDS = 120
# A file no computer has: upload_attachment answers that it isn't there, with
# its name, before it asks OpenProject for anything.
NO_FILE = "Gr\u00fc\u00dfe \u2705 \u65e5\u672c.txt"
# How long to keep trying to remove the scratch directory (see scratch_directory).
CLEANUP_ATTEMPTS = 10
CLEANUP_DELAY_SECONDS = 0.5


def op_mcp_command() -> list[str]:
    """The ``op-mcp`` console script installed with this Python.

    Falls back to ``python -m openproject_mcp`` if the script isn't there (an
    unusual layout); the console script is what MCP clients run.
    """
    scripts = Path(sys.executable).parent
    for name in ("op-mcp", "op-mcp.exe"):
        candidate = scripts / name
        if candidate.is_file():
            return [str(candidate)]
    found = shutil.which("op-mcp", path=str(scripts))
    if found:
        return [found]
    return [sys.executable, "-m", "openproject_mcp"]


@contextlib.contextmanager
def scratch_directory() -> Iterator[str]:
    """An empty temporary directory, removed best-effort afterwards.

    On Windows the server's process tree (uv's ``op-mcp.exe`` trampoline and
    its ``python.exe``) can still have the directory as its working directory
    for a moment after the client has closed, and Windows refuses to remove a
    directory in use (WinError 32). So removal is retried for a few seconds and
    then given up: an empty directory left in the temp folder is harmless, a
    failed smoke test for a server that works is not.
    """
    path = tempfile.mkdtemp(prefix="op-mcp-smoke-")
    try:
        yield path
    finally:
        remove_best_effort(path)


def remove_best_effort(path: str) -> bool:
    """Remove ``path``; return False (and say so) if it is still in use."""
    last_error: OSError | None = None
    for attempt in range(CLEANUP_ATTEMPTS):
        if attempt:
            time.sleep(CLEANUP_DELAY_SECONDS)
        try:
            shutil.rmtree(path)
        except FileNotFoundError:
            return True
        except OSError as error:
            last_error = error
        else:
            return True
    print(f"note: left {path} behind ({last_error})")
    return False


def server_info(client: Client) -> Any:
    """The server's name and version, from either client API: fastmcp 4 has
    ``client.server_info`` for both protocol eras (the sessionless one has no
    initialize result); fastmcp 2 and 3, which released op-mcp versions up to
    1.1.0 bring along, only have the initialize result."""
    info = getattr(client, "server_info", None)
    return info if info is not None else client.initialize_result.serverInfo


def openproject_settings(test_connection: bool) -> dict[str, str]:
    """The server's OpenProject settings. The MCP SDK passes the server only
    these and a few basics (PATH, HOME, ...), so a developer's real settings
    don't leak in. Placeholders, unless a connection is to be tested: the
    server checks they are set, but calls nothing until a tool runs."""
    if not test_connection:
        return {
            "OPENPROJECT_URL": "https://openproject.invalid",
            "OPENPROJECT_API_KEY": "placeholder",
        }
    names = ("OPENPROJECT_URL", "OPENPROJECT_API_KEY")
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        raise SystemExit(f"--test-connection needs {' and '.join(missing)}")
    return {name: os.environ[name] for name in names}


async def check_encoding(client: Client) -> None:
    """Text that isn't ASCII reaches a tool and comes back unchanged."""
    result = await client.call_tool(
        "upload_attachment",
        {"work_package_id": 1, "file_path": NO_FILE},
        raise_on_error=False,
    )
    answer = "".join(getattr(part, "text", "") for part in result.content)
    if NO_FILE not in answer:
        raise SystemExit(
            f"text that isn't ASCII came back changed: sent {ascii(NO_FILE)}, "
            f"got {ascii(answer)}"
        )
    print("encoding of a tool's text: ok")


def readable(log: bytes) -> str:
    """The log, for a console of any encoding."""
    return log.decode("utf-8", "replace").encode("ascii", "backslashreplace").decode()


def check_log(log: bytes) -> None:
    """The server's log is UTF-8, with no character written as an escape."""
    print(f"--- the server's log\n{readable(log)}\n---")
    if not log.strip():
        raise SystemExit("the server's log is empty")
    try:
        text = log.decode("utf-8")
    except UnicodeDecodeError as error:
        raise SystemExit(f"the server's log isn't UTF-8: {error}") from None
    escaped = re.search(r"\\(u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8})", text)
    if escaped:
        raise SystemExit(f"the server's log shows {escaped[0]} for a character")
    print("encoding of the log: ok")


async def handshake(
    expect_version: str | None,
    server: list[str] | None = None,
    test_connection: bool = False,
) -> list[str]:
    command, *args = server or op_mcp_command()
    print(f"starting: {' '.join([command, *args])}")
    env = openproject_settings(test_connection)
    # An empty working directory, so no .env is picked up by accident.
    with scratch_directory() as cwd, scratch_directory() as log_directory:
        log = Path(log_directory) / "server.log"
        transport = StdioTransport(
            command=command,
            args=args,
            env=env,
            cwd=cwd,
            log_file=log,
            keep_alive=False,  # stopped before its log is read and removed
        )
        try:
            async with Client(transport, timeout=TIMEOUT_SECONDS) as client:
                info = server_info(client)
                print(f"server: {info.name} {info.version}")
                if info.name != "op-mcp":
                    raise SystemExit(f"unexpected server name {info.name!r}")
                if expect_version and info.version != expect_version:
                    raise SystemExit(
                        f"server reports version {info.version!r}, "
                        f"expected {expect_version!r}"
                    )
                tools = [tool.name for tool in await client.list_tools()]
                await check_encoding(client)
                if test_connection:
                    result = await client.call_tool(EXPECTED_TOOL, {})
                    if getattr(result, "is_error", False):
                        raise SystemExit(f"{EXPECTED_TOOL} failed: {result}")
                    print(f"{EXPECTED_TOOL}: ok")
        except BaseException:
            if log.exists():  # says why the server didn't start
                sys.stderr.write(readable(log.read_bytes()) + "\n")
            raise
        check_log(log.read_bytes())
    print(f"tools/list: {len(tools)} tools")
    if EXPECTED_TOOL not in tools:
        raise SystemExit(f"{EXPECTED_TOOL!r} is missing from tools/list")
    return tools


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--expect-version", help="fail unless the server reports this version"
    )
    parser.add_argument(
        "--test-connection",
        action="store_true",
        help="also call test_connection, with OPENPROJECT_URL and "
        "OPENPROJECT_API_KEY from this environment",
    )
    parser.add_argument(
        "server",
        nargs="*",
        help="after --: the command that starts the server (default: op-mcp "
        "next to this Python)",
    )
    options = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        # A command or path may hold what a Windows console can't show.
        sys.stdout.reconfigure(errors="backslashreplace")
    print(f"python: {sys.version.split()[0]} ({sys.executable})")
    asyncio.run(
        asyncio.wait_for(
            handshake(options.expect_version, options.server, options.test_connection),
            TIMEOUT_SECONDS,
        )
    )
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
