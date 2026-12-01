"""Sprint and backlog queries (issue #43). Sprints need OpenProject 17.3+."""

from typing import List, Optional

from src.services.filters import Filter, any_of, compact, status, where


def sprint_work_package_filters(
    sprint_id: int, active_only: bool = True
) -> List[Filter]:
    """Work packages in one sprint."""
    return [where("sprint", "=", [sprint_id]), status(active_only)]


def backlog_filters(
    active_only: bool = True,
    type_ids: Optional[str] = None,
    priority_ids: Optional[str] = None,
) -> List[Filter]:
    """Work packages in no sprint (the backlog)."""
    return compact(
        where("sprint", "!*"),
        status(active_only),
        any_of("type", type_ids),
        any_of("priority", priority_ids),
    )
