"""
OpenProject MCP Server - FastMCP Implementation

Main server file: the FastMCP server, with the tools of every area.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastmcp import FastMCP

from openproject_mcp.auth import server_auth
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.health import HEALTH_PATH, health
from openproject_mcp.instructions import INSTRUCTIONS
from openproject_mcp.local_files import FILES_DIR_KEY
from openproject_mcp.settings import (
    OpenProjectSettings,
    ServerSettings,
    Settings,
    copy_env_file_in_use_into_environ,
    get_settings,
    load_settings,
)
from openproject_mcp.tool_errors import ErrorCategories
from openproject_mcp.tools import AREAS
from openproject_mcp.version import __version__

# The settings file into the environment (real variables win), for the
# programs that read their own variables (uvicorn, FastMCP, OpenSSL) when the
# server object is served by something other than op-mcp (the entry point
# `openproject_mcp.server:mcp`, #281).
copy_env_file_in_use_into_environ()

logger = logging.getLogger(__name__)

# The process-wide OpenProject client. Not created at import: get_client()
# builds it from the settings on first use, and set_client() injects one
# (tests, embedding code). It is the client of the servers created without
# one, `mcp` among them, and what deps.get_client() returns outside an MCP
# request, while the tool modules still call get_client() (#274).
_client: OpenProjectClient | None = None


def configure_logging(level: str) -> None:
    """LOG_LEVEL for the whole process, set where the settings are read: by
    op-mcp at start-up, and when the entry point is first used. (Without
    handlers yet, also a format with times and logger names.)"""
    logging.basicConfig(
        level=level,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    logging.getLogger().setLevel(level)


def create_client(settings: OpenProjectSettings | None = None) -> OpenProjectClient:
    """A new OpenProjectClient from the settings (default: get_settings())."""
    settings = settings or get_settings()
    client = OpenProjectClient(
        base_url=settings.openproject_url,
        api_key=settings.openproject_api_key.get_secret_value(),
        proxy=settings.openproject_proxy,
    )
    logger.info(
        "✅ OpenProject client ready for %s (proxy: %s)",
        settings.openproject_url,
        settings.openproject_proxy or "none",
    )
    return client


def get_client() -> OpenProjectClient:
    """The process-wide OpenProject client (created on first use)."""
    global _client
    if _client is None:
        _client = create_client()
    return _client


def set_client(client: OpenProjectClient | None) -> None:
    """Use ``client`` as the process-wide client (None: create one from the
    settings on next use)."""
    global _client
    _client = client


def create_server(
    settings: ServerSettings | None = None, *, client: OpenProjectClient | None = None
) -> FastMCP:
    """A new op-mcp server: every tool, the error middleware, GET /health and
    the client-key check for the HTTP transport.

    ``settings`` are what ``op-mcp`` read at start-up (``Settings``), or the
    server part only (``ServerSettings``); by default the server part is read
    now, from the environment and ./.env. They give the server its client-key
    check and its files directory (OP_MCP_FILES_DIR).

    Its lifespan gives the tools their OpenProject client (``deps.CLIENT``)
    and the files directory:

    - ``client``, if given. The server doesn't close it: whoever created it
      does.
    - Otherwise the process-wide client (``set_client``), or a new one from
      ``settings`` if they hold the OpenProject part (otherwise from the
      environment and .env, read at startup), so a misconfigured server
      fails at startup with a clear message instead of on the first tool
      call. The server closes it when it stops.

    Internal: op-mcp's own entry points are ``mcp`` below and the op-mcp
    command (cli.py).
    """
    if settings is None:
        settings = load_settings(ServerSettings)
    server_settings = settings

    @asynccontextmanager
    async def lifespan(server: FastMCP) -> AsyncIterator[dict[str, Any]]:
        files = {FILES_DIR_KEY: server_settings.op_mcp_files_dir}
        if client is not None:
            yield {"client": client, **files}
            return
        if _client is None:
            current = (
                server_settings
                if isinstance(server_settings, Settings)
                else get_settings()
            )
            set_client(create_client(current))
        created = _client
        try:
            yield {"client": created, **files}
        finally:
            if created is not None and hasattr(created, "aclose"):
                await created.aclose()

    server = FastMCP(
        name="op-mcp",  # serverInfo.name (#160)
        version=__version__,  # serverInfo.version, as `op-mcp --version` prints it
        # OpenProject's behaviour across tools, for every MCP client (#183).
        instructions=INSTRUCTIONS,
        lifespan=lifespan,
        # Client keys on the HTTP endpoints, from the settings (#133).
        auth=server_auth(settings),
        # The tools, one new provider per area, in the order clients list them
        # (openproject_mcp/tools/__init__.py).
        providers=[area.provider() for area in AREAS],
        # Failures outside a tool body get their category too: arguments the
        # schema rejects are "Invalid input: ..." (#148).
        middleware=[ErrorCategories()],
    )
    # GET /health on the HTTP transport (the Docker HEALTHCHECK); see health.py.
    server.custom_route(HEALTH_PATH, methods=["GET"], include_in_schema=False)(health)
    return server


# The entry point `openproject_mcp.server:mcp`, for runners that serve a
# server object (docs/versioning.md). It is built on first use, not at import
# (`op-mcp` builds a server of its own and never uses it): __getattr__ below
# builds it from the server settings (the environment and ./.env), which also
# set the log level, and its lifespan reads the OpenProject settings when it
# starts serving. An invalid setting raises ConfigurationError, naming it. Loaded by
# file path (`openproject_mcp/server.py:mcp`), this module is a second module,
# with a second server and the same tools.
mcp: FastMCP


def __getattr__(name: str) -> Any:
    if name == "mcp":
        settings = load_settings(ServerSettings)
        configure_logging(settings.log_level)
        built = globals()["mcp"] = create_server(settings)
        return built
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
