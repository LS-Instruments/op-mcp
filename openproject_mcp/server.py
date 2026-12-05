"""
OpenProject MCP Server - FastMCP Implementation

Main server file: the FastMCP server, with the tools of every area.
"""

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastmcp import FastMCP

from openproject_mcp.auth import server_auth
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.health import HEALTH_PATH, health
from openproject_mcp.instructions import INSTRUCTIONS
from openproject_mcp.settings import (
    Settings,
    get_settings,
    load_env_file_into_environ,
)
from openproject_mcp.tool_errors import ErrorCategories
from openproject_mcp.tools import AREAS
from openproject_mcp.version import __version__

# The settings file into the environment (real variables win), for the
# variables read outside Settings (MCP_API_KEYS, LOG_LEVEL...) when the server
# object is served by something other than op-mcp (the entry point
# `openproject_mcp.server:mcp`, #281).
load_env_file_into_environ()

# Configure logging (LOG_LEVEL from the environment here; the .env value is
# applied at startup, once the settings are read).
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# The OpenProject client used by all tools. Not created at import: get_client()
# builds it from the settings on first use (normally at server startup, see
# _lifespan), and set_client() injects one (tests, embedding code).
_client: OpenProjectClient | None = None


def create_client(settings: Settings | None = None) -> OpenProjectClient:
    """A new OpenProjectClient from the settings (environment / .env)."""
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
    """The OpenProject client shared by all tools (created on first use)."""
    global _client
    if _client is None:
        _client = create_client()
    return _client


def set_client(client: OpenProjectClient | None) -> None:
    """Use ``client`` for all tools (None: create one from the settings on next use)."""
    global _client
    _client = client


@asynccontextmanager
async def _lifespan(server: FastMCP) -> AsyncIterator[None]:
    """Server startup/shutdown.

    Startup creates the client from the settings unless one was injected, so a
    misconfigured server fails right away with a clear message instead of on
    the first tool call. Shutdown closes its pooled HTTP session.
    """
    if _client is None:
        settings = get_settings()
        logging.getLogger().setLevel(settings.log_level)
        set_client(create_client(settings))
    try:
        yield
    finally:
        client = _client
        if client is not None and hasattr(client, "aclose"):
            await client.aclose()


# Initialize FastMCP server
mcp = FastMCP(
    name="op-mcp",  # serverInfo.name (#160)
    version=__version__,  # serverInfo.version, as `op-mcp --version` prints it
    # OpenProject's behaviour across tools, for every MCP client (#183).
    instructions=INSTRUCTIONS,
    lifespan=_lifespan,
    # Client keys on the HTTP endpoints, whoever serves the object (#133).
    auth=server_auth(),
    # The tools, one provider per area, in the order clients list them
    # (openproject_mcp/tools/__init__.py).
    providers=[area.provider() for area in AREAS],
    # Failures outside a tool body get their category too: arguments the
    # schema rejects are "Invalid input: ..." (#148).
    middleware=[ErrorCategories()],
)

# GET /health on the HTTP transport (the Docker HEALTHCHECK); see health.py.
mcp.custom_route(HEALTH_PATH, methods=["GET"], include_in_schema=False)(health)
