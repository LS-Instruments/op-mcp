"""Host and Origin checks on op-mcp's HTTP app: the harness for #280's guard.

TODAY'S BEHAVIOUR. op-mcp has no Host/Origin guard yet: `op-mcp --transport
http` passes fastmcp no `host_origin_protection`, so fastmcp's default (off)
applies, and every case below is answered as if nothing checked Host or
Origin. The `today` column pins that: 200 for a request with a valid key,
401 for one without. #280's guard changes these codes; its pull request
replaces `today` with the codes the maintainers' decisions on #280 give
(protection off loopback, the default bind address, what a wildcard means).

The app is the one `op-mcp --transport http` serves (`cli.http_app_options()`,
as tests/test_http_stateless.py builds it). Each case says which address the
request arrives on (the connection's, which fastmcp's guard allows as a
Host) and what the client sends. Starlette's TestClient takes the address
from `base_url`; the Host header is set explicitly.

Today, FastMCP's own settings still reach op-mcp's app, because op-mcp passes
no value of its own: `FASTMCP_HTTP_ALLOWED_HOSTS` alone changes nothing
(protection is off), and with `FASTMCP_HTTP_HOST_ORIGIN_PROTECTION=true`
fastmcp's guard answers as the `fastmcp_strict` column says. That column is
fastmcp 4's strict guard with `["mcp.example.test"]` allowed, today; it also
shows that this harness can see a guard at all.

Network-free; addresses are documentation addresses (RFC 5737) and Docker's
defaults, names are reserved test names.
"""

from dataclasses import dataclass, field

import fastmcp
import pytest
from starlette.testclient import TestClient

import openproject_mcp.server as server
from openproject_mcp import cli

PORT = 8000
LAN = "192.0.2.10"  # the server's own address on the network
CONTAINER = "172.17.0.2"  # the container's address behind a published port
PROXY_NETWORK = "172.18.0.3"  # op-mcp's address on a reverse proxy's network
NAME = "mcp.example.test"  # the name clients use for the server
EVIL = "evil.example"  # the attacker's name, rebound to the server's address
KEY = "k1"

