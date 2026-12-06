"""Host and Origin checks on op-mcp's HTTP app (#280).

`op-mcp --transport http` checks the Host and Origin of every request before
the client key (openproject_mcp/http_guard.py). Each case below says which
address the request arrives on (the connection's, which the guard allows as
a Host) and what the client sends, and the code op-mcp answers with:

- `listed`: `MCP_ALLOWED_HOSTS=mcp.example.test`, the name clients use;
- `wildcard`: `MCP_ALLOWED_HOSTS=*`, which turns the Host check off but not
  the Origin check (the maintainers' decision W1 on #280).

200 means the request got through to MCP (or /health), 421 that its Host was
refused, 403 its Origin. The app is the one `op-mcp` serves
(`cli.http_app_options()`). FastMCP's own Host/Origin settings change none of
these codes. Starlette's TestClient takes the connection's address from
`base_url`; the Host header is set explicitly.

Network-free, except the last tests, which start the real `op-mcp` on
loopback. Addresses are documentation addresses (RFC 5737) and Docker's
defaults, names are reserved test names.
"""

import http.client
import json
import os
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import fastmcp
import pytest
from starlette.testclient import TestClient

import openproject_mcp.server as server
from openproject_mcp import cli
from openproject_mcp.http_guard import (
    AllowedHostsError,
    HostOriginGuard,
    parse_allowed_hosts,
)

ROOT = Path(__file__).resolve().parent.parent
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
    listed: int  # MCP_ALLOWED_HOSTS=mcp.example.test
    wildcard: int  # MCP_ALLOWED_HOSTS=*
    headers: dict[str, str] = field(default_factory=dict)  # Origin, X-Forwarded-*
    path: str = "/mcp"  # POST /mcp in each era, or GET /health
    keyed: bool = True  # the request carries a valid client key
    unauthenticated: bool = False  # the server runs with MCP_ALLOW_UNAUTHENTICATED=1


