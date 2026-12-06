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
import os
import re
from collections.abc import Sequence
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

ALLOWED_HOSTS_ENV = "MCP_ALLOWED_HOSTS"
ANY_HOST = "*"
LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
# Labels of letters, digits, "-" and "_", separated by dots.
_NAME = re.compile(r"[a-z0-9_-]+(\.[a-z0-9_-]+)*")


class AllowedHostsError(ValueError):
    """MCP_ALLOWED_HOSTS has an entry op-mcp can't use. The message names the
    variable and the entry's position, not its value."""


def _canonical(host: str) -> str:
    """A host name or IP address as the guard compares it: lower case, an IP
    address in its standard form, IPv6 without brackets, a name without its
    trailing dot (``mcp.example.com.`` is the same DNS name)."""
    host = host.strip().lower()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    else:
        host = host.removesuffix(".")
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return host


def _entry(item: str, position: int) -> str:
    """One MCP_ALLOWED_HOSTS entry, checked and canonical."""

    def refuse(reason: str) -> AllowedHostsError:
        return AllowedHostsError(f"{ALLOWED_HOSTS_ENV}, entry {position}: {reason}")

    item = item.strip().lower()
    if item == ANY_HOST:
        return item
    if "/" in item:
        raise refuse("a URL or a path; list the host name only, e.g. mcp.example.com")
    bracketed = item.startswith("[")
    if bracketed and not item.endswith("]"):
        raise refuse("a port or a malformed IPv6 address; list the address only")
    if not bracketed:
        # A trailing dot names the same host (see _canonical).
        item = item.removesuffix(".")
    address = item[1:-1] if bracketed else item
    try:
        return str(ipaddress.ip_address(address))
    except ValueError:
        pass
    if bracketed:
        raise refuse("not an IPv6 address")
    if ":" in item:
        raise refuse("a port; ports aren't checked, so list the name only")
    if "*" in item:
        if not (item.startswith("*.") and _NAME.fullmatch(item[2:])):
            raise refuse("'*' is accepted only as the whole entry or as a leading '*.'")
        return item
    if not _NAME.fullmatch(item):
        raise refuse("not a host name or IP address")
    return item


def parse_allowed_hosts(value: str) -> tuple[str, ...]:
    """MCP_ALLOWED_HOSTS: a comma-separated list of host names, IP addresses
    and ``*.``-patterns, or ``*``. Whitespace is trimmed and empty items are
    dropped; an empty value means none.

    Raises:
        AllowedHostsError: for a URL, a port, a misplaced ``*`` or anything
            else that isn't a host name or an IP address.
    """
    items = [item for item in value.split(",") if item.strip()]
    return tuple(_entry(item, n) for n, item in enumerate(items, start=1))


def allowed_hosts() -> tuple[str, ...]:
    """MCP_ALLOWED_HOSTS, parsed (see parse_allowed_hosts). The one place
    op-mcp reads it.

    #279 moves every setting into one typed settings model: this body then
    becomes ``return get_settings().mcp_allowed_hosts``, with
    parse_allowed_hosts() as that field's validator.
    """
    return parse_allowed_hosts(os.getenv(ALLOWED_HOSTS_ENV, ""))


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
    docstring). ``allowed_hosts`` is parse_allowed_hosts()'s result."""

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
            unspecified = arrived_on in ("0.0.0.0", "::")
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
