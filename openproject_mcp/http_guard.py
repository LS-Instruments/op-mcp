"""Host and Origin checks for ``op-mcp --transport http`` (#280).

They keep web pages in the operator's browser away from the server:

- **DNS rebinding:** a page on the attacker's site rebinds its name to the
  server's address (loopback or the LAN), so the browser sends the attacker's
  name as ``Host``, and on a POST as ``Origin`` too.
- **Cross-site requests:** a page on another site posts to a server the
  browser can reach under its own name; ``Origin`` is the page's.

The browser can't supply a client key, so with ``MCP_API_KEYS`` set these
checks are defence in depth (and what the MCP specification asks for); with
``MCP_ALLOW_UNAUTHENTICATED=1`` they are the only protection.

Every request, ``/health`` included, is checked before the client key:

- **Host** (port and a trailing dot ignored, ``X-Forwarded-Host`` not read) must be
  ``localhost``, ``127.0.0.1``, ``::1``, the address the request arrived on,
  or a name in ``MCP_ALLOWED_HOSTS``; otherwise 421 Misdirected Request.
- **Origin,** when the request has one, must be the request's own origin
  (``scheme://Host``) or a loopback origin on a loopback Host; otherwise 403
  Forbidden Origin. Requests without Origin (non-browser clients) pass.
- **``MCP_ALLOWED_HOSTS=*``** turns the Host check off and nothing else: a
  request whose Host only ``*`` allows is refused (403) if it carries an
  Origin, since a rebinding browser always sends one on a POST.

These are fastmcp's strict checks (``HostOriginGuardMiddleware``), with one
difference fastmcp can't express: there, ``*`` passes a rebinding request,
because its Origin equals ``scheme://Host``. So op-mcp passes fastmcp
``host_origin_protection=False`` and applies this guard itself; FastMCP's own
``FASTMCP_HTTP_*`` settings then change nothing.

Only ``op-mcp`` applies the guard (maintainers' decision E1 on #280): code that
serves ``openproject_mcp.server:mcp`` itself configures its own.
"""

import ipaddress
from collections.abc import Sequence
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

ANY_HOST = "*"
LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})


def _canonical(host: str) -> str:
    """A host name or IP address as the guard compares it: lower case, an IP
    address in its standard form, IPv6 without brackets, a name without its
    trailing dot (``mcp.example.com.`` is the same DNS name). MCP_ALLOWED_HOSTS
    entries come in this form from the settings (settings._allowed_host)."""
    host = host.strip().lower()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    else:
        host = host.removesuffix(".")
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return host


def is_loopback(host: str) -> bool:
    """A bind address or host name that only this machine can reach:
    ``localhost``, 127.0.0.0/8 or ``::1``. The empty address (every
    interface) is not."""
    host = _canonical(host)
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _host_of_header(value: str) -> str:
    """The name in a Host header, without the port."""
    value = value.strip()
    if value.startswith("["):
        return _canonical(value[: value.find("]") + 1])
    if value.count(":") == 1:
        value = value.rsplit(":", 1)[0]
    return _canonical(value)


def _origin(scheme: str, host: str, port: int | None) -> tuple[str, str, int | None]:
    """An origin, with the scheme's default port filled in."""
    if port is None:
        port = {"http": 80, "https": 443}.get(scheme)
    return scheme, _canonical(host), port


def _parsed_origin(value: str) -> tuple[str, str, int | None] | None:
    """An Origin header as (scheme, host, port); None for ``null`` or
    anything else that isn't scheme://host[:port]."""
    try:
        parsed = urlsplit(value.strip())
        port = parsed.port
    except ValueError:
        return None
    if not parsed.scheme or not parsed.hostname:
        return None
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        return None
    return _origin(parsed.scheme.lower(), parsed.hostname, port)


class HostOriginGuard:
    """ASGI middleware: answers 421 for a Host it doesn't serve and 403 for
    a foreign Origin, before the request reaches any route (see the module
    docstring). ``allowed_hosts`` is MCP_ALLOWED_HOSTS as the settings parse
    it (ServerSettings.mcp_allowed_hosts): names in lower case without a
    trailing dot, IP addresses in their standard form, IPv6 without
    brackets."""

    def __init__(self, app: ASGIApp, allowed_hosts: Sequence[str] = ()) -> None:
        self.app = app
        self.any_host = ANY_HOST in allowed_hosts
        self.names = frozenset(h for h in allowed_hosts if not h.startswith("*"))
        self.suffixes = tuple(h[1:] for h in allowed_hosts if h.startswith("*."))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        host_header = headers.get("host", "")
        host = _host_of_header(host_header)
        named = self._serves(host, scope)
        if not (named or self.any_host):
            response = PlainTextResponse("Misdirected Request", status_code=421)
            await response(scope, receive, send)
            return
        origin = headers.get("origin")
        if origin is not None and not (
            named and self._origin_allowed(origin, host, host_header, scope)
        ):
            response = PlainTextResponse("Forbidden Origin", status_code=403)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _serves(self, host: str, scope: Scope) -> bool:
        """The Host is one the server answers to by name or address, without
        ``*``."""
        if host in LOOPBACK_NAMES or host in self.names:
            return True
        if any(host.endswith(suffix) for suffix in self.suffixes):
            return True
        server = scope.get("server")
        if server and server[0]:
            arrived_on = _canonical(str(server[0]))
            # Compares the address the request arrived on; binds nothing.
            unspecified = arrived_on in ("0.0.0.0", "::")  # noqa: S104
            return not unspecified and host == arrived_on
        return False

    @staticmethod
    def _origin_allowed(origin: str, host: str, host_header: str, scope: Scope) -> bool:
        """Same-origin, or a loopback page talking to a loopback Host."""
        parsed = _parsed_origin(origin)
        if parsed is None:
            return False
        if is_loopback(parsed[1]) and is_loopback(host):
            return True
        own = _parsed_origin(f"{scope.get('scheme', 'http')}://{host_header.strip()}")
        return parsed == own