LEGACY_INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
MODERN_DISCOVER = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "server/discover",
    "params": {
        "_meta": {
            "io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "0"},
            "io.modelcontextprotocol/clientCapabilities": {},
        }
    },
}
ERAS = {
    "2025": (LEGACY_INITIALIZE, {}),
    "2026": (
        MODERN_DISCOVER,
        {"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "server/discover"},
    ),
}


@dataclass(frozen=True)
class Case:
    """One request, and what the app answers it with."""

    id: str
    connection: str  # the address the request arrives on
    host: str  # the Host header
    today: int  # op-mcp as it is: no guard
    fastmcp_strict: int  # FASTMCP_HTTP_HOST_ORIGIN_PROTECTION=true, NAME allowed
    headers: dict[str, str] = field(default_factory=dict)  # Origin, X-Forwarded-*
    path: str = "/mcp"  # POST /mcp in each era, or GET /health
    keyed: bool = True  # the request carries a valid client key
    unauthenticated: bool = False  # the server runs with MCP_ALLOW_UNAUTHENTICATED=1


def _origin(value: str) -> dict[str, str]:
    return {"Origin": value}


# TODAY'S BEHAVIOUR (no guard): #280's guard PR replaces the `today` column.
CASES = [
    # Loopback: a local server, or one bound to 0.0.0.0 reached on 127.0.0.1.
    Case("loopback-localhost", "127.0.0.1", f"localhost:{PORT}", 200, 200),
    Case("loopback-127", "127.0.0.1", f"127.0.0.1:{PORT}", 200, 200),
    Case("loopback-ipv6", "::1", f"[::1]:{PORT}", 200, 200),
    Case(
        "loopback-same-origin-browser",
        "127.0.0.1",
        f"localhost:{PORT}",
        200,
        200,
        _origin(f"http://localhost:{PORT}"),
    ),
    Case(
        "loopback-browser-on-another-local-port",
        "127.0.0.1",
        f"localhost:{PORT}",
        200,
        200,
        _origin("http://localhost:5173"),
    ),
    # LAN: bound to 0.0.0.0 and reached on the server's network address.
    Case("lan-by-address", LAN, f"{LAN}:{PORT}", 200, 200),
    Case("lan-by-name", LAN, f"{NAME}:{PORT}", 200, 200),
    Case("lan-by-unlisted-name", LAN, f"other.example.test:{PORT}", 200, 421),
    Case(
        "lan-same-origin-browser",
        LAN,
        f"{NAME}:{PORT}",
        200,
        200,
        _origin(f"http://{NAME}:{PORT}"),
    ),
    # Docker with a published port: requests arrive on the container's
    # address, whatever address of the Docker host the client dialled.
    Case("docker-by-name", CONTAINER, f"{NAME}:{PORT}", 200, 200),
    Case("docker-by-host-address", CONTAINER, f"{LAN}:{PORT}", 200, 421),
    Case(
        "docker-healthcheck", "127.0.0.1", f"127.0.0.1:{PORT}", 200, 200, path="/health"
    ),
    # Reverse proxies. One that rewrites Host sends its upstream's name or
    # address; X-Forwarded-Host is not read.
    Case(
        "proxy-rewrites-host-to-loopback",
        "127.0.0.1",
        f"127.0.0.1:{PORT}",
        200,
        200,
        {"X-Forwarded-Host": NAME},
    ),
    Case(
        "proxy-rewrites-host-to-upstream-name",
        PROXY_NETWORK,
        f"op-mcp:{PORT}",
        200,
        421,
        {"X-Forwarded-Host": NAME},
    ),
    Case("proxy-forwards-host", "127.0.0.1", NAME, 200, 200),
    Case(
        "proxy-tls-same-origin-browser",  # the app sees http, the browser https
        "127.0.0.1",
        NAME,
        200,
        403,
        _origin(f"https://{NAME}"),
    ),
    # DNS rebinding: a page on the attacker's site, its name rebound to the
    # server's address. The browser sends the attacker's name as Host, and on
    # a POST as Origin too, and has no client key.
    Case(
        "rebinding-to-loopback",
        "127.0.0.1",
        f"{EVIL}:{PORT}",
        401,
        421,
        _origin(f"http://{EVIL}:{PORT}"),
        keyed=False,
    ),
    Case(
        "rebinding-to-loopback-with-a-key",  # what reaches past the key check
        "127.0.0.1",
        f"{EVIL}:{PORT}",
        200,
        421,
        _origin(f"http://{EVIL}:{PORT}"),
    ),
    Case(
        "rebinding-to-loopback-unauthenticated",
        "127.0.0.1",
        f"{EVIL}:{PORT}",
        200,
        421,
        _origin(f"http://{EVIL}:{PORT}"),
        keyed=False,
        unauthenticated=True,
    ),
    Case(
        "rebinding-to-lan-unauthenticated",
        LAN,
        f"{EVIL}:{PORT}",
        200,
        421,
        _origin(f"http://{EVIL}:{PORT}"),
        keyed=False,
        unauthenticated=True,
    ),
    Case(
        "rebinding-null-origin-unauthenticated",  # a no-referrer page
        "127.0.0.1",
        f"{EVIL}:{PORT}",
        200,
        421,
        _origin("null"),
        keyed=False,
        unauthenticated=True,
    ),
    Case(
        "rebinding-without-origin-unauthenticated",
        "127.0.0.1",
        f"{EVIL}:{PORT}",
        200,
        421,
        keyed=False,
        unauthenticated=True,
    ),
    Case(
        "rebinding-reads-health",  # a GET carries no Origin
        "127.0.0.1",
        f"{EVIL}:{PORT}",
        200,
        421,
        path="/health",
        keyed=False,
    ),
    # CSRF: a page on another site posts to a server the browser can reach
    # under its own name; Origin is the page's.
    Case(
        "csrf-to-localhost",
        "127.0.0.1",
        f"localhost:{PORT}",
        401,
        403,
        _origin(f"http://{EVIL}"),
        keyed=False,
    ),
    Case(
        "csrf-to-localhost-unauthenticated",
        "127.0.0.1",
        f"localhost:{PORT}",
        200,
        403,
        _origin(f"http://{EVIL}"),
        keyed=False,
        unauthenticated=True,
    ),
    Case(
        "csrf-to-lan-unauthenticated",
        LAN,
        f"{LAN}:{PORT}",
        200,
        403,
        _origin(f"http://{EVIL}"),
        keyed=False,
        unauthenticated=True,
    ),
]


def _params() -> list:
    """Each case, in each protocol era when it goes to /mcp."""
    params = []
    for case in CASES:
        if case.path == "/mcp":
            params += [pytest.param(case, era, id=f"{case.id}-{era}") for era in ERAS]
        else:
            params.append(pytest.param(case, None, id=case.id))
    return params


PARAMS = _params()


@pytest.fixture
def answer(monkeypatch):
    """Send a case's request to op-mcp's app, with FastMCP's Host/Origin
    settings as given (default: as fastmcp ships them, whatever the
    environment says), and return the status code."""

    def _answer(
        case: Case,
        era: str | None,
        *,
        protection: bool = False,
        allowed_hosts: list[str] | None = None,
    ) -> int:
        monkeypatch.setattr(fastmcp.settings, "http_host_origin_protection", protection)
        monkeypatch.setattr(fastmcp.settings, "http_allowed_hosts", allowed_hosts)
        monkeypatch.setattr(fastmcp.settings, "http_allowed_origins", None)
        for name in (
            "MCP_API_KEYS",
            "MCP_ALLOW_UNAUTHENTICATED",
            "FASTMCP_SERVER_AUTH",
        ):
            monkeypatch.delenv(name, raising=False)
        if case.unauthenticated:
            monkeypatch.setenv("MCP_ALLOW_UNAUTHENTICATED", "1")
        else:
            monkeypatch.setenv("MCP_API_KEYS", f"{KEY}:Tester")
        app = server.create_server(client=_Client()).http_app(**cli.http_app_options())
        headers = {"Host": case.host, **case.headers}
        if case.keyed:
            headers["Authorization"] = f"Bearer {KEY}"
        base_url = f"http://[{case.connection}]:{PORT}"
        if ":" not in case.connection:
            base_url = f"http://{case.connection}:{PORT}"
        with TestClient(app, base_url=base_url) as client:
            if era is None:
                return client.get(case.path, headers=headers).status_code
            body, era_headers = ERAS[era]
            headers = {
                "Accept": "application/json, text/event-stream",
                **era_headers,
                **headers,
            }
            return client.post(case.path, json=body, headers=headers).status_code

    return _answer


class _Client:
    """The tools' OpenProject client; these requests never call it."""

    async def aclose(self):
        pass


@pytest.mark.parametrize("case,era", PARAMS)
def test_today_nothing_checks_host_or_origin(answer, case, era):
    assert answer(case, era) == case.today


@pytest.mark.parametrize("case,era", PARAMS)
def test_today_fastmcp_allowed_hosts_alone_changes_nothing(answer, case, era):
    """FASTMCP_HTTP_ALLOWED_HOSTS without FASTMCP_HTTP_HOST_ORIGIN_PROTECTION:
    fastmcp's guard stays off."""
    assert answer(case, era, allowed_hosts=[NAME]) == case.today


@pytest.mark.parametrize("case,era", PARAMS)
def test_today_fastmcp_guard_settings_reach_op_mcp(answer, case, era):
    """FASTMCP_HTTP_HOST_ORIGIN_PROTECTION=true and
    FASTMCP_HTTP_ALLOWED_HOSTS='["mcp.example.test"]' turn fastmcp's strict
    guard on for op-mcp today, since op-mcp passes no value of its own."""
    assert answer(case, era, protection=True, allowed_hosts=[NAME]) == (
        case.fastmcp_strict
    )
