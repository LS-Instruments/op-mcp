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

import fastmcp
import pytest
from fastmcp.server.auth.providers.debug import DebugTokenVerifier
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
        monkeypatch.delenv("MCP_API_KEYS", raising=False)
        monkeypatch.delenv("MCP_ALLOW_UNAUTHENTICATED", raising=False)
        if keys is not None:
            monkeypatch.setenv("MCP_API_KEYS", keys)
        if allow:
            monkeypatch.setenv("MCP_ALLOW_UNAUTHENTICATED", "1")
        # FASTMCP_SERVER_AUTH, as fastmcp read it from the environment.
        monkeypatch.setattr(fastmcp.settings, "server_auth", fastmcp_auth)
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


DEBUG_PROVIDER = "fastmcp.server.auth.providers.debug.DebugTokenVerifier"


@pytest.mark.parametrize("allow", [False, True])
def test_fastmcps_own_auth_from_its_environment_is_kept(configure, allow):
    """FASTMCP_SERVER_AUTH without MCP_API_KEYS: FastMCP's provider applies,
    even with MCP_ALLOW_UNAUTHENTICATED=1 (which must not open the server)."""
    configure(allow=allow, fastmcp_auth=DEBUG_PROVIDER)
    assert isinstance(mcp.auth, DebugTokenVerifier)
    assert _post_initialize().status_code == 401
    assert _post_initialize({"Authorization": "Bearer t"}).status_code == 200
    assert require_network_auth() == f"FastMCP provider {DEBUG_PROVIDER}"


def test_client_keys_take_precedence_over_fastmcps_auth(configure, caplog):
    with caplog.at_level(logging.WARNING, logger="openproject_mcp.auth"):
        configure("alice-key:Alice", fastmcp_auth=DEBUG_PROVIDER)
    assert isinstance(mcp.auth, APIKeyVerifier)
    assert "FASTMCP_SERVER_AUTH" in caplog.text
    assert _post_initialize({"Authorization": "Bearer t"}).status_code == 401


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
    monkeypatch.setattr(fastmcp.settings, "server_auth", None)
    monkeypatch.delenv("MCP_API_KEYS", raising=False)
    monkeypatch.delenv("MCP_ALLOW_UNAUTHENTICATED", raising=False)
    with pytest.raises(SystemExit, match="Refusing to start without authentication"):
        require_network_auth()


def test_op_mcp_starts_when_keys_or_explicitly_unauthenticated(monkeypatch):
    monkeypatch.setattr(fastmcp.settings, "server_auth", None)
    monkeypatch.setenv("MCP_API_KEYS", "k:Alice")
    assert require_network_auth() == "API keys"
    monkeypatch.delenv("MCP_API_KEYS")
    monkeypatch.setenv("MCP_ALLOW_UNAUTHENTICATED", "1")
    assert require_network_auth() is None
