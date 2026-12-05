"""
OpenProject MCP Server - FastMCP Implementation

Main server file that initializes FastMCP and registers all tools.
"""

import importlib
import inspect
import logging
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any, TypeVar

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

F = TypeVar("F", bound=Callable[..., Any])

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
)

_register_tool = mcp.tool


def _tool_with_full_description(**options: Any) -> Callable[[F], F]:
    """``@mcp.tool(...)``, with the tool's whole docstring as its description.

    fastmcp 4 ends a description at the first docstring section (``Example:``,
    ``Note:``, ...), which would cut what op-mcp's descriptions tell the model:
    examples, units, what to call next (#262). The tool modules call it as
    ``@mcp.tool(...)``, with keyword arguments only.
    """

    def register(fn: F) -> F:
        _register_tool(description=inspect.getdoc(fn), **options)(fn)
        return fn

    return register


mcp.tool = _tool_with_full_description  # type: ignore[method-assign,assignment]

# Failures outside a tool body get their category too: arguments the schema
# rejects are "Invalid input: ..." (#148).
mcp.add_middleware(ErrorCategories())

# GET /health on the HTTP transport (the Docker HEALTHCHECK); see health.py.
mcp.custom_route(HEALTH_PATH, methods=["GET"], include_in_schema=False)(health)


# Importing a tool module registers its tools (the @mcp.tool decorators), and
# MCP clients list the tools in registration order: most-used areas first.
# Imported by name, so import sorting can't reorder them. docs/tools.md lists
# the tools; sprints need OpenProject 17.3+.
TOOL_MODULES = (
    "connection",
    "work_packages",
    "projects",
    "users",
    "memberships",
    "hierarchy",
    "relations",
    "time_entries",
    "versions",
    "news",
    "attachments",
    "sprints",
)

logger.info("Loading tool modules...")

try:
    for _module in TOOL_MODULES:
        importlib.import_module(f"openproject_mcp.tools.{_module}")

    logger.info("✅ All tool modules loaded successfully")
except ImportError as e:
    logger.warning(f"⚠️  Some tool modules failed to import: {e}")
    raise

# Loaded by file path rather than imported (as `openproject_mcp/server.py:mcp`,
# the form some runners use for the entry point), this file runs as a second
# module with its own, empty `mcp`: the tool modules above register on the
# package's instance. Serve that one, rather than a server with no tools.
if __name__ != "openproject_mcp.server":
    mcp = importlib.import_module("openproject_mcp.server").mcp
