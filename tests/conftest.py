"""Shared test setup.

Unit tests never use the real OpenProject client: a guard client is installed
for the whole run (see _NoNetworkClient), so a test that forgets to fake the
client fails loudly instead of possibly reaching a server configured in .env.
No credentials or environment variables are needed to import the server.

Integration tests (marked ``integration``) use the ``openproject_target``
fixture, which needs one of:

- ``OPENPROJECT_DOCKER=1``: a disposable OpenProject container
  (tests/openproject_container.py). Optional: ``OPENPROJECT_DOCKER_IMAGE``,
  ``OPENPROJECT_DOCKER_KEEP=1`` to keep and reuse the container between runs.
- ``OPENPROJECT_SMOKE=1`` + ``OPENPROJECT_TEST_PROJECT_ID`` (+ optional
  ``OPENPROJECT_TEST_TYPE_ID``) and real credentials: a live instance.

Without either they are skipped, so the default run stays network-free.

Tests that go through the MCP protocol use ``mcp_session`` or ``call_tool``
(below): an in-memory MCP client on op-mcp's server, with a fake OpenProject
client behind it. The client negotiates the protocol era the run selects,
``--mcp-era auto|legacy`` (or ``OP_MCP_TEST_ERA``; default ``auto``), and
the fixtures check it got that era. CI runs the unit tests in both (#276).
"""

import inspect
import os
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

import openproject_mcp.server as server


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
            "to the mcp_session or call_tool fixture (tests/conftest.py), "
            "monkeypatch the tool module's get_client, or use openproject_target"
        )


server.set_client(_NoNetworkClient())

# The camelCase aliases fastmcp still adds to the mcp types (``inputSchema``
# beside ``input_schema``) are off for the whole run, as in CI
# (FASTMCP_MCP_CAMELCASE_COMPAT=false): code that reads them fails here, not
# when fastmcp removes them. Set here, so a developer's .env can't turn them
# back on (#276).
fastmcp.settings.mcp_camelcase_compat = False


# --- MCP sessions -----------------------------------------------------------------

McpSession = Callable[..., AbstractAsyncContextManager[Client]]
CallTool = Callable[..., Awaitable[CallToolResult]]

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
            app = server.create_server(
                client=openproject if openproject is not None else _NoNetworkClient()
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
        from openproject_mcp.client import OpenProjectClient

        client = OpenProjectClient(
            openproject_instance.url, openproject_instance.api_key
        )
        monkeypatch.setattr(server, "_client", client)
        project_id, type_id = openproject_scratch
        yield OpenProjectTarget(
            project_id, type_id, "docker", openproject_instance.core_version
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
        )
        await client.aclose()
        return
    pytest.skip(
        "integration test: set OPENPROJECT_DOCKER=1 (disposable container) or "
        "OPENPROJECT_SMOKE=1 + OPENPROJECT_TEST_PROJECT_ID and real credentials"
    )
