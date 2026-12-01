"""Relation queries (issue #43)."""

from openproject_mcp.services.filters import Filter, where


def involving(work_package_id: int) -> list[Filter]:
    """Relations from or to one work package."""
    return [where("involved", "=", [work_package_id])]
