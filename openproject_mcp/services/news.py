"""News queries (issue #43)."""

import json

from openproject_mcp.services.filters import Filter, compact, where

NEWEST_FIRST = json.dumps([["created_at", "desc"]])


def list_filters(project_id: int | None = None) -> list[Filter]:
    """News of one project, or of all projects."""
    return compact(where("project_id", "=", [project_id]) if project_id else None)
