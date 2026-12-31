"""Every failure category over a real transport, in the run's era (#276).

tests/test_error_matrix.py checks each category in memory. Here op-mcp runs
as a real process, as MCP clients start it: ``python -m openproject_mcp`` over
stdio, and ``--transport http`` on 127.0.0.1 with client keys
(tests/mcp_servers.py). Behind it is a fake OpenProject on 127.0.0.1
(tests/fake_openproject.py) that answers each failure: nothing leaves
loopback. One server per transport serves the whole module, through one
client session in the era the run selects (``--mcp-era``); CI runs both.

Each case checks what a client receives: an error result (``isError``),
exactly one text content whose first line starts with the category (the
contract; the explanation after it is not), and no structured content. The
internal fault is an AttributeError (a 200 the tool can't format): "Internal
error" before and after #275, which turns a stray ValueError from "Invalid
input" into "Internal error".

Over HTTP only: a request without a valid client key is refused with 401 and
a ``WWW-Authenticate: Bearer`` challenge, and one with a key from
``MCP_API_KEYS`` goes through. Over both, the fake OpenProject gets the
OpenProject key the server is configured with.
"""

import asyncio
import base64
import http.client
import json
import socket
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from typing import Any

import mcp_servers
import pytest
import pytest_asyncio
from conftest import ERAS, assert_era
from fake_openproject import (
    ATTACHMENT_ID,
    DROPPED,
    MALFORMED,
    WORK_PACKAGE,
    FakeOpenProject,
)
from fastmcp import Client
from mcp.shared.exceptions import MCPError
from mcp.types import TextContent
from mcp_servers import HttpServer, StdioServer, connect, server_env, session

from openproject_mcp import tool_errors as te
from openproject_mcp.tools.attachments import MAX_CONTENT_BYTES

# The async tests run in the module's event loop, the one the module's client
# sessions live in.
on_module_loop = pytest.mark.asyncio(loop_scope="module")

CLIENT_KEY = "wire-test-client-key"
# A different OpenProject key per transport, to tell their requests apart.
OPENPROJECT_KEYS = {"stdio": "op-key-for-stdio", "http": "op-key-for-http"}
TRANSPORTS = list(OPENPROJECT_KEYS)
CALL_DEADLINE = 30  # seconds, around one call (the client's own timeout is shorter)


def _wp(wp_id: Any) -> tuple[str, dict[str, Any]]:
    return "get_work_package", {"work_package_id": wp_id}


# (case id, tool, arguments, category); a work package's ID picks the fake's
# answer (tests/fake_openproject.py).
CASES = [
    ("schema-wrong-type", *_wp("x"), te.INVALID_INPUT),
    ("schema-out-of-range", *_wp(0), te.INVALID_INPUT),
    (
        "schema-unknown-parameter",
        "get_work_package",
        {"work_package_id": 1, "zz_unknown": 1},
        te.INVALID_INPUT,
    ),
    ("openproject-400", *_wp(400), te.INVALID_INPUT),
    ("openproject-422", *_wp(422), te.INVALID_INPUT),
    ("openproject-404", *_wp(404), te.NOT_FOUND),
    ("openproject-401", *_wp(401), te.ACCESS_DENIED),
    ("openproject-403", *_wp(403), te.ACCESS_DENIED),
    ("openproject-409", *_wp(409), te.CONFLICT),
    # The fake's root reports 16.6.0; sprints need 17.3.
    ("sprints-on-16", "list_sprints", {}, te.UNAVAILABLE),
    ("dropped-connection", *_wp(DROPPED), te.CONNECTION_FAILED),
    ("openproject-500", *_wp(500), te.SERVER_ERROR),
    ("openproject-418", *_wp(418), te.OPENPROJECT_ERROR),
    # An AttributeError in the tool: "Internal error" with and without #275
    # (see the module docstring).
    ("malformed-200", *_wp(MALFORMED), te.INTERNAL_ERROR),
]


def test_every_category_is_covered():
    assert {case[-1] for case in CASES} == set(te.CATEGORIES)


@pytest.fixture(scope="module")
def era(request) -> str:
    return str(request.config.getoption("--mcp-era"))


