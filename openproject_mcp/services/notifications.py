"""Notification queries, and which notifications a change is about (#55)."""

from collections.abc import Sequence
from typing import Any

from openproject_mcp.arguments import InvalidArgument
from openproject_mcp.services.filters import (
    Filter,
    any_of,
    compact,
    encode,
    order_by,
    where,
)

NEWEST_FIRST = order_by(("id", "desc"))

# The reasons OpenProject 15-18 give a notification and filter by
# (Queries::Notifications::Filters::ReasonFilter, the same on all four; a test
# checks the recorded ones). Both kinds of date alert are dateAlert. Any other
# value is a 400 that names none of them.
REASONS = (
    "mentioned",
    "assigned",
    "responsible",
    "watched",
    "subscribed",
    "commented",
    "created",
    "processed",
    "prioritized",
    "scheduled",
    "dateAlert",
    "shared",
    "reminder",
)

# What one call marks by ID at most: they go into the request's address.
MOST_IDS = 100


def read_filter(read: bool) -> Filter:
    """Only read, or only unread, notifications."""
    return where("readIAN", "=", ["t" if read else "f"])


def list_filters(
    read: bool | None = None,
    reasons: Sequence[str] | None = None,
    project_id: int | None = None,
) -> list[Filter]:
    """The notifications list_notifications shows; None: whatever it is."""
    return compact(
        None if read is None else read_filter(read),
        any_of("reason", reasons),
        where("project", "=", [project_id]) if project_id else None,
    )


def marked_ids(notification_ids: Sequence[int] | None, mark_all: bool) -> list[int]:
    """The notifications a call names, each once; [] for all of them, which
    only ``mark_all`` says."""
    if notification_ids and mark_all:
        raise InvalidArgument(
            "pass notification_ids or mark_all=true, not both: mark_all marks "
            "every notification"
        )
    if not notification_ids and not mark_all:
        raise InvalidArgument(
            "say which notifications: pass notification_ids (see "
            "list_notifications), or mark_all=true for every one"
        )
    ids = list(dict.fromkeys(notification_ids or ()))
    if len(ids) > MOST_IDS:
        raise InvalidArgument(
            f"pass at most {MOST_IDS} notification_ids at a time (got {len(ids)})"
        )
    return ids


def to_mark(ids: Sequence[int], read: bool) -> list[Filter]:
    """What to mark: of ``ids``, or of all of them for none, only those in the
    other state.

    Never without the state: OpenProject keeps notifications it only emails
    (their read state is null), and an unfiltered change would give them one,
    so that they turn up in the user's list.
    """
    return compact(any_of("id", ids), read_filter(not read))


def marked(ids: Sequence[int], read: bool) -> list[Filter]:
    """Those of ``ids`` that are in the state asked for, to read them back."""
    return compact(any_of("id", ids), read_filter(read))


async def in_state(client: Any, ids: Sequence[int], read: bool) -> set[int]:
    """Which of ``ids`` are read, or unread, now.

    Page by page up to the total: the server may send fewer per page than it
    is asked for (its maximum page size is a setting).
    """
    found: set[int] = set()
    filters = encode(marked(ids, read))
    page = 1
    while True:
        result = await client.get_notifications(
            filters=filters, sort_by=NEWEST_FIRST, offset=page, page_size=MOST_IDS
        )
        batch = {n["id"] for n in result["_embedded"]["elements"]}
        if batch <= found:  # empty, or the server ignored the page number
            return found
        found |= batch
        if len(found) >= result["total"]:
            return found
        page += 1


def refused_ids(exc: Any, ids: Sequence[int]) -> bool:
    """Whether a refusal is about the IDs: OpenProject refuses the whole query
    (400, InvalidQuery) when one of them isn't a notification of the user."""
    return bool(ids) and exc.has("InvalidQuery")
