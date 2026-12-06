"""The ``op-mcp`` command: run the OpenProject MCP server (issue #48).

    op-mcp                                   # stdio: for MCP clients that start the server
    op-mcp --transport http --port 8000      # network server; needs MCP_API_KEYS

Settings (OPENPROJECT_URL, OPENPROJECT_API_KEY, ...) come from the environment
and from one ``.env`` file: the one ``--env-file`` names, otherwise the current
directory's, if any. Only that one file is read. Real environment variables
win over the file.

The network transport (http, MCP's streamable HTTP) requires client API keys
(MCP_API_KEYS) and refuses to start without them unless
MCP_ALLOW_UNAUTHENTICATED=1 (see auth.py). It is stateless from 2.0 (#280):
no Mcp-Session-Id, and GET and DELETE /mcp answer 405. The older SSE
transport was removed in 2.0 (#281): the MCP specification deprecated it in
2025-03-26.
"""

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Literal

from openproject_mcp.settings import use_env_file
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
        "or 0.0.0.0).",
    )
    parser.add_argument(
        "--port",
        type=int,
        help="--transport http: port to listen on (default: $MCP_HTTP_PORT or 8000).",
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


def _network_options(host: str | None, port: int | None) -> dict[str, Any]:
    """host/port for mcp.run over http, with the documented defaults."""
    return {
        "host": host or os.getenv("MCP_HTTP_HOST", "0.0.0.0"),
        "port": port or int(os.getenv("MCP_HTTP_PORT", "8000")),
    }


def http_app_options() -> dict[str, Any]:
    """How op-mcp serves its HTTP app: the arguments it passes to mcp.run(),
    which hands them to mcp.http_app(). Tests build the app with them, so it
    is configured as the one served.

    Stateless (ADR 0001, decision 2; #280): op-mcp keeps nothing between
    requests that needs a session, so the server assigns no Mcp-Session-Id,
    keeps no per-session state, and needs no session affinity behind a load
    balancer. Passed explicitly, so FASTMCP_STATELESS_HTTP (in the environment
    or a .env file) can't turn sessions back on.
    """
    return {"stateless_http": True}


def serve(
    transport: Transport, *, host: str | None = None, port: int | None = None
) -> int:
    """Run the server; settings must already be in place (see use_env_file)."""
    from openproject_mcp.settings import ConfigurationError, get_settings

    # Check the settings before serving: one readable line instead of a
    # traceback from inside the server, and before a network port is bound.
    try:
        get_settings()
    except ConfigurationError as exc:
        raise SystemExit(f"op-mcp: {exc}") from None

    # Imported after the environment is set: the server reads LOG_LEVEL at import.
    from openproject_mcp import server
    from openproject_mcp.auth import require_network_auth

    # A server of its own, built now: its client-key check comes from the
    # environment as it is now (.env loaded), its client from these settings.
    mcp = server.create_server(get_settings())

    if transport == "stdio":
        mcp.run(transport="stdio")
        return 0

    # Exits with a clear message if no keys are configured (unless explicitly
    # allowed): the server would reject every request.
    authentication = require_network_auth()
    options = _network_options(host, port)
    print(
        f"🚀 OpenProject MCP server {__version__} ({transport}, stateless) on "
        f"{options['host']}:{options['port']}; "
        f"authentication: {authentication or 'DISABLED (MCP_ALLOW_UNAUTHENTICATED=1)'}",
        file=sys.stderr,
    )
    mcp.run(transport=transport, **options, **http_app_options())
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    use_env_file(_chosen_env_file(args.env_file))
    return serve(args.transport, host=args.host, port=args.port)


if __name__ == "__main__":
    sys.exit(main())
