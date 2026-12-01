"""The ``op-mcp`` command: run the OpenProject MCP server (issue #48).

    op-mcp                                   # stdio: for MCP clients that start the server
    op-mcp --transport http --port 8000      # network server; needs MCP_API_KEYS
    op-mcp --transport sse

Settings (OPENPROJECT_URL, OPENPROJECT_API_KEY, ...) come from the environment
and from a ``.env`` file: the current directory's, or the one ``--env-file``
names. Real environment variables win over the file.

The network transports (http, sse) require client API keys (MCP_API_KEYS) and
refuse to start without them unless MCP_ALLOW_UNAUTHENTICATED=1 (see auth.py).
"""

import argparse
import os
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from openproject_mcp.version import __version__

TRANSPORTS = ("stdio", "http", "sse")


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
        help="Read settings from this file (default: .env in the current directory, if any).",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    return parser


def _load_env_file(path: Path | None) -> None:
    """Load the settings file into the environment; real variables win."""
    if path is not None:
        if not path.is_file():
            raise SystemExit(f"op-mcp: --env-file {path} does not exist")
        load_dotenv(path, override=False)
        return
    default = Path.cwd() / ".env"
    if default.is_file():
        load_dotenv(default, override=False)


def _network_options(args: argparse.Namespace) -> dict[str, Any]:
    """host/port for mcp.run. http keeps its documented defaults; sse passes
    only what was asked for, leaving FastMCP's defaults otherwise."""
    options: dict[str, Any] = {}
    if args.transport == "http":
        options["host"] = args.host or os.getenv("MCP_HTTP_HOST", "0.0.0.0")
        options["port"] = args.port or int(os.getenv("MCP_HTTP_PORT", "8000"))
    else:
        if args.host:
            options["host"] = args.host
        if args.port:
            options["port"] = args.port
    return options


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _load_env_file(args.env_file)

    # Imported after the environment is set: the server reads LOG_LEVEL at import.
    from openproject_mcp.server import mcp

    if args.transport == "stdio":
        mcp.run(transport="stdio")
        return 0

    from openproject_mcp.auth import network_transport_middleware

    # Exits with a clear message if no keys are configured (unless explicitly allowed).
    middleware = network_transport_middleware()
    options = _network_options(args)
    where = (
        f"{options.get('host', 'default host')}:{options.get('port', 'default port')}"
    )
    print(
        f"🚀 OpenProject MCP server {__version__} ({args.transport}) on {where}; "
        f"authentication: {'API keys' if middleware else 'DISABLED (MCP_ALLOW_UNAUTHENTICATED=1)'}",
        file=sys.stderr,
    )
    mcp.run(transport=args.transport, middleware=middleware, **options)
    return 0


if __name__ == "__main__":
    sys.exit(main())
