"""Shared test setup.

Unit tests never use the real OpenProject client: a guard client is installed
for the whole run (see _NoNetworkClient), so a test that forgets to fake the
client fails loudly instead of possibly reaching a server configured in .env.
No credentials or environment variables are needed to import the server.
Unit tests never read a developer's ./.env either: each runs in its own empty
directory (_no_dot_env), the ``mcp`` entry point is built in one, and the
servers ``mcp_session`` builds read their settings from the environment only.

Integration tests (marked ``integration``) use the ``openproject_target``
fixture, which needs one of:

- ``OPENPROJECT_DOCKER=1``: a disposable OpenProject container
  (tests/openproject_container.py). Optional: ``OPENPROJECT_DOCKER_IMAGE``,
  ``OPENPROJECT_DOCKER_KEEP=1`` to keep and reuse the container between runs.
- ``OPENPROJECT_SMOKE=1`` + ``OPENPROJECT_TEST_PROJECT_ID`` (+ optional
  ``OPENPROJECT_TEST_TYPE_ID``) and real credentials: a live instance.

Without either they are skipped, so the default run stays network-free.

Tests call tools through the MCP protocol: ``tool_text`` (unit tests, a fake
OpenProject client) and ``op_tool`` (integration tests, the target's real
client) return the text a client sees and raise a ToolError for an error
result; ``mcp_session`` and ``call_tool`` give the whole session or result.
Each opens an in-memory MCP client on a new op-mcp server that has the given
OpenProject client. The client negotiates the protocol era the run selects,
``--mcp-era auto|legacy`` (or ``OP_MCP_TEST_ERA``; default ``auto``), and
the fixtures check it got that era. CI runs the unit tests in both (#276).

A unit test (not marked ``integration``) that runs longer than 120 s writes
its name to stderr, then every thread's stack (tests/hang_guard.py, #443).
"""

import contextlib
import inspect
import logging
import os
import tempfile
import types
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Any

import aiohttp
import aioresponses.core
import fastmcp
import pytest
from fastmcp import Client
from fastmcp.client.client import CallToolResult
from fastmcp.exceptions import ToolError
from mcp.types import TextContent

import openproject_mcp.server as server
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.settings import ServerSettings, load_settings

# A unit test that hangs names itself and dumps every thread's stack (#443);
# --docs-only runs only the tests that read docs and the site (#542);
# --shard K/N runs one of N parts of the live tests (#584).
pytest_plugins = ["hang_guard", "docs_only", "shards"]


@pytest.fixture(autouse=True)
def _root_log_level_restored():
    """op-mcp sets the root log level from LOG_LEVEL where it reads its
    settings (cli.main, the entry point): put it back after each test."""
    root = logging.getLogger()
    level = root.level
    yield
    root.setLevel(level)


def _patch_aioresponses_for_aiohttp_3_14() -> None:
    """Let aioresponses 0.7.9 build responses on aiohttp 3.14 (#229).

    aiohttp 3.14 added a required keyword argument, ``stream_writer``, to
    ``ClientResponse.__init__``. aioresponses 0.7.9, the newest release, doesn't
    pass it, so every mocked request fails with a TypeError. A fresh
    ``uvx op-mcp`` install gets aiohttp 3.14, so the tests must run on it.

    Only when aiohttp requires the argument, aioresponses gets a ClientResponse
    subclass that supplies it. aioresponses builds its responses as already
    sent (``writer=None``), and then aiohttp only reads
    ``stream_writer.output_size``. On aiohttp 3.13 and older nothing changes.

    TODO(#229): remove this once an aioresponses release supports aiohttp 3.14
    (then require that release in pyproject.toml's dev extra).
    """
    parameter = inspect.signature(aiohttp.ClientResponse.__init__).parameters.get(
        "stream_writer"
    )
    if parameter is None or parameter.default is not inspect.Parameter.empty:
        return

    class _ClientResponse(aiohttp.ClientResponse):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("stream_writer", types.SimpleNamespace(output_size=0))
            super().__init__(*args, **kwargs)

    aioresponses.core.ClientResponse = _ClientResponse


_patch_aioresponses_for_aiohttp_3_14()


class _NoNetworkClient:
    """Stands in for the real client during unit tests; any use is a test bug."""

    async def aclose(self):
        pass

    def __getattr__(self, name):
        raise RuntimeError(
            f"a unit test used the real OpenProject client (.{name}); pass a fake "
            "to the tool_text, call_tool or mcp_session fixture "
            "(tests/conftest.py), or use openproject_target and op_tool"
        )


server.set_client(_NoNetworkClient())

# The entry point `server.mcp`, which test modules import at collection, built
# now in an empty directory: built on first use, it reads ./.env, and a
# developer's .env must not configure it, or stop the run with a value op-mcp
# refuses (#279).
with tempfile.TemporaryDirectory() as _empty, contextlib.chdir(_empty):
    server.mcp  # noqa: B018


