"""Sprint and backlog queries (issue #43). Sprints need OpenProject 17.3+."""

from collections.abc import Sequence

from openproject_mcp.arguments import InvalidArgument
from openproject_mcp.services.filters import Filter, any_of, compact, status, where

# A sprint's statuses, as list_sprints takes them (OpenProject 17.3+).
STATUSES = ("in_planning", "active", "completed")


def normalize_status(value: str | None) -> str:
    """A status label in the form of STATUSES ('In planning' -> 'in_planning')."""
    return (value or "").strip().lower().replace(" ", "_").replace("-", "_")


def status_value(value: str) -> str:
    """The one of STATUSES that ``value`` names, in any case and with spaces
    or hyphens for underscores; ``InvalidArgument`` for any other value."""
    normalized = normalize_status(value)
    if normalized not in STATUSES:
        allowed = ", ".join(sorted(STATUSES))
        raise InvalidArgument(f"Invalid status '{value}'. Must be one of: {allowed}")
    return normalized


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
