"""The Markdown text of the results (ADR 0002, part 2).

One renderer per result model, registered on ``render`` (a
``functools.singledispatch`` function), and the pieces they share. The
registration helper (``registry.Area.tool``) renders what a tool returns;
tools don't call ``render`` themselves. Presentation imports only
``openproject_mcp.results`` (``tests/test_layers.py``).

Each area's renderers go in a module of their own here, which this package
imports, so importing it registers every renderer before any tool is
registered: the helper refuses a tool whose result model has none.
"""

# An area's module registers its renderers when imported.
from openproject_mcp.presentation import attachments as attachments
from openproject_mcp.presentation import budgets as budgets
from openproject_mcp.presentation import connection as connection
from openproject_mcp.presentation import file_links as file_links
from openproject_mcp.presentation import hierarchy as hierarchy
from openproject_mcp.presentation import meetings as meetings
from openproject_mcp.presentation import memberships as memberships
from openproject_mcp.presentation import news as news
from openproject_mcp.presentation import notifications as notifications
from openproject_mcp.presentation import projects as projects
from openproject_mcp.presentation import queries as queries
from openproject_mcp.presentation import relations as relations
from openproject_mcp.presentation import rescheduling as rescheduling
from openproject_mcp.presentation import sprints as sprints
from openproject_mcp.presentation import time_entries as time_entries
from openproject_mcp.presentation import users as users
from openproject_mcp.presentation import versions as versions
from openproject_mcp.presentation import watchers as watchers
from openproject_mcp.presentation import work_packages as work_packages
from openproject_mcp.presentation.base import has_renderer, render
from openproject_mcp.presentation.common import (
    display_value,
    notices_block,
    pagination_footer,
    sent_time,
    truncation_warning,
    yes_no,
)

__all__ = [
    "display_value",
    "has_renderer",
    "notices_block",
    "pagination_footer",
    "render",
    "sent_time",
    "truncation_warning",
    "yes_no",
]