def _origin(value: str) -> dict[str, str]:
    return {"Origin": value}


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
    Case(
        "loopback-browser-on-another-loopback-address",  # all of 127.0.0.0/8
        "127.0.0.1",
        f"localhost:{PORT}",
        200,
        200,
        _origin("http://127.9.9.9:3000"),
    ),
    # LAN: bound to 0.0.0.0 and reached on the server's network address.
    Case("lan-by-address", LAN, f"{LAN}:{PORT}", 200, 200),
    Case("lan-by-name", LAN, f"{NAME}:{PORT}", 200, 200),
    Case("lan-by-unlisted-name", LAN, f"other.example.test:{PORT}", 421, 200),
    Case(
        # A page on the operator's machine (a local dev server) is trusted
        # only towards a loopback Host, not towards a server reached by name.
        "local-browser-to-lan-by-name",
        LAN,
        f"{NAME}:{PORT}",
        403,
        403,
        _origin("http://localhost:5173"),
    ),
    Case(
        "lan-same-origin-browser",
        LAN,
        f"{NAME}:{PORT}",
        200,
        403,
        _origin(f"http://{NAME}:{PORT}"),
    ),
    # Docker with a published port: requests arrive on the container's
    # address, whatever address of the Docker host the client dialled.
    Case("docker-by-name", CONTAINER, f"{NAME}:{PORT}", 200, 200),
    Case("docker-by-host-address", CONTAINER, f"{LAN}:{PORT}", 421, 200),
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
        421,
        200,
        {"X-Forwarded-Host": NAME},
    ),
    Case("proxy-forwards-host", "127.0.0.1", NAME, 200, 200),
    Case(
        "proxy-tls-same-origin-browser",  # the app sees http, the browser https
        "127.0.0.1",
        NAME,
        403,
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
        421,
        403,
        _origin(f"http://{EVIL}:{PORT}"),
        keyed=False,
    ),
    Case(
        "rebinding-to-loopback-with-a-key",  # what reaches past the key check
        "127.0.0.1",
        f"{EVIL}:{PORT}",
        421,
        403,
        _origin(f"http://{EVIL}:{PORT}"),
    ),
    Case(
        "rebinding-to-loopback-unauthenticated",
        "127.0.0.1",
        f"{EVIL}:{PORT}",
        421,
        403,
        _origin(f"http://{EVIL}:{PORT}"),
        keyed=False,
        unauthenticated=True,
    ),
    Case(
        "rebinding-to-lan-unauthenticated",
        LAN,
        f"{EVIL}:{PORT}",
        421,
        403,
        _origin(f"http://{EVIL}:{PORT}"),
        keyed=False,
        unauthenticated=True,
    ),
    Case(
        "rebinding-null-origin-unauthenticated",  # a no-referrer page
        "127.0.0.1",
        f"{EVIL}:{PORT}",
        421,
        403,
        _origin("null"),
        keyed=False,
        unauthenticated=True,
    ),
    Case(
        "rebinding-without-origin-unauthenticated",
        "127.0.0.1",
        f"{EVIL}:{PORT}",
        421,
        200,
        keyed=False,
        unauthenticated=True,
    ),
    Case(
        "rebinding-reads-health",  # a GET carries no Origin
        "127.0.0.1",
        f"{EVIL}:{PORT}",
        421,
        200,
        path="/health",
        keyed=False,
    ),
    # CSRF: a page on another site posts to a server the browser can reach
    # under its own name; Origin is the page's.
    Case(
        "csrf-to-localhost",
        "127.0.0.1",
        f"localhost:{PORT}",
        403,
        403,
        _origin(f"http://{EVIL}"),
        keyed=False,
    ),
    Case(
        "csrf-to-localhost-unauthenticated",
        "127.0.0.1",
        f"localhost:{PORT}",
        403,
        403,
        _origin(f"http://{EVIL}"),
        keyed=False,
        unauthenticated=True,
    ),
    Case(
        "csrf-to-lan-unauthenticated",
        LAN,
        f"{LAN}:{PORT}",
        403,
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
    """Send a case's request to op-mcp's app, served with `hosts` as
    MCP_ALLOWED_HOSTS and FastMCP's own Host/Origin settings as given
    (default: as fastmcp ships them, whatever the environment says), and
    return the status code."""

    def _answer(
        case: Case,
        era: str | None,
        *,
        hosts: tuple[str, ...] = (NAME,),
        fastmcp_protection: bool | str = False,
        fastmcp_hosts: list[str] | None = None,
        fastmcp_origins: list[str] | None = None,
    ) -> int:
        monkeypatch.setattr(
            fastmcp.settings, "http_host_origin_protection", fastmcp_protection
        )
        monkeypatch.setattr(fastmcp.settings, "http_allowed_hosts", fastmcp_hosts)
        monkeypatch.setattr(fastmcp.settings, "http_allowed_origins", fastmcp_origins)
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
        app = server.create_server(client=_Client()).http_app(
            **cli.http_app_options(hosts)
        )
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
def test_with_the_names_clients_use(answer, case, era):
    assert answer(case, era) == case.listed


@pytest.mark.parametrize("case,era", PARAMS)
def test_with_any_host(answer, case, era):
    """`*`: every Host passes, but a request whose Host only `*` allows is
    refused if it carries an Origin, as a rebinding browser's POST does."""
    assert answer(case, era, hosts=("*",)) == case.wildcard


FASTMCP_SETTINGS = {
    # FASTMCP_HTTP_HOST_ORIGIN_PROTECTION=true, FASTMCP_HTTP_ALLOWED_HOSTS='[]':
    # fastmcp's guard, if it ran, would refuse the listed name.
    "strict-nothing-allowed": {"fastmcp_protection": True, "fastmcp_hosts": []},
    # ...='["*"]' and FASTMCP_HTTP_ALLOWED_ORIGINS='["*"]': everything allowed.
    "everything-allowed": {
        "fastmcp_protection": True,
        "fastmcp_hosts": ["*"],
        "fastmcp_origins": ["*"],
    },
    "auto": {"fastmcp_protection": "auto"},
}


@pytest.mark.parametrize("settings", FASTMCP_SETTINGS.values(), ids=FASTMCP_SETTINGS)
@pytest.mark.parametrize("case,era", PARAMS)
def test_fastmcp_settings_change_nothing(answer, case, era, settings):
    """op-mcp turns fastmcp's guard off and applies its own, which reads no
    FASTMCP_* setting: they can neither switch the checks off nor add any."""
    assert answer(case, era, **settings) == case.listed


# --- what MCP_ALLOWED_HOSTS accepts ----------------------------------------------


def _request(hosts: tuple[str, ...], host: str, origin: str | None = None) -> int:
    """An unauthenticated tools/list-free request: GET /health with this Host
    (and Origin), arriving on loopback; the status code."""
    app = server.create_server(client=_Client()).http_app(**cli.http_app_options(hosts))
    headers = {"Host": host} | ({"Origin": origin} if origin else {})
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        return client.get("/health", headers=headers).status_code


@pytest.mark.parametrize(
    "hosts,host,expected",
    [
        ((NAME,), NAME.upper(), 200),  # names compare in any case
        ((NAME,), f"{NAME}:8443", 200),  # the port is not checked
        (("*.example.test",), f"api.{NAME}", 200),  # any depth below the suffix
        (("*.example.test",), "example.test", 421),  # but not the suffix itself
        (("*.example.test",), "evilexample.test", 421),
        (("fd00::5",), "[fd00:0::5]:8000", 200),  # IPv6, in any notation
        (("fd00:0::5",), "[fd00::5]:8000", 200),  # the entry, too
        (("192.0.2.5",), "192.0.2.5", 200),
        ((NAME,), f"{NAME}.:8000", 200),  # a trailing dot names the same host
        ((f"{NAME}.",), NAME, 200),
        ((), "localhost.:8000", 200),
        (("*.example.test",), f"api.{NAME}.", 200),
        ((NAME,), f"{NAME}..", 421),  # one dot only
        ((NAME,), "", 421),  # no Host at all
        (("*",), "", 200),
    ],
)
def test_host_matching(hosts, host, expected):
    """``hosts`` as written in MCP_ALLOWED_HOSTS."""
    assert _request(parse_allowed_hosts(",".join(hosts)), host) == expected


def test_listed_names_keep_same_origin_requests_under_the_wildcard():
    """`*,mcp.example.test`: any Host, and same-origin browser requests to
    the listed name."""
    origin = f"http://{NAME}"
    assert _request(("*",), NAME, origin) == 403
    assert _request(("*", NAME), NAME, origin) == 200
    assert _request(("*", NAME), EVIL, f"http://{EVIL}") == 403


@pytest.mark.parametrize(
    "origin,expected",
    [
        (f"http://{NAME}", 200),
        (f"HTTP://{NAME.upper()}:80/", 200),  # the same origin, written otherwise
        (f"http://{NAME}.", 200),  # with the DNS root's trailing dot
        (f"https://{NAME}", 403),  # another scheme
        (f"http://{NAME}:8080", 403),  # another port
        (f"http://{NAME}/mcp", 403),  # not an origin
        (f"http://{NAME}:port", 403),
        ("null", 403),  # a sandboxed or no-referrer page
        ("", 403),
    ],
)
def test_origin_matching(origin, expected):
    """Only the request's own origin (or loopback to loopback) passes."""
    app = server.create_server(client=_Client()).http_app(
        **cli.http_app_options((NAME,))
    )
    with TestClient(app, base_url=f"http://{NAME}") as client:
        status = client.get("/health", headers={"Host": NAME, "Origin": origin})
    assert status.status_code == expected


async def test_a_request_without_a_server_address_is_checked_by_name():
    """A connection with no address of its own (a Unix socket) allows no
    Host by address."""
    sent: list[int] = []

    async def app(scope, receive, send):
        sent.append(200)

    async def send(message):
        if message["type"] == "http.response.start":
            sent.append(message["status"])

    guard = HostOriginGuard(app, (NAME,))
    for host in ("192.0.2.10", NAME):
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/health",
            "headers": [(b"host", host.encode())],
            "server": None,
        }
        await guard(scope, None, send)
    assert sent == [421, 200]


