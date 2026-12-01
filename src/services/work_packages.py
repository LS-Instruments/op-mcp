"""Work package queries: tool parameters -> OpenProject filters (issue #43).

Pure functions, no I/O: the tools call them, send the result to the client
(``filters.encode``) and format the response. Invalid combinations raise
ValueError with a message for the user.
"""

from datetime import date, timedelta
from typing import List, Optional

from src.services.filters import (
    OPEN,
    OVERDUE,
    Filter,
    any_of,
    between,
    compact,
    status,
    where,
)

# Priority ID OpenProject's default data seeds as "High".
HIGH_PRIORITY_ID = 3


def _percentage_filters(minimum: Optional[int], maximum: Optional[int]) -> List[Filter]:
    for name, value in (
        ("percentage_done_min", minimum),
        ("percentage_done_max", maximum),
    ):
        if value is not None and not 0 <= value <= 100:
            raise ValueError(f"{name} must be between 0 and 100")
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ValueError(
            "percentage_done_min cannot be greater than percentage_done_max"
        )
    return compact(
        where("percentageDone", ">=", [minimum]) if minimum is not None else None,
        where("percentageDone", "<=", [maximum]) if maximum is not None else None,
    )


def list_filters(
    *,
    active_only: bool = True,
    status_ids: Optional[str] = None,
    overdue_only: bool = False,
    assignee_id: Optional[int] = None,
    unassigned_only: bool = False,
    priority_ids: Optional[str] = None,
    type_ids: Optional[str] = None,
    version_ids: Optional[str] = None,
    due_before: Optional[str] = None,
    due_after: Optional[str] = None,
    created_after: Optional[str] = None,
    updated_after: Optional[str] = None,
    percentage_done_min: Optional[int] = None,
    percentage_done_max: Optional[int] = None,
    author_id: Optional[int] = None,
    parent_id: Optional[int] = None,
    no_parent_only: bool = False,
) -> List[Filter]:
    """Filters for list_work_packages.

    Precedence: status_ids over overdue_only over active_only (blank
    status_ids sends no status filter); unassigned_only over assignee_id;
    overdue_only over due_before/due_after; no_parent_only over parent_id.
    """
    if status_ids:
        status_filter = any_of("status", status_ids)
    elif overdue_only:
        status_filter = OPEN
    else:
        status_filter = status(active_only)

    if unassigned_only:
        assignee_filter: Optional[Filter] = where("assignee", "!*")
    elif assignee_id:
        assignee_filter = where("assignee", "=", [assignee_id])
    else:
        assignee_filter = None

    if overdue_only:
        due_filter: Optional[Filter] = OVERDUE
    elif due_before or due_after:
        due_filter = between("dueDate", due_after, due_before)
    else:
        due_filter = None

    if no_parent_only:
        parent_filter: Optional[Filter] = where("parent", "!*")
    elif parent_id:
        parent_filter = where("parent", "=", [parent_id])
    else:
        parent_filter = None

    return [
        *compact(
            status_filter,
            assignee_filter,
            any_of("priority", priority_ids),
            any_of("type", type_ids),
            any_of("version", version_ids),
            due_filter,
            between("createdAt", created_after, None) if created_after else None,
            between("updatedAt", updated_after, None) if updated_after else None,
        ),
        *_percentage_filters(percentage_done_min, percentage_done_max),
        *compact(
            where("author", "=", [author_id]) if author_id else None,
            parent_filter,
        ),
    ]


def search_filters(query: str, active_only: bool = True) -> List[Filter]:
    """Filters for search_work_packages: subject or ID contains ``query``."""
    return [where("subjectOrId", "**", [query.strip()]), status(active_only)]


def _assignee(assignee_id: Optional[int]) -> Optional[Filter]:
    return where("assignee", "=", [assignee_id]) if assignee_id else None


def overdue_filters(
    assignee_id: Optional[int] = None,
    priority_ids: Optional[str] = None,
    type_ids: Optional[str] = None,
) -> List[Filter]:
    """Open work due before today."""
    return compact(
        OPEN,
        OVERDUE,
        _assignee(assignee_id),
        any_of("priority", priority_ids),
        any_of("type", type_ids),
    )


def due_soon_filters(
    days: int,
    today: date,
    assignee_id: Optional[int] = None,
    priority_ids: Optional[str] = None,
) -> List[Filter]:
    """Open work due from ``today`` up to ``days`` days later (both included)."""
    target = today + timedelta(days=days)
    return compact(
        OPEN,
        between("dueDate", today.isoformat(), target.isoformat()),
        _assignee(assignee_id),
        any_of("priority", priority_ids),
    )


def unassigned_filters(
    active_only: bool = True,
    priority_ids: Optional[str] = None,
    type_ids: Optional[str] = None,
) -> List[Filter]:
    """Work nobody is assigned to."""
    return compact(
        where("assignee", "!*"),
        status(active_only),
        any_of("priority", priority_ids),
        any_of("type", type_ids),
    )


def created_recently_filters(
    days: int,
    active_only: bool = True,
    assignee_id: Optional[int] = None,
    type_ids: Optional[str] = None,
) -> List[Filter]:
    """Work created in the last ``days`` days."""
    return compact(
        where("createdAt", "<t", [days]),
        status(active_only),
        _assignee(assignee_id),
        any_of("type", type_ids),
    )


def high_priority_filters(
    active_only: bool = True,
    assignee_id: Optional[int] = None,
    type_ids: Optional[str] = None,
) -> List[Filter]:
    """Work with the "High" priority."""
    return compact(
        where("priority", "=", [HIGH_PRIORITY_ID]),
        status(active_only),
        _assignee(assignee_id),
        any_of("type", type_ids),
    )


def nearly_complete_filters(
    min_percentage: int,
    active_only: bool = True,
    assignee_id: Optional[int] = None,
) -> List[Filter]:
    """Work at least ``min_percentage`` percent complete."""
    return compact(
        where("percentageDone", ">=", [min_percentage]),
        status(active_only),
        _assignee(assignee_id),
    )
