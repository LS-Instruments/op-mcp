"""op-mcp serves HTTP statelessly (ADR 0001, decision 2; #280).

The app here is built with the options `op-mcp --transport http` passes
(`cli.http_app_options()`), so it is the one served. These tests pin what
clients see on the wire in both protocol eras, as fastmcp 4 and the MCP SDK
answer today: no `Mcp-Session-Id`, requests without one accepted, tool
calls served by one lifespan and its client, and `GET /mcp` refused with 405
before the client key is checked. The last test
starts the real `op-mcp` and checks that FastMCP's own setting can't turn
sessions back on. Network-free, except that one, which listens on loopback.
"""

import http.client
import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path

import fastmcp
import pytest
from starlette.testclient import TestClient
from system_env import SYSTEM_ENV

import openproject_mcp.server as server
from openproject_mcp import cli
from openproject_mcp.settings import ServerSettings, load_settings

ROOT = Path(__file__).resolve().parent.parent
KEY = {"Authorization": "Bearer k1"}
ACCEPT = {"Accept": "application/json, text/event-stream"}
LEGACY = {"MCP-Protocol-Version": "2025-11-25"}
MODERN = {"MCP-Protocol-Version": "2026-07-28"}
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
INITIALIZED = {"jsonrpc": "2.0", "method": "notifications/initialized"}
TOOLS_LIST = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
# 2026-07-28 has no handshake: every request says who the client is (_meta).
MODERN_TOOLS_LIST = {
    **TOOLS_LIST,
    "params": {
        "_meta": {
            "io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "0"},
            "io.modelcontextprotocol/clientCapabilities": {},
        }
    },
}
SESSION = "mcp-session-id"
CALL = {
    "jsonrpc": "2.0",
    "method": "tools/call",
    "params": {"name": "test_connection", "arguments": {}},
}
# A tools/call in each era, with no session and (2025-11-25) no handshake.
CALLS = {
    "2025": (CALL, LEGACY),
    "2026": (
        {**CALL, "params": {**CALL["params"], **MODERN_TOOLS_LIST["params"]}},
        {**MODERN, "Mcp-Method": "tools/call", "Mcp-Name": "test_connection"},
    ),
}


class _Client:
    """The tools' OpenProject client; listing tools never calls it."""

    async def aclose(self):
        pass


class _OpenProject:
    """A fake OpenProject client that counts the tool calls it answers and
    how often it is closed."""

    def __init__(self) -> None:
        self.calls = 0
        self.closed = 0

    async def test_connection(self) -> dict[str, str]:
        self.calls += 1
        return {"instanceName": "Test", "coreVersion": "17.0.0"}

    async def check_permissions(self) -> dict[str, object]:
        return {"id": 1, "name": "Tester", "login": "tester"}

    async def aclose(self) -> None:
        self.closed += 1


def _keys(monkeypatch, *, unauthenticated: bool = False) -> None:
    """Client keys for the HTTP app (`unauthenticated=True`:
    MCP_ALLOW_UNAUTHENTICATED=1), whatever the environment says."""
    for name in ("MCP_API_KEYS", "MCP_ALLOW_UNAUTHENTICATED", "FASTMCP_SERVER_AUTH"):
        monkeypatch.delenv(name, raising=False)
    if unauthenticated:
        monkeypatch.setenv("MCP_ALLOW_UNAUTHENTICATED", "1")
    else:
        monkeypatch.setenv("MCP_API_KEYS", "k1:Tester")


def _settings() -> ServerSettings:
    """The server settings from the environment only, never a developer's
    ./.env (as tests/conftest.py's mcp_session reads them, #279)."""
    return load_settings(ServerSettings, env_file=None)


def _allow(headers: Mapping[str, str]) -> set[str]:
    """The Allow header as a set: its order is not part of HTTP."""
    return {m.strip() for m in headers.get("allow", "").split(",") if m.strip()}


@pytest.fixture
def served(monkeypatch):
    """A TestClient on op-mcp's HTTP app as `op-mcp --transport http` serves
    it, with client keys (`unauthenticated=True`: MCP_ALLOW_UNAUTHENTICATED=1)."""
    clients = []

    def _served(*, unauthenticated: bool = False, **options) -> TestClient:
        _keys(monkeypatch, unauthenticated=unauthenticated)
        app = server.create_server(_settings(), client=_Client()).http_app(
            **{**cli.http_app_options(), **options}
        )
        client = TestClient(app)
        client.__enter__()  # runs the lifespan: the session manager starts
        clients.append(client)
        return client

    yield _served
    for client in clients:
        client.__exit__(None, None, None)


