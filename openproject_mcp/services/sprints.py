"""Sprint and backlog queries (issue #43). Sprints need OpenProject 17.3+."""

from collections.abc import Sequence

from openproject_mcp.services.filters import Filter, any_of, compact, status, where


def sprint_work_package_filters(
    sprint_id: int, active_only: bool = True
) -> list[Filter]:
    """Work packages in one sprint."""
    return [where("sprint", "=", [sprint_id]), status(active_only)]


def backlog_filters(
    active_only: bool = True,
    type_ids: Sequence[int] | None = None,
    priority_ids: Sequence[int] | None = None,
) -> list[Filter]:
    """Work packages in no sprint (the backlog)."""
    return compact(
        where("sprint", "!*"),
        status(active_only),
        any_of("type", type_ids),
        any_of("priority", priority_ids),
    )
