"""GET /health, the liveness probe of the network transports (issue #49).

The real FastMCP apps with the server's own client-key check (#133): /health
answers without a key, the MCP endpoints don't. Network-free (the apps are
called in-process; their lifespan is not run).
"""

import pytest
from starlette.testclient import TestClient

from openproject_mcp.auth import server_auth
from openproject_mcp.health import HEALTH_PATH
from openproject_mcp.server import mcp


def _client(transport: str) -> TestClient:
    mcp.auth = server_auth()  # from the environment the test set
    return TestClient(mcp.http_app(transport=transport))


@pytest.fixture(autouse=True)
def restore_auth():
    original = mcp.auth
    yield
    mcp.auth = original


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
    "method,path,status",
    [
        ("POST", "/mcp", 401),  # the MCP endpoint needs a key
        ("GET", "/mcp", 401),
        ("GET", "/health/../mcp", 401),
        ("POST", "/health", 405),  # /health is GET/HEAD only
        ("GET", "/healthz", 404),  # nothing else is served
    ],
)
def test_only_health_is_open(with_keys, method, path, status):
    response = _client("http").request(method, path)
    assert response.status_code == status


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
    assert not [t.name for t in await mcp.list_tools() if "health" in t.name]
