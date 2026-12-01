"""
OpenProject MCP Server - FastMCP Implementation

Main server file that initializes FastMCP and registers all tools.
"""

import os
import logging
import sys
from contextlib import asynccontextmanager
from typing import AsyncIterator, Optional

from fastmcp import FastMCP

if sys.version_info < (3, 11):
    # Python 3.10's typing.get_type_hints wraps every parameter that defaults to
    # None in another Optional[...]. FastMCP resolves tool annotations with it,
    # so `Annotated[Optional[str], Field(description=...)] = None` became
    # Optional[Annotated[...]]: the description and limits moved into a nested
    # anyOf and MCP clients saw a parameter with no type or description.
    # typing_extensions.get_type_hints removes that inserted Optional.
    import typing_extensions
    import fastmcp.tools.tool
    import fastmcp.utilities.types

    setattr(fastmcp.tools.tool, "get_type_hints", typing_extensions.get_type_hints)
    setattr(fastmcp.utilities.types, "get_type_hints", typing_extensions.get_type_hints)

from src.client import OpenProjectClient
from src.settings import Settings, get_settings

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
_client: Optional[OpenProjectClient] = None


def create_client(settings: Optional[Settings] = None) -> OpenProjectClient:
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


def set_client(client: Optional[OpenProjectClient]) -> None:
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
    name="openproject-mcp",
    lifespan=_lifespan,
)


# Import ALL tool modules (decorators auto-register tools)
logger.info("Loading tool modules...")

try:
    # Phase 1: Priority tools (7 tools)
    from src.tools import connection  # 2 tools: test_connection, check_permissions
    from src.tools import (
        work_packages,
    )  # 7 tools: list, create, update, delete, list_types, list_statuses, list_priorities
    from src.tools import projects  # 5 tools: list, get, create, update, delete

    # Phase 2: Additional tools (28 tools)
    from src.tools import (
        users,
    )  # 6 tools: list_users, get_user, list_roles, get_role, list_project_members, list_user_projects
    from src.tools import memberships  # 5 tools: list, get, create, update, delete
    from src.tools import hierarchy  # 3 tools: set_parent, remove_parent, list_children
    from src.tools import relations  # 5 tools: create, list, get, update, delete
    from src.tools import (
        time_entries,
    )  # 5 tools: list, create, update, delete, list_activities
    from src.tools import versions  # 2 tools: list, create
    from src.tools import (
        weekly_reports,
    )  # 4 tools: generate_weekly_report, get_report_data, generate_this_week_report, generate_last_week_report
    from src.tools import (
        news,
    )  # 5 tools: list_news, create_news, get_news, update_news, delete_news

    # Phase 3: Attachments (5 tools)
    from src.tools import attachments  # 5 tools: list, get, download, upload, delete

    # Sprints & backlog (4 read-only tools; OpenProject 17.3+)
    from src.tools import (
        sprints,
    )  # 4 tools: list_sprints, get_sprint, list_sprint_work_packages, list_backlog_work_packages

    logger.info("✅ All tool modules loaded successfully")
except ImportError as e:
    logger.warning(f"⚠️  Some tool modules failed to import: {e}")
    raise