@pytest.fixture(scope="module")
def openproject() -> Iterator[FakeOpenProject]:
    with FakeOpenProject(core_version="16.6.0") as fake:
        yield fake


@pytest.fixture(scope="module")
def stdio_server(openproject, tmp_path_factory) -> StdioServer:
    env = server_env(openproject.url, OPENPROJECT_KEYS["stdio"])
    return StdioServer(env, tmp_path_factory.mktemp("stdio"))


@pytest.fixture(scope="module")
def http_server(openproject, tmp_path_factory) -> Iterator[HttpServer]:
    env = server_env(
        openproject.url, OPENPROJECT_KEYS["http"], MCP_API_KEYS=f"{CLIENT_KEY}:Tester"
    )
    with HttpServer(env, tmp_path_factory.mktemp("http")) as server:
        yield server


@dataclass
class Wire:
    """A client session over a transport, and the server behind it."""

    transport: str
    client: Client
    server: StdioServer | HttpServer

    def server_log(self) -> str:
        """Added to the report of a failed test (tests/conftest.py)."""
        return self.server.server_log()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def wire(request, era) -> AsyncIterator[Wire]:
    """One session per transport (the parameter) for the module, in the
    run's era. Only that transport's server is started for it."""
    server = request.getfixturevalue(f"{request.param}_server")
    if request.param == "stdio":
        transport = server.transport()
    else:
        transport = server.transport(CLIENT_KEY)
    async with session(server, transport, era) as client:
        assert_era(client, era)
        yield Wire(request.param, client, server)


@pytest.fixture
def client(wire) -> Client:
    return wire.client


# Runs the test once per transport.
per_transport = pytest.mark.parametrize("wire", TRANSPORTS, indirect=True)


async def _call(client: Client, tool: str, arguments: dict[str, Any]):
    async with asyncio.timeout(CALL_DEADLINE):
        return await client.call_tool(tool, arguments, raise_on_error=False)


def _error_text(result) -> str:
    """The text of an error result, checked to be exactly one TextContent."""
    assert result.is_error, result
    assert len(result.content) == 1, result.content
    content = result.content[0]
    assert isinstance(content, TextContent), content
    # As op-mcp answers an error today: text only. If structured output
    # (#277) adds structuredContent to errors, change this on purpose.
    assert result.structured_content is None, result.structured_content
    return content.text


@on_module_loop
@per_transport
@pytest.mark.parametrize(
    ("tool", "arguments", "category"),
    [pytest.param(*case[1:], id=case[0]) for case in CASES],
)
async def test_each_category_reaches_the_client(client, tool, arguments, category):
    text = _error_text(await _call(client, tool, arguments))
    assert text.startswith(f"{category}: "), text


@on_module_loop
@per_transport
async def test_an_unknown_tool_is_an_error_result(client):
    """Pinned as fastmcp answers it (see tests/test_error_matrix.py): an
    error result, not the JSON-RPC error -32602 the MCP specification lists
    for an unknown tool; the maintainers chose to keep it (#276)."""
    text = _error_text(await _call(client, "no_such_tool", {}))
    assert text == "Unknown tool: 'no_such_tool'"


@on_module_loop
@per_transport
async def test_the_configured_openproject_key_reaches_openproject(wire, openproject):
    """A call that succeeds, and the request OpenProject got for it carries
    the server's OpenProject key (Basic auth, user "apikey")."""
    seen = len(openproject.requests)
    result = await _call(wire.client, *_wp(WORK_PACKAGE["id"]))
    assert not result.is_error, result.content
    assert f"Work Package #{WORK_PACKAGE['id']}" in result.content[0].text
    credentials = f"apikey:{OPENPROJECT_KEYS[wire.transport]}".encode()
    expected = f"Basic {base64.b64encode(credentials).decode()}"
    path = f"/api/v3/work_packages/{WORK_PACKAGE['id']}"
    assert [r for r in openproject.requests[seen:] if r[1] == path] == [
        ("GET", path, expected)
    ]


