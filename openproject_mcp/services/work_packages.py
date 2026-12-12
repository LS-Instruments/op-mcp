"""Work package queries: tool parameters -> OpenProject filters (issue #43).

Pure functions, no I/O: the tools call them, send the result to the client
(``filters.encode``) and format the response. A value the caller got wrong
raises ``InvalidArgument`` (a ``ValueError``) with a message for the caller:
the tool reports it as "Invalid input" (#275).
"""

from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta
from typing import Any

from openproject_mcp.arguments import InvalidArgument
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
        raise InvalidArgument(
            f"sort_by must be one of {', '.join(SORT_FIELDS)} (prefix - to reverse)"
        )
    return order_by((field, "desc" if sort_by.startswith("-") else "asc"))


def _percentage_split(
    minimum: int | None, maximum: int | None
) -> tuple[Filter | None, int | None]:
    """The percentageDone filter to send, and a maximum to enforce client-side.

    OpenProject keeps only the last of several filters with the same name
    (checked on 17.9.8: ``>= 20`` then ``<= 80`` behaves like ``<= 80``
    alone), and its percentageDone filter has no range operator (only ``=``,
    ``!``, ``>=``, ``<=``, ``*``, ``!*``), so a range can't be sent as two
    filters (#228). Instead:

    - min == max: one ``=`` filter;
    - min == 0: ``<= max`` alone (``>= 0`` only leaves out unset progress,
      which ``<= max`` leaves out too);
    - max == 100: ``>= min`` alone (progress never exceeds 100);
    - otherwise ``>= min`` is sent and ``<= max`` is returned, for the caller
      to apply while paging (percentage_check). The minimum goes to the
      server because it is what usually excludes the most rows: work not yet
      started (0%) is typically the largest group of open work, and ``>= min``
      drops it before it is read, where ``<= max`` would read it all only to
      throw it away.

    No filter matches a null percentageDone (progress not set), not even
    ``>= 0``; list_work_packages says so in its answer (#192).
    """
    for name, value in (
        ("percentage_done_min", minimum),
        ("percentage_done_max", maximum),
    ):
        if value is not None and not 0 <= value <= 100:
            raise InvalidArgument(f"{name} must be between 0 and 100")
    if minimum is not None and maximum is not None:
        if minimum > maximum:
            raise InvalidArgument(
                "percentage_done_min cannot be greater than percentage_done_max"
            )
        if minimum == maximum:
            return where("percentageDone", "=", [minimum]), None
        if minimum == 0:
            return where("percentageDone", "<=", [maximum]), None
        if maximum == 100:
            return where("percentageDone", ">=", [minimum]), None
        return where("percentageDone", ">=", [minimum]), maximum
    if minimum is not None:
        return where("percentageDone", ">=", [minimum]), None
    if maximum is not None:
        return where("percentageDone", "<=", [maximum]), None
    return None, None


def percentage_check(
    minimum: int | None, maximum: int | None
) -> Callable[[Mapping[str, Any]], bool] | None:
    """The percentage condition list_work_packages must apply itself, or None.

    Not None only when both bounds are given and OpenProject can't apply
    both (see _percentage_split): then list_filters sends ``>= minimum`` and
    the rows must also pass this test (progress at most ``maximum``).
    Raises InvalidArgument for invalid bounds, like list_filters.
    """
    _, limit = _percentage_split(minimum, maximum)
    if limit is None:
        return None

    def at_most(work_package: Mapping[str, Any]) -> bool:
        done = work_package.get("percentageDone")
        return isinstance(done, int | float) and done <= limit

    return at_most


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
    category_ids: Sequence[int] | None = None,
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

    Precedence: status_ids over overdue_only over active_only. Given but
    empty (``[]``, or a blank string such as ``" , "``), status_ids sends no
    status filter at all; None (omitted) leaves the choice to overdue_only and
    active_only (#314). unassigned_only over assignee_id;
    overdue_only over due_within_days over due_before/due_after;
    created_within_days over created_after; no_parent_only over parent_id.
    ``today`` (default: today) anchors due_within_days.

    no_parent_only adds no filter: OpenProject has none for "no parent" (see
    is_top_level), so the caller keeps the rows that pass is_top_level.
    Likewise, a percentage range sends at most one percentageDone filter;
    the caller keeps the rows that pass percentage_check, if it isn't None.
    """
    if status_ids is not None:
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
            # "category" takes =, !, * and !* on 15-18 (#571); "=" here.
            any_of("category", category_ids),
            due_filter,
            # ">t-" N = "less than N days ago" (OpenProject rejects "<t" here)
            where("createdAt", ">t-", [created_within_days])
            if created_within_days is not None
            else between("createdAt", created_after, None)
            if created_after
            else None,
            between("updatedAt", updated_after, None) if updated_after else None,
        ),
        *compact(
            _percentage_split(percentage_done_min, percentage_done_max)[0],
            where("author", "=", [author_id]) if author_id else None,
            parent_filter,
        ),
    ]


def is_top_level(work_package: Mapping[str, Any]) -> bool:
    """Whether a work package has no parent (its ``parent`` link has no href).

    list_work_packages(no_parent_only=True) keeps only these rows itself,
    because OpenProject can't filter for them (#173): its ``parent`` filter
    accepts only ``=`` and ``!`` on every supported version (15-18, checked
    in the server's filter schema and source), not ``!*`` ("none"), and
    ``!`` means "parent is not one of these", which also keeps children of
    any other parent. OpenProject renders a parent the caller can't see as a
    link without href (15-18), so its children count as top-level here.
    """
    parent = (work_package.get("_links") or {}).get("parent") or {}
    return not parent.get("href")


def search_filters(query: str, active_only: bool = True) -> list[Filter]:
    """Filters for search_work_packages: subject or ID contains ``query``,
    without its surrounding spaces. A blank query raises ``InvalidArgument``."""
    text = query.strip()
    if not text:
        raise InvalidArgument("Search query cannot be empty")
    return [where("subjectOrId", "**", [text]), status(active_only)]
