"""API-key authentication on the network transports (issues #24, #133).

The check is part of the server object, so these tests serve the real FastMCP
apps exactly as `fastmcp run`, FastMCP Cloud or `mcp.http_app()` would: no
extra middleware. Network-free.
"""

import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from openproject_mcp.auth import (
    APIKeyAuth,
    APIKeyVerifier,
    extract_bearer_token,
    load_api_keys_from_env,
    require_network_auth,
    server_auth,
)
from openproject_mcp.server import mcp

INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
def configure(monkeypatch):
    """Set the auth environment, rebuild the server's auth from it, and put
    the original auth back afterwards."""
    original = mcp.auth

    def _configure(
        keys: str | None = None, allow: bool = False, fastmcp_auth: str | None = None
    ):
        for name in (
            "MCP_API_KEYS",
            "MCP_ALLOW_UNAUTHENTICATED",
            "FASTMCP_SERVER_AUTH",
        ):
            monkeypatch.delenv(name, raising=False)
        if keys is not None:
            monkeypatch.setenv("MCP_API_KEYS", keys)
        if allow:
            monkeypatch.setenv("MCP_ALLOW_UNAUTHENTICATED", "1")
        if fastmcp_auth is not None:
            monkeypatch.setenv("FASTMCP_SERVER_AUTH", fastmcp_auth)
        mcp.auth = server_auth()

    yield _configure
    mcp.auth = original


def _post_initialize(headers=None):
    """POST initialize to the real streamable-HTTP app (lifespan running)."""
    with TestClient(mcp.http_app()) as client:
        return client.post(
            "/mcp", json=INITIALIZE, headers={**MCP_HEADERS, **(headers or {})}
        )


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer wrong"},
        {"X-API-Key": "wrong"},
        {"Authorization": "Basic alice-key"},
        {"Authorization": "Bearer"},
    ],
)
def test_http_app_rejects_missing_or_invalid_keys(configure, headers):
    configure("alice-key:Alice,bob-key:Bob")
    response = _post_initialize(headers)
    assert response.status_code == 401
    assert "WWW-Authenticate" in response.headers


@pytest.mark.parametrize(
    "headers",
    [{"Authorization": "Bearer alice-key"}, {"X-API-Key": "bob-key"}],
)
def test_http_app_accepts_valid_keys(configure, headers):
    configure("alice-key:Alice,bob-key:Bob")
    response = _post_initialize(headers)
    assert response.status_code == 200
    assert '"serverInfo"' in response.text


def test_x_api_key_works_next_to_someone_elses_bearer_token(configure):
    """A platform in front may keep its own token in Authorization."""
    configure("alice-key:Alice")
    headers = {"X-API-Key": "alice-key", "Authorization": "Bearer platform-token"}
    assert _post_initialize(headers).status_code == 200


def test_x_api_key_alone_is_checked_not_turned_away_unread(configure):
    """fastmcp 4 answers 401 to any request without a bearer token before
    authentication runs; the key in X-API-Key must still be checked (#262)."""
    configure("alice-key:Alice")
    assert _post_initialize({"X-API-Key": "alice-key"}).status_code == 200
    assert _post_initialize({"X-API-Key": "wrong"}).status_code == 401
    headers = {"X-API-Key": "wrong", "Authorization": "Basic alice-key"}
    assert _post_initialize(headers).status_code == 401


DEBUG_PROVIDER = "fastmcp.server.auth.providers.debug.DebugTokenVerifier"


@pytest.mark.parametrize("allow", [False, True])
def test_fastmcp_server_auth_is_refused_not_ignored(configure, monkeypatch, allow):
    """FASTMCP_SERVER_AUTH is gone in 2.0 (#281). A server that relied on it
    must not open up, even with MCP_ALLOW_UNAUTHENTICATED=1: every request is
    rejected, and op-mcp refuses to start, naming it."""
    configure(allow=allow, fastmcp_auth=DEBUG_PROVIDER)
    assert isinstance(mcp.auth, APIKeyVerifier)
    assert _post_initialize().status_code == 401
    assert _post_initialize({"Authorization": "Bearer t"}).status_code == 401
    with pytest.raises(SystemExit, match="FASTMCP_SERVER_AUTH is set"):
        require_network_auth()


def test_client_keys_apply_and_fastmcp_server_auth_is_reported(configure, caplog):
    with caplog.at_level(logging.WARNING, logger="openproject_mcp.auth"):
        configure("alice-key:Alice", fastmcp_auth=DEBUG_PROVIDER)
    assert isinstance(mcp.auth, APIKeyVerifier)
    assert "FASTMCP_SERVER_AUTH is set but not used" in caplog.text
    assert _post_initialize({"Authorization": "Bearer t"}).status_code == 401
    assert _post_initialize({"Authorization": "Bearer alice-key"}).status_code == 200
    assert require_network_auth() == "API keys"


