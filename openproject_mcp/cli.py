"""The ``op-mcp`` command: run the OpenProject MCP server (issue #48).

    op-mcp                                   # stdio: for MCP clients that start the server
    op-mcp --transport http --port 8000      # network server; needs MCP_API_KEYS

Settings (OPENPROJECT_URL, OPENPROJECT_API_KEY, ...) come from the environment
and from one ``.env`` file: the one ``--env-file`` names, otherwise the current
directory's, if any. Only that one file is read. Real environment variables
win over the file. The file sets op-mcp's settings only: it is not copied into
the process environment, so other programs' variables belong in the
environment (op-mcp names any it finds in the file).

The network transport (http, MCP's streamable HTTP) requires client API keys
(MCP_API_KEYS) and refuses to start without them unless
MCP_ALLOW_UNAUTHENTICATED=1 (see auth.py). From 2.0 (#280) it listens on
127.0.0.1 by default, is stateless (no Mcp-Session-Id; GET and DELETE /mcp
answer 405), and checks the Host and Origin of every request (http_guard.py).
Listening on any other address, it refuses to start without MCP_ALLOWED_HOSTS,
the names clients reach it by. The older SSE transport was removed in 2.0
(#281): the MCP specification deprecated it in 2025-03-26.
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from starlette.middleware import Middleware

from openproject_mcp.http_guard import ANY_HOST, HostOriginGuard, is_loopback
from openproject_mcp.settings import (
    ConfigurationError,
    Settings,
    load_settings,
    warn_about_other_variables,
)
from openproject_mcp.version import __version__

Transport = Literal["stdio", "http"]
TRANSPORTS: tuple[Transport, ...] = ("stdio", "http")
SSE_REMOVED = (
    "sse was removed in op-mcp 2.0 (the MCP specification deprecated it); use "
    "--transport http, and connect clients to http://<host>:<port>/mcp"
)


def _transport(value: str) -> str:
    """argparse type for --transport: says what replaced sse."""
    if value == "sse":
        raise argparse.ArgumentTypeError(SSE_REMOVED)
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="op-mcp",
        description="OpenProject MCP server: OpenProject's API v3 as MCP tools.",
    )
    parser.add_argument(
        "--transport",
        type=_transport,
        choices=TRANSPORTS,
        default="stdio",
        help="stdio (default) for MCP clients that start the server; http to "
        "serve over the network (needs MCP_API_KEYS).",
    )
    parser.add_argument(
        "--host",
        help="--transport http: address to listen on (default: $MCP_HTTP_HOST "
        'or 127.0.0.1; "" listens on every interface, IPv4 and IPv6). Any '
        "other than loopback needs MCP_ALLOWED_HOSTS.",
    )
    parser.add_argument(
        "--port",
        type=int,
        help="--transport http: port to listen on (default: $MCP_HTTP_PORT or "
        "8000; 0 picks a free port).",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        help="Read settings from this file instead of .env in the current directory.",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    return parser


def _chosen_env_file(path: Path | None) -> Path | None:
    """The one settings file to read: --env-file, else ./.env if present, else none."""
    if path is not None:
        if not path.is_file():
            raise SystemExit(f"op-mcp: --env-file {path} does not exist")
        return path
    default = Path.cwd() / ".env"
    return default if default.is_file() else None


def http_app_options(hosts: Sequence[str] = ()) -> dict[str, Any]:
    """How op-mcp serves its HTTP app: the arguments it passes to mcp.run(),
    which hands them to mcp.http_app(). Tests build the app with them, so it
    is configured as the one served. ``hosts``: MCP_ALLOWED_HOSTS, as the
    settings parsed it (ServerSettings.mcp_allowed_hosts).

    Stateless (ADR 0001, decision 2; #280): op-mcp keeps nothing between
    requests that needs a session, so the server assigns no Mcp-Session-Id,
    keeps no per-session state, and needs no session affinity behind a load
    balancer.

    Host and Origin checked by op-mcp's own guard (http_guard.py), not
    fastmcp's, which can't give ``*`` the meaning the maintainers chose.

    Both passed explicitly, so FastMCP's own settings (FASTMCP_STATELESS_HTTP,
    FASTMCP_HTTP_HOST_ORIGIN_PROTECTION, FASTMCP_HTTP_ALLOWED_HOSTS and
    FASTMCP_HTTP_ALLOWED_ORIGINS, in the environment or a .env file) change
    neither: fastmcp's guard stays off, and op-mcp's doesn't read them.
    """
    return {
        "stateless_http": True,
        "host_origin_protection": False,
        "middleware": [Middleware(HostOriginGuard, allowed_hosts=tuple(hosts))],
    }


def _allowed_hosts(settings: Settings) -> tuple[str, ...]:
    """MCP_ALLOWED_HOSTS (checked with every other setting at start-up) for
    a server listening on MCP_HTTP_HOST.

    Raises:
        SystemExit: when the setting is empty while the server doesn't listen
            on loopback (#280, decision A1): the names clients use must be
            listed before anyone outside this machine can reach the server.
    """
    bind, hosts = settings.mcp_http_host, settings.mcp_allowed_hosts
    if not hosts and not is_loopback(bind):
        raise SystemExit(
            f"Refusing to start: listening on {bind or 'every interface'} needs "
            "MCP_ALLOWED_HOSTS, the host names clients use to reach this server "
            "(e.g. MCP_ALLOWED_HOSTS=mcp.example.com); requests for other "
            "names get 421."
        )
    return hosts


def _describe(hosts: Sequence[str]) -> str:
    """The allowed hosts, for the startup line. Under ``*`` the names listed
    with it still decide which browser requests (with an Origin) pass, so
    they are shown too: a mistyped name would otherwise only show as 403s."""
    listed = [h for h in hosts if h != ANY_HOST]
    named = ", ".join([*listed, "localhost", "127.0.0.1", "::1"])
    if ANY_HOST not in hosts:
        return named
    if not listed:
        return "any (Host not checked; Origin checked)"
    return f"any (Host not checked; Origin checked: browser requests only to {named})"


def _startup_line(transport: str) -> str:
    """The start of op-mcp's start-up line: what runs, op-mcp's version and
    FastMCP's (#520; FastMCP's banner, now off, showed the second)."""
    import fastmcp

    return (
        f"OpenProject MCP server {__version__} with FastMCP "
        f"{fastmcp.__version__} ({transport})"
    )


def serve(transport: Transport, settings: Settings) -> int:
    """Run the server with the settings read at start-up (see main), --host
    and --port included.

    Without FastMCP's banner, on every transport (#520): it advertised
    upgrading FastMCP with pip and a hosting service, neither of which applies
    to op-mcp, and showing it also made FastMCP ask the package index for a
    newer FastMCP at every start (its update check runs only with the banner).
    op-mcp's own start-up line, on stderr, says what runs instead: stdout is
    the stdio transport's channel."""
    from openproject_mcp import server
    from openproject_mcp.auth import require_network_auth

    # A server of its own, from these settings: its client-key check, its
    # files directory and its client.
    mcp = server.create_server(settings)

    if transport == "stdio":
        # No emoji: piped to a client on Windows, stderr may not be UTF-8.
        print(_startup_line(transport), file=sys.stderr)
        mcp.run(transport="stdio", show_banner=False)
        return 0

    # Exits with a clear message if no keys are configured (unless explicitly
    # allowed): the server would reject every request.
    authentication = require_network_auth(settings)
    host, port = settings.mcp_http_host, settings.mcp_http_port
    hosts = _allowed_hosts(settings)
    print(
        f"🚀 {_startup_line(f'{transport}, stateless')} on {host}:{port}; "
        f"authentication: {authentication or 'DISABLED (MCP_ALLOW_UNAUTHENTICATED=1)'}; "
        f"allowed hosts: {_describe(hosts)}",
        file=sys.stderr,
    )
    mcp.run(
        transport=transport,
        host=host,
        port=port,
        show_banner=False,
        **http_app_options(hosts),
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    env_file = _chosen_env_file(args.env_file)
    # Every setting, read once and checked before serving, whatever the
    # transport: one readable line instead of a traceback from inside the
    # server, and before a network port is bound. --host and --port win over
    # MCP_HTTP_HOST and MCP_HTTP_PORT, and are checked like them.
    try:
        settings = load_settings(
            Settings,
            env_file=env_file,
            labels={"mcp_http_host": "--host", "mcp_http_port": "--port"},
            mcp_http_host=args.host,
            mcp_http_port=args.port,
        )
    except ConfigurationError as exc:
        raise SystemExit(f"op-mcp: {exc}") from None
    from openproject_mcp.server import configure_logging

    configure_logging(settings.log_level)
    # The file sets op-mcp's settings only: name what else it holds.
    warn_about_other_variables(env_file)
    return serve(args.transport, settings)


if __name__ == "__main__":
    sys.exit(main())