def test_op_mcp_serves_http_statelessly():
    assert cli.http_app_options()["stateless_http"] is True


def test_initialize_assigns_no_session(served):
    response = served().post("/mcp", json=INITIALIZE, headers={**KEY, **ACCEPT})
    assert response.status_code == 200
    assert '"protocolVersion":"2025-11-25"' in response.text
    assert SESSION not in response.headers


@pytest.mark.parametrize(
    "session",
    [{}, {"Mcp-Session-Id": "not-one-the-server-gave"}],
    ids=["without", "unknown"],
)
def test_legacy_requests_need_no_session(served, session):
    """2025-11-25 after initialize: with no session ID, or one the server
    never gave, requests are answered (stateful, they got 400)."""
    client = served()
    headers = {**KEY, **ACCEPT, **LEGACY, **session}
    initialized = client.post("/mcp", json=INITIALIZED, headers=headers)
    assert initialized.status_code == 202
    listed = client.post("/mcp", json=TOOLS_LIST, headers=headers)
    assert listed.status_code == 200
    assert '"name":"test_connection"' in listed.text
    assert SESSION not in initialized.headers and SESSION not in listed.headers


def test_modern_requests_carry_no_session(served):
    headers = {**KEY, **ACCEPT, **MODERN, "Mcp-Method": "tools/list"}
    response = served().post("/mcp", json=MODERN_TOOLS_LIST, headers=headers)
    assert response.status_code == 200
    assert '"name":"test_connection"' in response.text
    assert SESSION not in response.headers


def _call_twice(client: TestClient, era: str) -> None:
    """Two tools/call test_connection requests, each answered with the
    tool's result and no session."""
    body, headers = CALLS[era]
    for id in (3, 4):
        response = client.post(
            "/mcp", json={**body, "id": id}, headers={**KEY, **ACCEPT, **headers}
        )
        assert response.status_code == 200
        assert '"isError":false' in response.text
        assert "API connection successful" in response.text
        assert SESSION not in response.headers


@pytest.mark.parametrize("era", CALLS)
def test_tool_calls_share_one_lifespan(monkeypatch, era):
    """Stateless, the MCP SDK builds a transport for each request, but the
    server's lifespan runs once: every call gets the process-wide client,
    which is closed when the app stops, not after each call."""
    _keys(monkeypatch)
    openproject = _OpenProject()
    monkeypatch.setattr(server, "_client", openproject)
    app = server.create_server(_settings()).http_app(**cli.http_app_options())
    with TestClient(app) as client:  # runs the lifespan
        _call_twice(client, era)
        assert (openproject.calls, openproject.closed) == (2, 0)
    assert openproject.closed == 1


@pytest.mark.parametrize("era", CALLS)
def test_tool_calls_get_the_client_from_the_lifespan(monkeypatch, era):
    """The tools' client comes from the lifespan's context in every request,
    not from deps.get_client's process-wide fallback."""
    _keys(monkeypatch)
    lent, fallback = _OpenProject(), _OpenProject()
    monkeypatch.setattr(server, "_client", fallback)
    app = server.create_server(_settings(), client=lent).http_app(
        **cli.http_app_options()
    )
    with TestClient(app) as client:
        _call_twice(client, era)
    assert (lent.calls, fallback.calls) == (2, 0)
    assert lent.closed == fallback.closed == 0  # the server doesn't close a lent client


@pytest.mark.parametrize(
    "era", [{}, LEGACY, MODERN], ids=["no-version", "2025", "2026"]
)
@pytest.mark.parametrize(
    "unauthenticated,key",
    [(False, KEY), (False, {}), (True, {})],
    ids=["keyed", "unkeyed", "unauthenticated-server"],
)
def test_get_mcp_is_405_before_the_key_is_checked(served, era, unauthenticated, key):
    """No server-to-client stream without a session: the route answers GET
    itself, with Starlette's 405, so a request without a key gets 405, not 401."""
    response = served(unauthenticated=unauthenticated).get(
        "/mcp", headers={"Accept": "text/event-stream", **era, **key}
    )
    assert response.status_code == 405
    assert _allow(response.headers) == {"POST", "DELETE"}
    assert response.text == "Method Not Allowed"


