"""Notification tools: what's new for the API key's user (#55)."""

from typing import Annotated, Any, Literal, cast

from pydantic import BeforeValidator, Field

from openproject_mcp.api.errors import NotFound, ValidationError
from openproject_mcp.api.types import Collection
from openproject_mcp.api.types import Notification as SentNotification
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import notifications as notifications_mapping
from openproject_mcp.params import READ_ONLY, NonEmptyIdList, as_list
from openproject_mcp.registry import Area
from openproject_mcp.results.notifications import (
    MarkedNotifications,
    NotificationList,
)
from openproject_mcp.services import notifications as notification_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import after_write, tool_error
from openproject_mcp.utils.paging import MAX_PAGE_SIZE, check_paging, fetch_window

AREA = Area("notifications", "Notifications")

# The schema's form of notification_queries.REASONS (a test checks they match).
Reason = Literal[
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
]
Show = Literal["unread", "read", "all"]
_READ = {"unread": False, "read": True, "all": None}

# Reasons not every supported server filters by: said when it refuses one.
_REASON_NEEDS = {
    "dateAlert": "Before OpenProject 17.9, filtering by dateAlert needs its "
    "Enterprise plan.",
    "reminder": "Reminders came with OpenProject 15.2.",
}


def _reasons_arg(value: Any) -> Any:
    """Schema validation: a list, or the forms as_list reads as one; the date
    alerts' reason also in snake_case."""
    items = as_list(value)
    if not isinstance(items, list):
        return items
    return ["dateAlert" if item == "date_alert" else item for item in items]


@AREA.tool(annotations=READ_ONLY)
async def list_notifications(
    show: Annotated[
        Show,
        Field(
            description="Which ones: unread (the default), read, or all of them",
        ),
    ] = "unread",
    reasons: Annotated[
        list[Reason] | None,
        BeforeValidator(_reasons_arg),
        Field(
            description="Only notifications the user got for one of these "
            "reasons, e.g. ['mentioned', 'assigned']: responsible means they are "
            "accountable, processed a changed status, scheduled changed dates, "
            "dateAlert a date coming up or overdue. Omit for any reason.",
        ),
    ] = None,
    project_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Only notifications about this project's work packages "
            "(project ID); none are found for a project that doesn't exist. "
            "Omit for all projects.",
        ),
    ] = None,
    offset: Annotated[
        int,
        Field(
            ge=0,
            description="0-based index of the first notification to show; each "
            "answer gives the offset of the next page when there is one",
        ),
    ] = 0,
    page_size: Annotated[
        int,
        Field(ge=1, le=100, description="Number of notifications to show (1-100)"),
    ] = 20,
    client: OpenProjectClient = CLIENT,
) -> NotificationList:
    """List the notifications of the user the API key belongs to, newest
    first, a page at a time: what happened to work packages that concerns
    them, why they were told, and who did it.

    They are the ones in OpenProject's notification center, so with a shared
    API key they are that account's, not the person's asking. Listing them
    doesn't mark them as read. For what was written or changed, look up the
    activity ID in list_work_package_activities.

    Marking notifications takes them out of the unread (or read) list, and
    the ones after them move up. So page to the end before marking any, or
    list again from offset 0 afterwards: going on from the old offset skips
    some.
    """
    check_paging(offset=offset, page_size=page_size, most=MAX_PAGE_SIZE)
    filters = encode(
        notification_queries.list_filters(_READ[show], reasons, project_id)
    )
    try:
        result = await fetch_window(
            lambda page, size: client.get_notifications(
                filters=filters,
                sort_by=notification_queries.NEWEST_FIRST,
                offset=page,
                page_size=size,
            ),
            offset,
            page_size,
        )
    except ValidationError as e:
        needs = [_REASON_NEEDS[r] for r in reasons or () if r in _REASON_NEEDS]
        if not needs:
            raise
        raise tool_error(
            e, f"Failed to list notifications: {e}\n\n{' '.join(needs)}"
        ) from e
    # fetch_window keeps the collection's shape: a window of notifications.
    return notifications_mapping.notification_list(
        cast(Collection[SentNotification], result),
        offset,
        show=show,
        filtered_by=[
            name
            for name, given in (("reasons", reasons), ("project_id", project_id))
            if given
        ],
    )


@AREA.tool(annotations=None, failing="mark notifications")
async def mark_notifications_read(
    notification_ids: Annotated[
        NonEmptyIdList,
        Field(
            description="IDs of the notifications to mark (see "
            "list_notifications), up to 100. Pass this or mark_all.",
        ),
    ] = None,
    mark_all: Annotated[
        bool,
        Field(
            description="true marks every notification of the user, in all "
            "projects, also ones that were never listed. Only when the user "
            "asks for all of them.",
        ),
    ] = False,
    read: Annotated[
        bool,
        Field(description="true marks them as read (the default), false as unread"),
    ] = True,
    client: OpenProjectClient = CLIENT,
) -> MarkedNotifications:
    """Mark notifications of the user the API key belongs to as read, or as
    unread again (read=false): the ones named, or all with mark_all=true.

    The answer gives how many are unread afterwards. Marking one that is
    already in that state changes nothing. OpenProject leaves read
    notifications out of its email reminders. Marking all can't be undone as
    a whole: OpenProject doesn't keep which ones were unread before.
    """
    ids = notification_queries.marked_ids(notification_ids, mark_all)
    state = "read" if read else "unread"
    which = (
        "all notifications"
        if mark_all
        else f"notification{'s' if len(ids) > 1 else ''} "
        + ", ".join(f"#{i}" for i in ids)
    )
    # Never empty: the state is always in it.
    filters = encode(notification_queries.to_mark(ids, read)) or ""
    try:
        if read:
            await client.mark_notifications_read(filters)
        else:
            await client.mark_notifications_unread(filters)
    except ValidationError as e:
        if not notification_queries.refused_ids(e, ids):
            raise
        # OpenProject checks the IDs before it changes any. One that isn't the
        # user's is a 404 when it is asked for alone, so it is one here too.
        whose = "isn't" if len(ids) == 1 else "aren't all"
        raise NotFound(
            404,
            f"{which} {whose} this API key's user's, or no longer there. Nothing "
            "was changed. list_notifications (show='all') lists the user's own.",
        ) from e
    # OpenProject's answer is empty (204), so read back what it did.
    try:
        done = await notification_queries.in_state(client, ids, read) if ids else None
        unread = await client.get_notifications(
            filters=encode(notification_queries.list_filters(read=False)), page_size=1
        )
        result = notifications_mapping.marked_notifications(read, ids, done, unread)
    except Exception as e:
        raise after_write(
            e, f"marked {which} as {state}", "Check it with list_notifications"
        ) from e
    if result.notification_ids == []:
        raise NotFound(
            404,
            f"OpenProject accepted the change, but doesn't list {which} as "
            f"{state} now: the API key may not see the work package any more, or "
            "something else changed the notification since. Check it with "
            "list_notifications (show='all') before retrying.",
        )
    return result
