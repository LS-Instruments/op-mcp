"""Work package queries: tool parameters -> OpenProject filters (issue #43).

Pure functions, no I/O: the tools call them, send the result to the client
(``filters.encode``) and format the response. Invalid combinations raise
ValueError with a message for the user.
"""

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any

from openproject_mcp.services.filters import (
    OPEN,
    OVERDUE,
    Filter,
    any_of,
    between,
    compact,
    order_by,
    status,
    where,
)

# list_work_packages' sort_by values -> OpenProject attributes. The server
# sorts before paging, so the first page holds the first items of all that
# match, not of an arbitrary page (#124). "-" means descending.
SORT_FIELDS = {
    "due_date": "dueDate",
    "created_at": "createdAt",
    "updated_at": "updatedAt",
    "priority": "priority",
    "percentage_done": "percentageDone",
}


def sort_order(sort_by: str | None) -> str | None:
    """The ``sortBy`` value for a list_work_packages sort_by, or None."""
    if not sort_by:
        return None
    field = SORT_FIELDS.get(sort_by.removeprefix("-"))
    if field is None:
        raise ValueError(
            f"sort_by must be one of {', '.join(SORT_FIELDS)} (prefix - to reverse)"
        )
    return order_by((field, "desc" if sort_by.startswith("-") else "asc"))


def _percentage_filters(minimum: int | None, maximum: int | None) -> list[Filter]:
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
    # Neither bound matches a null percentageDone (progress not set), not
    # even >= 0; list_work_packages says so in its answer (#192).
    return compact(
        where("percentageDone", ">=", [minimum]) if minimum is not None else None,
        where("percentageDone", "<=", [maximum]) if maximum is not None else None,
    )


def list_filters(
    *,
    active_only: bool = True,
    status_ids: Sequence[int] | None = None,
    overdue_only: bool = False,
    assignee_id: int | None = None,
    unassigned_only: bool = False,
    priority_ids: Sequence[int] | None = None,
    type_ids: Sequence[int] | None = None,
    version_ids: Sequence[int] | None = None,
    due_before: str | None = None,
    due_after: str | None = None,
    due_within_days: int | None = None,
    created_after: str | None = None,
    created_within_days: int | None = None,
    updated_after: str | None = None,
    today: date | None = None,
    percentage_done_min: int | None = None,
    percentage_done_max: int | None = None,
    author_id: int | None = None,
    parent_id: int | None = None,
    no_parent_only: bool = False,
) -> list[Filter]:
    """Filters for list_work_packages.

    Precedence: status_ids over overdue_only over active_only (blank
    status_ids sends no status filter); unassigned_only over assignee_id;
    overdue_only over due_within_days over due_before/due_after;
    created_within_days over created_after; no_parent_only over parent_id.
    ``today`` (default: today) anchors due_within_days.

    no_parent_only adds no filter: OpenProject has none for "no parent" (see
    is_top_level), so the caller keeps the rows that pass is_top_level.
    """
    if status_ids:
        status_filter = any_of("status", status_ids)
    elif overdue_only:
        status_filter = OPEN
    else:
        status_filter = status(active_only)

    if unassigned_only:
        assignee_filter: Filter | None = where("assignee", "!*")
    elif assignee_id:
        assignee_filter = where("assignee", "=", [assignee_id])
    else:
        assignee_filter = None

    if overdue_only:
        due_filter: Filter | None = OVERDUE
    elif due_within_days is not None:
        start = today or date.today()
        end = start + timedelta(days=due_within_days)
        due_filter = between("dueDate", start.isoformat(), end.isoformat())
    elif due_before or due_after:
        due_filter = between("dueDate", due_after, due_before)
    else:
        due_filter = None

    parent_filter = (
        where("parent", "=", [parent_id]) if parent_id and not no_parent_only else None
    )

    return [
        *compact(
            status_filter,
            assignee_filter,
            any_of("priority", priority_ids),
            any_of("type", type_ids),
            any_of("version", version_ids),
            due_filter,
            # ">t-" N = "less than N days ago" (OpenProject rejects "<t" here)
            where("createdAt", ">t-", [created_within_days])
            if created_within_days is not None
            else between("createdAt", created_after, None)
            if created_after
            else None,
            between("updatedAt", updated_after, None) if updated_after else None,
        ),
        *_percentage_filters(percentage_done_min, percentage_done_max),
        *compact(
            where("author", "=", [author_id]) if author_id else None,
            parent_filter,
        ),
    ]


def is_top_level(work_package: Mapping[str, Any]) -> bool:
    """Whether a work package has no parent (its ``parent`` link has no href).

    list_work_packages(no_parent_only=True) keeps only these rows itself,
    because OpenProject can't filter for them (#173): its ``parent`` filter
    accepts only ``=`` and ``!`` on every supported version (14-17, checked
    in the server's filter schema and source), not ``!*`` ("none"), and
    ``!`` means "parent is not one of these", which also keeps children of
    any other parent. OpenProject renders a parent the caller can't see as a
    link without href (14-17), so its children count as top-level here.
    """
    parent = (work_package.get("_links") or {}).get("parent") or {}
    return not parent.get("href")


def search_filters(query: str, active_only: bool = True) -> list[Filter]:
    """Filters for search_work_packages: subject or ID contains ``query``."""
    return [where("subjectOrId", "**", [query.strip()]), status(active_only)]
