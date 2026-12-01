"""API-key authentication on the network transports (issue #24). Network-free."""

import pytest
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from openproject_mcp.auth import (
    APIKeyAuth,
    APIKeyMiddleware,
    extract_bearer_token,
    load_api_keys_from_env,
    network_transport_middleware,
)

KEYS = {"alice-key": "Alice", "bob-key": "Bob"}


def _app():
    async def whoami(request):
        return JSONResponse({"user": request.scope.get("state", {}).get("mcp_user")})

    app = Starlette(routes=[Route("/mcp", whoami, methods=["GET", "POST"])])
    app.add_middleware(APIKeyMiddleware, auth=APIKeyAuth(KEYS))
    return TestClient(app)


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer wrong"},
        {"X-API-Key": "wrong"},
        {"Authorization": "Basic alice-key"},
    ],
)
def test_rejects_missing_or_invalid_keys(headers):
    response = _app().post("/mcp", headers=headers)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"].startswith("Bearer")
    assert response.json()["error"] == "unauthorized"


@pytest.mark.parametrize(
    "headers,user",
    [
        ({"Authorization": "Bearer alice-key"}, "Alice"),
        ({"authorization": "bearer bob-key"}, "Bob"),
        ({"X-API-Key": "bob-key"}, "Bob"),
    ],
)
def test_accepts_valid_keys_and_records_user(headers, user):
    response = _app().post("/mcp", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"user": user}


def test_key_parsing(monkeypatch):
    monkeypatch.setenv(
        "MCP_API_KEYS", " alice-key : Alice , bad-entry, :NoKey, bob-key:Bob"
    )
    assert load_api_keys_from_env() == KEYS
    assert extract_bearer_token("Bearer  tok ") == "tok"
    assert extract_bearer_token("Bearer") is None
    assert APIKeyAuth(KEYS).validate(None) is None


def test_refuses_to_start_without_keys(monkeypatch):
    monkeypatch.delenv("MCP_API_KEYS", raising=False)
    monkeypatch.delenv("MCP_ALLOW_UNAUTHENTICATED", raising=False)
    with pytest.raises(SystemExit) as exc:
        network_transport_middleware()
    assert "MCP_API_KEYS" in str(exc.value)


def test_unauthenticated_only_when_explicitly_allowed(monkeypatch):
    monkeypatch.delenv("MCP_API_KEYS", raising=False)
    monkeypatch.setenv("MCP_ALLOW_UNAUTHENTICATED", "1")
    assert network_transport_middleware() == []


def test_real_mcp_http_app_is_protected(monkeypatch):
    """The middleware in front of the actual FastMCP HTTP app."""
    monkeypatch.setenv("MCP_API_KEYS", "alice-key:Alice")
    from openproject_mcp.server import mcp

    app = mcp.http_app(middleware=network_transport_middleware())
    with TestClient(app) as client:
        denied = client.post("/mcp/", json={})
        allowed = client.post(
            "/mcp/", json={}, headers={"Authorization": "Bearer alice-key"}
        )
    assert denied.status_code == 401
    assert allowed.status_code != 401