@pytest.mark.parametrize(
    "value,expected",
    [
        ("", ()),
        (" , ", ()),
        (
            " MCP.example.test , *.corp.example ,, 192.0.2.5,[FD00::5], fd00::6,*",
            (
                "mcp.example.test",
                "*.corp.example",
                "192.0.2.5",
                "fd00::5",
                "fd00::6",
                "*",
            ),
        ),
        ("op-mcp,op_mcp", ("op-mcp", "op_mcp")),
        # IP addresses in their standard form, whatever the notation.
        ("fd00:0:0::5,[0:0:0:0:0:0:0:1]", ("fd00::5", "::1")),
        # Without a trailing dot, which names the same host.
        (
            "MCP.example.test.,*.corp.example.,192.0.2.5.",
            ("mcp.example.test", "*.corp.example", "192.0.2.5"),
        ),
    ],
)
def test_allowed_hosts_are_parsed(value, expected):
    assert parse_allowed_hosts(value) == expected


@pytest.mark.parametrize(
    "value,reason",
    [
        ("https://mcp.example.test", "a URL"),
        ("mcp.example.test/mcp", "a URL"),
        ("mcp.example.test:8443", "a port"),
        ("192.0.2.5:8000", "a port"),
        ("[::1]:8000", "a port"),
        ("[mcp.example.test]", "not an IPv6 address"),
        ("mcp*", "'*' is accepted only"),
        ("*example.test", "'*' is accepted only"),
        ("mcp.*.example.test", "'*' is accepted only"),
        ("*.", "'*' is accepted only"),
        ("**", "'*' is accepted only"),
        ("mcp example.test", "not a host name"),
        ("mcp..example.test", "not a host name"),
        ("mcp.example.test..", "not a host name"),
        (".", "not a host name"),
    ],
)
def test_allowed_hosts_refuse_what_cant_be_a_host(value, reason):
    """One line naming the variable and the entry's position, not its value."""
    with pytest.raises(AllowedHostsError) as caught:
        parse_allowed_hosts(f"ok.example.test,{value}")
    message = str(caught.value)
    assert message.startswith("MCP_ALLOWED_HOSTS, entry 2: ")
    assert reason in message
    assert value not in message.replace("'*.'", "")  # the hint names '*.'


