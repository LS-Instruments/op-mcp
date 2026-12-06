"""
OpenProject MCP Server - FastMCP Implementation

Main server file: the FastMCP server, with the tools of every area.
"""

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastmcp import FastMCP

from openproject_mcp.api.transport import without_userinfo
from openproject_mcp.auth import server_auth
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.client_factory import ClientFactory, Credentials, build_client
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

# The process-wide OpenProject client. Not created at import: get_client()
# builds it from the settings on first use, and set_client() injects one
# (tests, embedding code). It is the client of the servers created without
# one, `mcp` among them, and what deps.get_client() returns outside an MCP
# request or in a server whose lifespan yields no client factory.
_client: OpenProjectClient | None = None

# The credentials op-mcp built a process-wide client from, with that client, so
# a later start that reuses it still knows the server's own credentials
# (ClientFactory.default). An injected client (set_client, or a test patching
# _client) has none known.
_built: tuple[OpenProjectClient, Credentials] | None = None


def credentials_from(settings: Settings) -> Credentials:
    """The server's own OpenProject credentials, from its settings."""
    return Credentials(
        url=settings.openproject_url,
        api_key=settings.openproject_api_key,
        proxy=settings.openproject_proxy,
    )


def create_client(settings: Settings | None = None) -> OpenProjectClient:
    """A new OpenProjectClient from the settings (environment / .env)."""
    settings = settings or get_settings()
    client = build_client(credentials_from(settings))
    logger.info(
        "✅ OpenProject client ready for %s (proxy: %s)",
        without_userinfo(settings.openproject_url),
        without_userinfo(settings.openproject_proxy) or "none",
    )
    return client


def _build_process_client(settings: Settings) -> OpenProjectClient:
    """A new process-wide client from ``settings``, its credentials recorded."""
    global _client, _built
    _client = create_client(settings)
    _built = (_client, credentials_from(settings))
    return _client


def _credentials_of(client: OpenProjectClient) -> Credentials | None:
    """The credentials op-mcp built ``client`` from, if it built it."""
    if _built is not None and _built[0] is client:
        return _built[1]
    return None


def get_client() -> OpenProjectClient:
    """The process-wide OpenProject client (created on first use)."""
    if _client is None:
        return _build_process_client(get_settings())
    return _client


def set_client(client: OpenProjectClient | None) -> None:
    """Use ``client`` as the process-wide client (None: create one from the
    settings on next use)."""
    global _client
    _client = client


def create_server(
    settings: Settings | None = None, *, client: OpenProjectClient | None = None
) -> FastMCP:
    """A new op-mcp server: every tool, the error middleware, GET /health and
    the client-key check for the HTTP transport.

    Its lifespan yields the factory of the tools' OpenProject clients
    (``{"clients": ClientFactory}``, client_factory.py), and ``deps.CLIENT``
    gives each call the client for its credentials (``deps.request_credentials``:
    today always the server's own). The factory's default client is:

    - ``client``, if given. The server doesn't close it: whoever created it
      does.
    - Otherwise the process-wide client (``set_client``), or a new one from
      ``settings`` (default: the environment and .env, read at startup), so a
      misconfigured server fails at startup with a clear message instead of
      on the first tool call. The server closes it when it stops.

    Internal: op-mcp's own entry points are ``mcp`` below and the op-mcp
    command (cli.py).
    """

    @asynccontextmanager
    async def lifespan(server: FastMCP) -> AsyncIterator[dict[str, Any]]:
        if client is not None:
            clients = ClientFactory.serving(client)
        elif _client is not None:  # set_client, or an earlier start (#274)
            # The credentials it was built from, when op-mcp built it; a
            # placeholder for an injected client, whose credentials are unknown.
            known = _credentials_of(_client)
            clients = (
                ClientFactory(known, _client)
                if known is not None
                else ClientFactory.serving(_client, owned=True)
            )
        else:
            current = settings or get_settings()
            logging.getLogger().setLevel(current.log_level)
            created = _build_process_client(current)
            clients = ClientFactory(credentials_from(current), created)
        try:
            yield {"clients": clients}
        finally:
            await clients.aclose()

    server = FastMCP(
        name="op-mcp",  # serverInfo.name (#160)
        version=__version__,  # serverInfo.version, as `op-mcp --version` prints it
        # OpenProject's behaviour across tools, for every MCP client (#183).
        instructions=INSTRUCTIONS,
        lifespan=lifespan,
        # Client keys on the HTTP endpoints, from the environment as it is now
        # (#133).
        auth=server_auth(),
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
# server object (docs/versioning.md). Loaded by file path
# (`openproject_mcp/server.py:mcp`), this module runs a second time and builds
# a second server with the same tools.
mcp = create_server()