@pytest.fixture(autouse=True)
def _no_dot_env(request, monkeypatch):
    """Each unit test runs in its own empty directory (its tmp_path), so op-mcp
    never reads a developer's ./.env there; a test of .env writes one in it
    (#279). Integration tests keep the directory: a live run may take its
    credentials from ./.env."""
    if request.node.get_closest_marker("integration") is None:
        monkeypatch.chdir(request.getfixturevalue("tmp_path"))


# The camelCase aliases fastmcp still adds to the mcp types (``inputSchema``
# beside ``input_schema``) are off for the whole run, as in CI
# (FASTMCP_MCP_CAMELCASE_COMPAT=false): code that reads them fails here, not
# when fastmcp removes them. Set here, so a developer's .env can't turn them
# back on (#276).
fastmcp.settings.mcp_camelcase_compat = False


# --- MCP sessions -----------------------------------------------------------------

McpSession = Callable[..., AbstractAsyncContextManager[Client]]
CallTool = Callable[..., Awaitable[CallToolResult]]
ToolText = Callable[..., Awaitable[str]]

# The protocol version each client mode must negotiate with op-mcp: "auto"
# the current era (server/discover, no initialize handshake), "legacy" the
# initialize handshake of the newest revision before it.
ERAS = {"auto": "2026-07-28", "legacy": "2025-11-25"}


def assert_era(client: Client, era: str) -> None:
    """``client`` negotiated ``era``. "auto" falls back to the initialize
    handshake when server/discover fails, so it is checked too: a session in
    the current era has no InitializeResult."""
    assert client.protocol_version == ERAS[era], (
        f"{era} mode negotiated {client.protocol_version}, not {ERAS[era]}"
    )
    assert (client.initialize_result is None) == (era == "auto"), (
        f"{era} mode: initialize_result is {client.initialize_result!r}"
    )


@pytest.fixture
def mcp_era(request) -> str:
    """The protocol era the in-memory client negotiates: the run's
    ``--mcp-era`` (``OP_MCP_TEST_ERA``), "auto" by default. A test that must
    run in a given era parametrises it: ``@pytest.mark.parametrize("mcp_era",
    ["legacy"])``."""
    return str(request.config.getoption("--mcp-era"))


@pytest.fixture
def mcp_session(mcp_era) -> McpSession:
    """Open an in-memory MCP session on a new op-mcp server:

        async with mcp_session(fake) as client:
            result = await client.call_tool("get_work_package", {...})

    ``fake`` stands in for the OpenProject client (default: the guard, which
    fails the test if a tool uses it). ``mask_error_details`` sets the
    server's FastMCP option for the session. The session is in ``mcp_era``,
    checked on connect.
    """

    @asynccontextmanager
    async def session(
        openproject: Any = None, *, mask_error_details: bool = False
    ) -> AsyncIterator[Client]:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(fastmcp.settings, "mask_error_details", mask_error_details)
            # Settings from the environment only: monkeypatch.setenv/delenv
            # decide, never a developer's ./.env (#279).
            app = server.create_server(
                load_settings(ServerSettings, env_file=None),
                client=openproject if openproject is not None else _NoNetworkClient(),
            )
        async with Client(app, mode=mcp_era) as client:
            assert_era(client, mcp_era)
            yield client

    return session


@pytest.fixture
def call_tool(mcp_session) -> CallTool:
    """Call one tool over MCP in a fresh session and return the result, an
    error result included (``raise_on_error=False``):

        result = await call_tool("get_work_package", {"work_package_id": 1}, fake)
    """

    async def call(
        name: str,
        arguments: dict[str, Any] | None = None,
        openproject: Any = None,
        **options: Any,
    ) -> CallToolResult:
        async with mcp_session(openproject, **options) as client:
            return await client.call_tool(name, arguments or {}, raise_on_error=False)

    return call


def text_of(result: CallToolResult) -> str:
    """The text of ``result``'s text blocks, as a client shows it. An error
    result raises ``ToolError`` with that text: the message a direct call of
    the tool raised, its category first ("Not found: ...")."""
    text = "\n".join(
        block.text for block in result.content if isinstance(block, TextContent)
    )
    if result.is_error:
        raise ToolError(text)
    return text


@pytest.fixture
def tool_text(mcp_session) -> ToolText:
    """Call one tool over MCP, with ``fake`` as the server's OpenProject
    client, and return its text; an error result raises ``ToolError``:

        text = await tool_text("list_versions", fake, project_id=1)
        with pytest.raises(ToolError, match=r"^Not found: "):
            await tool_text("list_versions", fake, project_id=1)

    The arguments are the tool's, as keywords; they go through its input
    schema, as a client's do. Without ``fake`` the tools get the guard, which
    fails the test if one uses it. The session is in the run's era (as
    ``mcp_session``). For the structured content or the whole result, use
    ``call_tool``.
    """

    async def call(name: str, openproject: Any = None, /, **arguments: Any) -> str:
        async with mcp_session(openproject) as client:
            result = await client.call_tool(name, arguments, raise_on_error=False)
        return text_of(result)

    return call


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """A failed test with an op-mcp process (tests/mcp_servers.py) among its
    fixture values, or a value with ``server_log()``, gets that server's log
    in its report. A server that isn't one (a local variable, or a fixture
    whose setup failed) is covered by ``mcp_servers.session`` instead."""
    report = yield
    if report.failed:
        logs = {}
        for value in getattr(item, "funcargs", {}).values():
            server_log = getattr(value, "server_log", None)
            if callable(server_log):
                logs.setdefault(server_log(), None)
        for log in logs:
            report.sections.append(("op-mcp server log", log))
    return report


