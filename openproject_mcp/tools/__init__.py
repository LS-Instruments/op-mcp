"""The MCP tools, one module per area.

``AREAS`` is every area, in the order MCP clients list the tools: most-used
areas first. A new tool module defines its ``AREA`` (registry.py) and is added
here; tests/test_registration.py fails if one is missing.
"""

from openproject_mcp.registry import Area
from openproject_mcp.tools import (
    attachments,
    budgets,
    connection,
    file_links,
    hierarchy,
    meetings,
    memberships,
    news,
    notifications,
    projects,
    queries,
    relations,
    sprints,
    time_entries,
    users,
    versions,
    watchers,
    work_packages,
)

AREAS: tuple[Area, ...] = (
    connection.AREA,
    work_packages.AREA,
    queries.AREA,
    projects.AREA,
    users.AREA,
    memberships.AREA,
    hierarchy.AREA,
    relations.AREA,
    watchers.AREA,
    notifications.AREA,
    time_entries.AREA,
    budgets.AREA,
    versions.AREA,
    news.AREA,
    meetings.AREA,
    attachments.AREA,
    file_links.AREA,
    sprints.AREA,
)