@pytest.mark.parametrize("era", [{}, LEGACY], ids=["no-version", "2025"])
def test_delete_mcp_is_405_in_the_legacy_era(served, era):
    """No session to end. The MCP SDK answers with a JSON-RPC error; from 2.4
    on it names POST in Allow and gives a shorter message."""
    response = served().delete("/mcp", headers={**KEY, **era})
    assert response.status_code == 405
    assert _allow(response.headers) in (set(), {"POST"})
    error = response.json()["error"]
    assert error["code"] == -32600
    assert error["message"].startswith("Method Not Allowed")


def test_delete_mcp_is_405_in_the_2026_era(served):
    """2026-07-28 has no sessions in any mode; its handler allows only POST."""
    response = served().delete("/mcp", headers={**KEY, **MODERN})
    assert response.status_code == 405
    assert _allow(response.headers) == {"POST"}


def test_delete_mcp_without_a_key_is_401(served):
    """The route allows DELETE, so the key is checked first."""
    response = served().delete("/mcp", headers=LEGACY)
    assert response.status_code == 401


def test_health_is_unchanged(served):
    response = served().get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_fastmcp_settings_cant_turn_sessions_back_on(served, monkeypatch):
    """FASTMCP_STATELESS_HTTP=false sets this; op-mcp passes its own value."""
    monkeypatch.setattr(fastmcp.settings, "stateless_http", False)
    stateful = served(stateless_http=None)  # what fastmcp's setting would give
    response = stateful.post("/mcp", json=INITIALIZE, headers={**KEY, **ACCEPT})
    assert SESSION in response.headers
    response = served().post("/mcp", json=INITIALIZE, headers={**KEY, **ACCEPT})
    assert response.status_code == 200
    assert SESSION not in response.headers


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _request(
    port: int, method: str, path: str, body: object = None, headers=None
) -> tuple[int, dict[str, str]]:
    """One request to the server on loopback: its status and headers."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        payload = None if body is None else json.dumps(body)
        sent = {**(headers or {})}
        if payload is not None:
            sent["Content-Type"] = "application/json"
        connection.request(method, path, body=payload, headers=sent)
        response = connection.getresponse()
        response.read()
        return response.status, {k.lower(): v for k, v in response.getheaders()}
    finally:
        connection.close()


@pytest.mark.parametrize("source", ["environment", "settings file"])
def test_op_mcp_stays_stateless_whatever_fastmcp_stateless_http_says(tmp_path, source):
    """End to end: the real `op-mcp --transport http`, with
    FASTMCP_STATELESS_HTTP=false in the environment or in ./.env."""
    env = {
        **SYSTEM_ENV,
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(ROOT),
        "OPENPROJECT_URL": "http://127.0.0.1:9",  # never called: no tool runs
        "OPENPROJECT_API_KEY": "unused",
        "MCP_API_KEYS": "k1:Tester",
        "LOG_LEVEL": "WARNING",
    }
    if source == "environment":
        env["FASTMCP_STATELESS_HTTP"] = "false"
    else:
        (tmp_path / ".env").write_text(
            "FASTMCP_STATELESS_HTTP=false\n", encoding="utf-8"
        )
    # The setting does reach fastmcp there, so the test can fail.
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import fastmcp; print(fastmcp.settings.stateless_http)",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        encoding="utf-8",
    )
    assert probe.stdout.strip() == "False", probe.stderr

    port = _free_port()
    command = [sys.executable, "-m", "openproject_mcp", "--transport", "http"]
    command += ["--host", "127.0.0.1", "--port", str(port)]
    log = tmp_path / "op-mcp.log"
    with log.open("w") as output:
        process = subprocess.Popen(
            command, cwd=tmp_path, env=env, stdout=output, stderr=subprocess.STDOUT
        )
    try:
        deadline = time.monotonic() + 60
        while True:
            assert process.poll() is None, log.read_text(encoding="utf-8")
            try:
                if _request(port, "GET", "/health")[0] == 200:
                    break
            except OSError:
                pass
            assert time.monotonic() < deadline, log.read_text(encoding="utf-8")
            time.sleep(0.2)
        initialized = _request(port, "POST", "/mcp", INITIALIZE, {**KEY, **ACCEPT})
        stream = _request(port, "GET", "/mcp", headers={"Accept": "text/event-stream"})
    finally:
        process.terminate()
        process.wait(timeout=30)
    assert initialized[0] == 200
    assert SESSION not in initialized[1]
    assert stream[0] == 405
    assert _allow(stream[1]) == {"POST", "DELETE"}
    assert "(http, stateless)" in log.read_text(encoding="utf-8")