DOCKER = os.getenv("OPENPROJECT_DOCKER") == "1"
LIVE = os.getenv("OPENPROJECT_SMOKE") == "1" and bool(
    os.getenv("OPENPROJECT_TEST_PROJECT_ID")
)


def pytest_addoption(parser):
    parser.addoption(
        "--mcp-era",
        choices=sorted(ERAS),
        default=os.getenv("OP_MCP_TEST_ERA", "auto"),
        help="the protocol era of the in-memory MCP client: auto (2026-07-28, "
        "the default) or legacy (2025-11-25); also OP_MCP_TEST_ERA",
    )
    parser.addoption(
        "--parity-leaves",
        choices=("pattern", "every"),
        default="pattern",
        help="what the parity check (tests/test_parity.py, ADR 0006) changes in "
        "each recorded response: one leaf per path pattern (pattern, the "
        "default, as on a pull request) or every leaf (every, as nightly)",
    )


def pytest_report_header(config):
    era = config.getoption("--mcp-era")
    return f"MCP client era: {era} ({ERAS.get(era, '?')})"


def pytest_configure(config):
    # argparse checks the choices of a value given on the command line, not
    # of a default taken from the environment.
    era = config.getoption("--mcp-era")
    if era not in ERAS:
        raise pytest.UsageError(
            f"OP_MCP_TEST_ERA={era!r}: expected one of {', '.join(sorted(ERAS))}"
        )
    config.addinivalue_line(
        "markers",
        "integration: needs a real OpenProject (OPENPROJECT_DOCKER=1 or OPENPROJECT_SMOKE=1)",
    )


@dataclass
class OpenProjectTarget:
    """Where an integration test may create and delete things."""

    project_id: int
    type_id: int
    source: str  # "docker" or "live"
    client: OpenProjectClient  # the real client: op_tool's, and for setup
    core_version: str | None = None


@pytest.fixture(scope="session")
def openproject_instance(request):
    """A disposable OpenProject container for the session (OPENPROJECT_DOCKER=1), else None."""
    if not DOCKER:
        yield None
        return
    import openproject_container as oc

    reporter = request.config.pluginmanager.get_plugin("terminalreporter")

    def progress(message: str) -> None:
        if reporter:
            reporter.write_line(f"[openproject] {message}")

    instance = oc.start(progress=progress)
    try:
        yield instance
    finally:
        instance.cleanup()
        oc.stop(instance)


@pytest.fixture(scope="session")
def openproject_scratch(openproject_instance):
    """(project_id, type_id) of a scratch project in the container, created once."""
    if openproject_instance is None:
        return None
    project = openproject_instance.create_scratch_project()
    return project["id"], openproject_instance.type_id(project["id"])


@pytest.fixture
async def openproject_target(openproject_instance, openproject_scratch, monkeypatch):
    """Point the server's client at a real OpenProject and return a scratch target."""
    if openproject_instance is not None:
        client = OpenProjectClient(
            openproject_instance.url, openproject_instance.api_key
        )
        monkeypatch.setattr(server, "_client", client)
        project_id, type_id = openproject_scratch
        yield OpenProjectTarget(
            project_id, type_id, "docker", client, openproject_instance.core_version
        )
        await client.aclose()
        return
    if LIVE:
        client = server.create_client()  # real settings: environment / .env
        monkeypatch.setattr(server, "_client", client)
        yield OpenProjectTarget(
            int(os.environ["OPENPROJECT_TEST_PROJECT_ID"]),
            int(os.getenv("OPENPROJECT_TEST_TYPE_ID", "1")),
            "live",
            client,
        )
        await client.aclose()
        return
    pytest.skip(
        "integration test: set OPENPROJECT_DOCKER=1 (disposable container) or "
        "OPENPROJECT_SMOKE=1 + OPENPROJECT_TEST_PROJECT_ID and real credentials"
    )


@pytest.fixture
def op_tool(openproject_target, tool_text) -> ToolText:
    """``tool_text`` for integration tests: the server's client is the real
    one ``openproject_target`` connects to, unless another is given (a
    client with another user's key, say):

        text = await op_tool("list_versions", project_id=target.project_id)
        text = await op_tool("delete_work_package", as_user, work_package_id=7)

    The server doesn't close the client: ``openproject_target`` does, after
    the test.
    """

    async def call(name: str, openproject: Any = None, /, **arguments: Any) -> str:
        client = openproject if openproject is not None else openproject_target.client
        return await tool_text(name, client, **arguments)

    return call
