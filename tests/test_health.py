"""GET /health, the liveness probe of the network transports (issue #49).

The real FastMCP apps with the real authentication middleware in front:
only an exact GET/HEAD of /health gets through without a client key.
Network-free (the apps are called in-process; their lifespan is not run).
"""

import pytest
from starlette.testclient import TestClient

from openproject_mcp.auth import network_transport_middleware
from openproject_mcp.health import HEALTH_PATH
from openproject_mcp.server import mcp


def _client(transport: str) -> TestClient:
    app = mcp.http_app(transport=transport, middleware=network_transport_middleware())
    return TestClient(app)


@pytest.fixture
def with_keys(monkeypatch):
    monkeypatch.setenv("MCP_API_KEYS", "alice-key:Alice")
    monkeypatch.delenv("MCP_ALLOW_UNAUTHENTICATED", raising=False)


@pytest.mark.parametrize("transport", ["http", "sse"])
def test_health_needs_no_key_and_says_only_ok(with_keys, transport):
    client = _client(transport)
    response = client.get(HEALTH_PATH)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}  # nothing else for anonymous callers
    assert client.head(HEALTH_PATH).status_code == 200


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/health"),  # only GET/HEAD are exempt
        ("GET", "/health/"),  # only the exact path
        ("GET", "/healthz"),
        ("GET", "/health/../mcp"),
        ("POST", "/mcp"),
    ],
)
def test_everything_else_still_needs_a_key(with_keys, method, path):
    response = _client("http").request(method, path)
    assert response.status_code == 401


def test_health_with_a_key_and_without_authentication(monkeypatch):
    monkeypatch.setenv("MCP_API_KEYS", "alice-key:Alice")
    keyed = _client("http").get(
        HEALTH_PATH, headers={"Authorization": "Bearer alice-key"}
    )
    assert keyed.status_code == 200

    monkeypatch.delenv("MCP_API_KEYS")
    monkeypatch.setenv("MCP_ALLOW_UNAUTHENTICATED", "1")
    assert _client("http").get(HEALTH_PATH).status_code == 200


async def test_health_is_a_plain_route_not_a_tool():
    assert HEALTH_PATH in {
        getattr(r, "path", None) for r in mcp._get_additional_http_routes()
    }
    assert not [name for name in await mcp.get_tools() if "health" in name]