@on_module_loop
@per_transport
async def test_a_local_file_path_depends_on_the_transport(wire, tmp_path):
    """The one category that depends on the transport (local_files.py): over
    stdio a missing file is "Not found"; over HTTP, without OP_MCP_FILES_DIR,
    any local path is refused before the file is looked at."""
    missing = tmp_path / "missing.txt"
    arguments = {"work_package_id": WORK_PACKAGE["id"], "file_path": str(missing)}
    text = _error_text(await _call(wire.client, "upload_attachment", arguments))
    category = te.NOT_FOUND if wire.transport == "stdio" else te.ACCESS_DENIED
    assert text.startswith(f"{category}: "), text


@on_module_loop
@per_transport
async def test_a_files_content_travels_over_either_transport(wire):
    """A file sent and fetched by its content (#297), at the cap: over HTTP it
    works without OP_MCP_FILES_DIR, where any path is refused (above)."""
    content = bytes(range(256)) * (MAX_CONTENT_BYTES // 256)
    encoded = base64.b64encode(content).decode()
    arguments = {
        "work_package_id": WORK_PACKAGE["id"],
        "file_name": "sent.bin",
        "content_base64": encoded,
    }
    uploaded = await _call(wire.client, "upload_attachment", arguments)
    assert not uploaded.is_error, uploaded.content
    assert uploaded.structured_content["size_bytes"] == len(content)
    arguments = {"attachment_id": ATTACHMENT_ID, "as_base64": True}
    fetched = await _call(wire.client, "download_attachment", arguments)
    assert not fetched.is_error, fetched.content
    assert fetched.structured_content["file_name"] == "sent.bin"
    assert fetched.structured_content["content_base64"] == encoded
    assert fetched.content[0].text.endswith(encoded)


# --- HTTP only: client keys -----------------------------------------------------


def _post_mcp(server: HttpServer, era: str, headers: dict[str, str]):
    """A raw first request of a session in ``era``, with ``headers``."""
    info = {"name": "wire-test", "version": "1"}
    if era == "auto":
        method = "server/discover"
        params: dict[str, Any] = {
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": ERAS[era],
                "io.modelcontextprotocol/clientInfo": info,
                "io.modelcontextprotocol/clientCapabilities": {},
            }
        }
    else:
        method = "initialize"
        params = {"protocolVersion": ERAS[era], "capabilities": {}, "clientInfo": info}
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
    try:
        connection.request(
            "POST",
            "/mcp",
            body=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": ERAS[era],
                "Mcp-Method": method,
                **headers,
            },
        )
        response = connection.getresponse()
        response.read()
        return response
    finally:
        connection.close()


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="no-key"),
        pytest.param({"Authorization": "Bearer not-a-key"}, id="wrong-key"),
    ],
)
def test_http_refuses_a_request_without_a_valid_client_key(http_server, era, headers):
    response = _post_mcp(http_server, era, headers)
    assert response.status == 401
    assert (response.getheader("WWW-Authenticate") or "").startswith("Bearer")


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({"Authorization": f"Bearer {CLIENT_KEY}"}, id="bearer"),
        pytest.param({"X-API-Key": CLIENT_KEY}, id="x-api-key"),
    ],
)
def test_http_accepts_a_client_key(http_server, era, headers):
    """A key from MCP_API_KEYS, either way a client may send it (auth.py)."""
    assert _post_mcp(http_server, era, headers).status == 200


@on_module_loop
async def test_http_client_with_a_wrong_key_cannot_connect(http_server, era):
    with pytest.raises(MCPError):
        async with connect(http_server.transport("not-a-key"), era):
            pass


# --- The harness ------------------------------------------------------------------


def test_http_server_retries_on_a_new_port_when_its_port_is_taken(
    openproject, tmp_path, monkeypatch
):
    """Another process can take the free port HttpServer picked before the
    server binds it: the server then starts again on a new port."""
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        ports = iter([taken.getsockname()[1]])
        free_port = mcp_servers._free_port
        monkeypatch.setattr(
            mcp_servers, "_free_port", lambda: next(ports, None) or free_port()
        )
        env = server_env(openproject.url, "unused", MCP_API_KEYS=f"{CLIENT_KEY}:Tester")
        with HttpServer(env, tmp_path) as server:
            assert server.port != taken.getsockname()[1]
            assert _post_mcp(server, "legacy", {"X-API-Key": CLIENT_KEY}).status == 200
