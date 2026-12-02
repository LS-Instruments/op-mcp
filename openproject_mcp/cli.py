"""The ``op-mcp`` command: run the OpenProject MCP server (issue #48).

    op-mcp                                   # stdio: for MCP clients that start the server
    op-mcp --transport http --port 8000      # network server; needs MCP_API_KEYS
    op-mcp --transport sse

Settings (OPENPROJECT_URL, OPENPROJECT_API_KEY, ...) come from the environment
and from one ``.env`` file: the one ``--env-file`` names, otherwise the current
directory's, if any. Only that one file is read. Real environment variables
win over the file.

The network transports (http, sse) require client API keys (MCP_API_KEYS) and
refuse to start without them unless MCP_ALLOW_UNAUTHENTICATED=1 (see auth.py).
"""

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Literal

from openproject_mcp.settings import use_env_file
from openproject_mcp.version import __version__

Transport = Literal["stdio", "http", "sse"]
TRANSPORTS: tuple[Transport, ...] = ("stdio", "http", "sse")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="op-mcp",
        description="OpenProject MCP server: OpenProject's API v3 as MCP tools.",
    )
    parser.add_argument(
        "--transport",
        choices=TRANSPORTS,
        default="stdio",
        help="stdio (default) for MCP clients that start the server; http or sse "
        "to serve over the network (needs MCP_API_KEYS).",
    )
    parser.add_argument(
        "--host",
        help="Network transports: address to listen on (http default: $MCP_HTTP_HOST "
        "or 0.0.0.0).",
    )
    parser.add_argument(
        "--port",
        type=int,
        help="Network transports: port to listen on (http default: $MCP_HTTP_PORT or 8000).",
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


def _network_options(
    transport: str, host: str | None, port: int | None
) -> dict[str, Any]:
    """host/port for mcp.run. http keeps its documented defaults; sse passes
    only what was asked for, leaving FastMCP's defaults otherwise."""
    options: dict[str, Any] = {}
    if transport == "http":
        options["host"] = host or os.getenv("MCP_HTTP_HOST", "0.0.0.0")
        options["port"] = port or int(os.getenv("MCP_HTTP_PORT", "8000"))
    else:
        if host:
            options["host"] = host
        if port:
            options["port"] = port
    return options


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
    from openproject_mcp.auth import require_network_auth, server_auth
    from openproject_mcp.server import mcp

    # The client-key check, from the environment as it is now (.env loaded).
    mcp.auth = server_auth()

    if transport == "stdio":
        mcp.run(transport="stdio")
        return 0

    import fastmcp

    # Exits with a clear message if no keys are configured (unless explicitly
    # allowed): the server would reject every request.
    authenticated = require_network_auth()
    options = _network_options(transport, host, port)
    where = (
        f"{options.get('host', fastmcp.settings.host)}:"
        f"{options.get('port', fastmcp.settings.port)}"
    )
    print(
        f"🚀 OpenProject MCP server {__version__} ({transport}) on {where}; "
        f"authentication: {'API keys' if authenticated else 'DISABLED (MCP_ALLOW_UNAUTHENTICATED=1)'}",
        file=sys.stderr,
    )
    mcp.run(transport=transport, **options)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    use_env_file(_chosen_env_file(args.env_file))
    return serve(args.transport, host=args.host, port=args.port)


if __name__ == "__main__":
    sys.exit(main())
