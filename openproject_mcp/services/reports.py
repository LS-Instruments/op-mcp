"""Weekly report queries (issue #43)."""

from openproject_mcp.services.filters import Filter, status, where

# Every work package, open and closed: the report filters by date itself,
# since API v3 has no "closed at" filter.
ALL_WORK_PACKAGES: list[Filter] = [status(False)]


def time_entry_filters(project_id: int, from_date: str, to_date: str) -> list[Filter]:
    """Time spent in a project between two dates (both included)."""
    return [
        where("spentOn", "<>d", [from_date, to_date]),
        where("project", "=", [project_id]),
    ]
