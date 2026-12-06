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
MCP_ALLOW_UNAUTHENTICATED=1 (see auth.py). The older SSE transport was removed
in 2.0 (#281): the MCP specification deprecated it in 2025-03-26.
"""

import argparse
import sys
from pathlib import Path
from typing import Literal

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
        'or 0.0.0.0; "" listens on every interface, IPv4 and IPv6).',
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


def serve(transport: Transport, settings: Settings) -> int:
    """Run the server with the settings read at start-up (see main), --host
    and --port included."""
    from openproject_mcp import server
    from openproject_mcp.auth import require_network_auth

    # A server of its own, from these settings: its client-key check, its
    # files directory and its client.
    mcp = server.create_server(settings)

    if transport == "stdio":
        mcp.run(transport="stdio")
        return 0

    # Exits with a clear message if no keys are configured (unless explicitly
    # allowed): the server would reject every request.
    authentication = require_network_auth(settings)
    host, port = settings.mcp_http_host, settings.mcp_http_port
    print(
        f"🚀 OpenProject MCP server {__version__} ({transport}) on "
        f"{host}:{port}; "
        f"authentication: {authentication or 'DISABLED (MCP_ALLOW_UNAUTHENTICATED=1)'}",
        file=sys.stderr,
    )
    mcp.run(transport=transport, host=host, port=port)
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