# --- the real op-mcp ---------------------------------------------------------------


def _env(**extra: str) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(ROOT),
        "OPENPROJECT_URL": "http://127.0.0.1:9",  # never called: no tool runs
        "OPENPROJECT_API_KEY": "unused",
        "MCP_API_KEYS": f"{KEY}:Tester",
        "LOG_LEVEL": "WARNING",
        **extra,
    }


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _send(port: int, method: str, path: str, headers: dict[str, str], body=None) -> int:
    """One request to the server on loopback, with exactly these headers
    (Host included); its status code."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        payload = b"" if body is None else json.dumps(body).encode()
        sent = {**headers, "Content-Length": str(len(payload))}
        if body is not None:
            sent["Content-Type"] = "application/json"
        for name, value in sent.items():
            connection.putheader(name, value)
        connection.endheaders(payload)
        response = connection.getresponse()
        response.read()
        return response.status
    finally:
        connection.close()


def test_op_mcp_checks_host_and_origin_whatever_fastmcp_says(tmp_path):
    """End to end: `op-mcp --transport http` on loopback, with FastMCP's own
    settings set to switch every check off. The conformance suite's
    dns-rebinding request (Host and Origin the attacker's) gets 421 in both
    eras; the server's own name with its own origin gets through."""
    env = _env(
        FASTMCP_HTTP_HOST_ORIGIN_PROTECTION="false",
        FASTMCP_HTTP_ALLOWED_HOSTS='["*"]',
        FASTMCP_HTTP_ALLOWED_ORIGINS='["*"]',
    )
    port = _free_port()
    command = [sys.executable, "-m", "openproject_mcp", "--transport", "http"]
    command += ["--port", str(port)]  # the default address: 127.0.0.1
    log = tmp_path / "op-mcp.log"
    with log.open("w") as output:
        process = subprocess.Popen(
            command, cwd=tmp_path, env=env, stdout=output, stderr=subprocess.STDOUT
        )
    own = {"Host": f"127.0.0.1:{port}"}
    try:
        deadline = time.monotonic() + 60
        while True:
            assert process.poll() is None, log.read_text()
            try:
                if _send(port, "GET", "/health", own) == 200:
                    break
            except OSError:
                pass
            assert time.monotonic() < deadline, log.read_text()
            time.sleep(0.2)
        answers = {}
        for era, (body, era_headers) in ERAS.items():
            mcp = {
                "Accept": "application/json, text/event-stream",
                "Authorization": f"Bearer {KEY}",
                **era_headers,
            }
            evil = {"Host": f"{EVIL}:{port}", "Origin": f"http://{EVIL}:{port}"}
            mine = {**own, "Origin": f"http://127.0.0.1:{port}"}
            answers[era] = (
                _send(port, "POST", "/mcp", {**mcp, **evil}, body),
                _send(port, "POST", "/mcp", {**mcp, **mine}, body),
            )
        health = _send(port, "GET", "/health", {"Host": EVIL})
    finally:
        process.terminate()
        process.wait(timeout=30)
    assert answers == {"2025": (421, 200), "2026": (421, 200)}
    assert health == 421
    assert f"on 127.0.0.1:{port};" in log.read_text()


@pytest.mark.parametrize("bind", ["0.0.0.0", "::", "192.0.2.10", ""])
def test_op_mcp_refuses_other_addresses_without_allowed_hosts(tmp_path, bind):
    """Off loopback, without MCP_ALLOWED_HOSTS: a one-line refusal naming
    the setting, before a port is bound."""
    result = subprocess.run(
        [sys.executable, "-m", "openproject_mcp", "--transport", "http"],
        cwd=tmp_path,
        env=_env(MCP_HTTP_HOST=bind, FASTMCP_HTTP_ALLOWED_HOSTS='["*"]'),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1
    (line,) = result.stderr.strip().splitlines()
    assert line.startswith("Refusing to start: listening on ")
    assert "needs MCP_ALLOWED_HOSTS" in line
    assert "*" not in line  # the refusal doesn't advertise the wildcard