def test_rejecting_everything_names_fastmcp_server_auth(configure, caplog):
    configure(fastmcp_auth=DEBUG_PROVIDER)
    with caplog.at_level(logging.WARNING, logger="openproject_mcp.auth"):
        mcp.http_app()
    assert (
        "FASTMCP_SERVER_AUTH is set, but op-mcp 2.0 no longer supports it"
        in caplog.text
    )


def test_rejecting_everything_says_why_when_served(configure, caplog):
    configure()
    with caplog.at_level(logging.WARNING, logger="openproject_mcp.auth"):
        mcp.http_app()
    assert "rejects every request" in caplog.text


def test_keys_in_dotenv_apply_when_loaded_like_fastmcp_run(tmp_path):
    """`fastmcp run openproject_mcp/server.py:mcp` from a directory with a
    .env: MCP_API_KEYS comes from that file, like OPENPROJECT_*."""
    (tmp_path / ".env").write_text(
        "OPENPROJECT_URL=https://op.example\nOPENPROJECT_API_KEY=k\n"
        "MCP_API_KEYS=dotenv-key:Dora\n"
    )
    root = Path(__file__).resolve().parent.parent
    probe = (
        "import importlib.util, sys\n"
        "spec = importlib.util.spec_from_file_location('srv', sys.argv[1])\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "print(type(module.mcp.auth).__name__, module.mcp.auth.keys.valid_keys)\n"
    )
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(root)}
    result = subprocess.run(
        [sys.executable, "-c", probe, str(root / "openproject_mcp" / "server.py")],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "APIKeyVerifier {'dotenv-key': 'Dora'}"


@pytest.mark.parametrize(
    ("headers", "authenticated"),
    [({"X-API-Key": "alice-key"}, True), ({"X-API-Key": "wrong"}, False)],
)
def test_sse_app_checks_x_api_key_alone(configure, headers, authenticated):
    """The X-API-Key step also runs in front of the SSE endpoints (#262).

    A POST to the message endpoint, not a GET of the event stream: the stream
    never ends, and closing it hangs some starlette versions' test client.
    Past authentication, the unknown session is refused with 400 or 404.
    """
    configure("alice-key:Alice")
    with TestClient(mcp.http_app(transport="sse")) as client:
        response = client.post(
            "/messages/?session_id=0123456789abcdef0123456789abcdef",
            json=INITIALIZE,
            headers=headers,
        )
    expected = {400, 404} if authenticated else {401}
    assert response.status_code in expected, response.text


def test_sse_app_is_protected_too(configure):
    configure("alice-key:Alice")
    app = mcp.http_app(transport="sse")
    client = TestClient(app)
    assert client.get("/sse").status_code == 401
    assert client.post("/messages/?session_id=x", json=INITIALIZE).status_code == 401


def test_no_keys_means_every_request_is_rejected(configure):
    """Secure by default for any runner: no MCP_API_KEYS, not allowed."""
    configure()
    assert isinstance(mcp.auth, APIKeyVerifier)
    assert _post_initialize({"Authorization": "Bearer anything"}).status_code == 401


def test_unauthenticated_only_when_explicitly_allowed(configure):
    configure(allow=True)
    assert mcp.auth is None
    assert _post_initialize().status_code == 200


async def test_the_user_name_is_the_tokens_client_id():
    token = await APIKeyVerifier({"alice-key": "Alice"}).verify_token("alice-key")
    assert token is not None and token.client_id == "Alice"
    assert await APIKeyVerifier({"alice-key": "Alice"}).verify_token("nope") is None
    assert await APIKeyVerifier({}).verify_token("") is None


def test_key_parsing(monkeypatch):
    monkeypatch.setenv("MCP_API_KEYS", " k1 : Alice ,bad, k2:Bob,:nobody")
    assert load_api_keys_from_env() == {"k1": "Alice", "k2": "Bob"}
    assert extract_bearer_token("Bearer  abc ") == "abc"
    assert extract_bearer_token("bearer abc") == "abc"
    assert extract_bearer_token("Basic abc") is None
    assert extract_bearer_token(None) is None
    assert APIKeyAuth({"k": "A"}).validate(None) is None


def test_op_mcp_refuses_to_start_without_keys(monkeypatch):
    monkeypatch.delenv("FASTMCP_SERVER_AUTH", raising=False)
    monkeypatch.delenv("MCP_API_KEYS", raising=False)
    monkeypatch.delenv("MCP_ALLOW_UNAUTHENTICATED", raising=False)
    with pytest.raises(SystemExit, match="Refusing to start without authentication"):
        require_network_auth()


def test_op_mcp_starts_when_keys_or_explicitly_unauthenticated(monkeypatch):
    monkeypatch.delenv("FASTMCP_SERVER_AUTH", raising=False)
    monkeypatch.setenv("MCP_API_KEYS", "k:Alice")
    assert require_network_auth() == "API keys"
    monkeypatch.delenv("MCP_API_KEYS")
    monkeypatch.setenv("MCP_ALLOW_UNAUTHENTICATED", "1")
    assert require_network_auth() is None
