"""Every HTTP route needs a client key, except /health (#24, #133, #550).

The routes and their methods are read from the app `op-mcp --transport http`
serves (`cli.http_app_options()`), not from a list kept by hand: a route added
later fails here until it is protected, or exempted below with its reason.
Each request is sent in both MCP protocol eras, by its headers, to one app.

Exemptions, by design:

- GET and HEAD on `/health` answer without a key (`NO_KEY_NEEDED`): it is the
  liveness probe (health.py), and says nothing but that the server is serving;
- a method a route doesn't serve, such as GET or HEAD on `/mcp`, gets
  Starlette's 405 before the key is checked (tests/test_http_stateless.py):
  the route refuses it without running anything.

Network-free.
"""

import pytest
from starlette.routing import Route
from starlette.testclient import TestClient

import openproject_mcp.server as server
from openproject_mcp import cli
from openproject_mcp.health import HEALTH_PATH
from openproject_mcp.settings import ServerSettings, load_settings

KEY = "k1"
# (path, method) -> why it answers without a key. Keyed by method too, so a
# new method on an exempt path needs a key until it is listed here.
NO_KEY_NEEDED = {
    (HEALTH_PATH, "GET"): "the liveness probe (health.py)",
    (HEALTH_PATH, "HEAD"): "GET's headers, which Starlette serves with it",
}
# The headers that say which protocol era a request is in.
ERAS = {
    "2025": {"MCP-Protocol-Version": "2025-11-25"},
    "2026": {"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "server/discover"},
}
# Requests without a valid key: none, a wrong one in either header op-mcp reads.
REFUSED = {
    "no-key": {},
    "wrong-bearer": {"Authorization": "Bearer wrong"},
    "wrong-x-api-key": {"X-API-Key": "wrong"},
}
BODY = {"jsonrpc": "2.0", "id": 1, "method": "ping"}


class _Client:
    """The tools' OpenProject client; these requests never call it."""

    async def aclose(self):
        pass


@pytest.fixture
def app(monkeypatch):
    """op-mcp's HTTP app as `op-mcp --transport http` serves it, with a client
    key, whatever the environment or a developer's ./.env says."""
    for name in ("MCP_API_KEYS", "MCP_ALLOW_UNAUTHENTICATED", "FASTMCP_SERVER_AUTH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MCP_API_KEYS", f"{KEY}:Tester")
    settings = load_settings(ServerSettings, env_file=None)
    return server.create_server(settings, client=_Client()).http_app(
        **cli.http_app_options()
    )


@pytest.fixture
def client(app):
    with TestClient(app) as client:  # runs the lifespan
        yield client


def _routes(app) -> list[tuple[str, str]]:
    """(path, method) for every route of the app and every method it serves."""
    served = []
    for route in app.routes:
        # A mount or a websocket route has no methods to try: decide how it
        # is protected, then teach this test about it.
        assert isinstance(route, Route) and route.methods, f"unknown route {route!r}"
        served += [(route.path, method) for method in sorted(route.methods)]
    return served


def _send(client, path, method, headers):
    headers = {"Accept": "application/json, text/event-stream", **headers}
    body = BODY if method in ("POST", "PUT", "PATCH") else None
    return client.request(method, path, json=body, headers=headers)


def test_the_app_serves_what_these_tests_expect(app):
    """The enumeration sees the routes: /mcp, and /health without a key."""
    assert "/mcp" in {path for path, _ in _routes(app)}
    assert set(NO_KEY_NEEDED) <= set(_routes(app))


@pytest.mark.parametrize("era", ERAS)
@pytest.mark.parametrize("refused", REFUSED)
def test_every_route_refuses_a_request_without_a_valid_key(app, client, era, refused):
    answers = {
        (path, method): _send(
            client, path, method, {**ERAS[era], **REFUSED[refused]}
        ).status_code
        for path, method in _routes(app)
        if (path, method) not in NO_KEY_NEEDED
    }
    assert answers
    assert {route: code for route, code in answers.items() if code != 401} == {}


@pytest.mark.parametrize("era", ERAS)
def test_a_valid_key_gets_past_the_check(app, client, era):
    """So the 401s above come from the key, not from something else."""
    answers = {
        (path, method): _send(
            client, path, method, {**ERAS[era], "Authorization": f"Bearer {KEY}"}
        ).status_code
        for path, method in _routes(app)
    }
    assert {route: code for route, code in answers.items() if code == 401} == {}


@pytest.mark.parametrize("era", ERAS)
def test_the_exempt_routes_answer_without_a_key(client, era):
    for path, method in NO_KEY_NEEDED:
        assert _send(client, path, method, ERAS[era]).status_code == 200


@pytest.mark.parametrize("era", ERAS)
def test_a_method_a_route_doesnt_serve_is_405_before_the_key(app, client, era):
    """The named exemption: GET and HEAD on /mcp, and any other method a route
    doesn't list, are refused by the route itself without running anything."""
    unserved = {
        (route.path, method): _send(client, route.path, method, ERAS[era]).status_code
        for route in app.routes
        for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE")
        if method not in route.methods
    }
    assert ("/mcp", "GET") in unserved and ("/mcp", "HEAD") in unserved
    assert {route: code for route, code in unserved.items() if code != 405} == {}


def test_the_exemptions_are_exactly_these(app):
    """A new exempt route or method is a deliberate edit of this test."""
    assert set(NO_KEY_NEEDED) == {(HEALTH_PATH, "GET"), (HEALTH_PATH, "HEAD")}
    assert set(NO_KEY_NEEDED) <= set(_routes(app))
