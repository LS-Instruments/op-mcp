"""
OpenProject MCP Server - FastMCP Implementation

Main server file: the FastMCP server, with the tools of every area.
"""

import logging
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
from openproject_mcp.local_files import FILES_DIR_KEY
from openproject_mcp.settings import (
    DEFAULT_ENV_FILE,
    OpenProjectSettings,
    ServerSettings,
    Settings,
    get_settings,
    load_settings,
    warn_about_other_variables,
)
from openproject_mcp.tool_errors import ErrorCategories
from openproject_mcp.tools import AREAS
from openproject_mcp.version import __version__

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


def credentials_from(settings: OpenProjectSettings) -> Credentials:
    """The server's own OpenProject credentials, from its settings."""
    return Credentials(
        url=settings.openproject_url,
        api_key=settings.openproject_api_key,
        proxy=settings.openproject_proxy,
    )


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
    """A new OpenProjectClient from the settings (default: get_settings()).

    Logs the address it uses (ADR 0007, Q10): when OPENPROJECT_URL was read
    as another address (https:// added, cut at a page path), it says so, as a
    warning when a path was cut, since a sub-path named like an OpenProject
    page is cut too. Never with the address's credentials."""
    settings = settings or get_settings()
    client = build_client(credentials_from(settings))
    changes = settings.openproject_url_changes
    if changes:
        logger.log(
            logging.WARNING
            if any(change.startswith("cut ") for change in changes)
            else logging.INFO,
            "OPENPROJECT_URL is read as %s (%s)",
            without_userinfo(settings.openproject_url),
            "; ".join(changes),
        )
    # No emoji: piped to a client on Windows, stderr may not be UTF-8 (#616).
    logger.info(
        "OpenProject client ready for %s (proxy: %s)",
        without_userinfo(settings.openproject_url),
        without_userinfo(settings.openproject_proxy) or "none",
    )
    return client


def _build_process_client(settings: OpenProjectSettings) -> OpenProjectClient:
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
    settings: ServerSettings | None = None, *, client: OpenProjectClient | None = None
) -> FastMCP:
    """A new op-mcp server: every tool, the error middleware, GET /health and
    the client-key check for the HTTP transport.

    ``settings`` are what ``op-mcp`` read at start-up (``Settings``), or the
    server part only (``ServerSettings``); by default the server part is read
    now, from the environment and ./.env. They give the server its client-key
    check and its files directory (OP_MCP_FILES_DIR).

    Its lifespan yields the files directory and the factory of the tools'
    OpenProject clients (``{"clients": ClientFactory}``, client_factory.py),
    and ``deps.CLIENT`` gives each call the client for its credentials
    (``deps.request_credentials``: today always the server's own). The
    factory's default client is:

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
            current = (
                server_settings
                if isinstance(server_settings, Settings)
                else get_settings()
            )
            created = _build_process_client(current)
            clients = ClientFactory(credentials_from(current), created)
        try:
            yield {"clients": clients, **files}
        finally:
            await clients.aclose()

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
        warn_about_other_variables(DEFAULT_ENV_FILE)
        built = globals()["mcp"] = create_server(settings)
        return built
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
