"""The user's notifications (``api.types.Notification``) as the notification
tools' results (#55)."""

from collections.abc import Sequence
from collections.abc import Set as AbstractSet

from openproject_mcp.api.types import Collection
from openproject_mcp.api.types import Notification as SentNotification
from openproject_mcp.mapping.base import (
    date_of,
    id_of_href,
    page_of_window,
    ref_of_link,
    timestamp_of,
)
from openproject_mcp.results import Notice
from openproject_mcp.results.notifications import (
    DateAlert,
    MarkedNotifications,
    Notification,
    NotificationList,
)

# The notice about notifications a call named that didn't change.
NOT_MARKED = "not_marked"
# The notice about an empty list that filters narrowed.
FILTERED = "filtered"

# A date alert's date, by the API's name -> as the work package tools name it.
_DATES = {"startDate": "start_date", "dueDate": "due_date"}


def _elements(result: Collection[SentNotification]) -> list[SentNotification]:
    return (result.get("_embedded") or {}).get("elements") or []


def _date_alert(sent: SentNotification) -> DateAlert | None:
    """OpenProject 15-18 send a detail for date alerts only, one each."""
    details = (sent.get("_embedded") or {}).get("details") or []
    if not details:
        return None
    name = details[0]["property"]
    return DateAlert(
        field=_DATES.get(name, name), value=date_of(details[0].get("value"))
    )


def notification(sent: SentNotification) -> Notification:
    """One notification, as list_notifications shows it."""
    links = sent.get("_links") or {}
    return Notification(
        id=sent["id"],
        read=sent["readIAN"],
        reason=sent["reason"],
        work_package=ref_of_link(links.get("resource")),
        project=ref_of_link(links.get("project")),
        actor=ref_of_link(links.get("actor")),
        activity_id=id_of_href((links.get("activity") or {}).get("href")),
        date_alert=_date_alert(sent),
        created_at=timestamp_of(sent.get("createdAt")),
    )


def notification_list(
    result: Collection[SentNotification],
    offset: int,
    *,
    show: str,
    filtered_by: Sequence[str] = (),
) -> NotificationList:
    """The page list_notifications read from ``offset`` (``fetch_window``).
    ``filtered_by`` are the parameters that narrowed the list: when nothing is
    left, a notice names them, so that "none" doesn't read as none at all."""
    page = page_of_window(result, offset)
    notices = []
    if filtered_by and not page.total:
        notices.append(
            Notice(
                code=FILTERED,
                field=filtered_by[0] if len(filtered_by) == 1 else None,
                message=f"Only notifications matching {' and '.join(filtered_by)} "
                "were looked for; there may be others.",
            )
        )
    return NotificationList(
        show=show,
        items=[notification(sent) for sent in _elements(result)],
        page=page,
        notices=notices,
    )


def marked_notifications(
    read: bool,
    ids: Sequence[int],
    found: AbstractSet[int] | None,
    unread: Collection[SentNotification],
) -> MarkedNotifications:
    """What mark_notifications_read did: ``found`` are those of ``ids`` that
    are in the state asked for now (None when all were marked), ``unread`` any
    page of the user's unread notifications, for its total."""
    done: list[int] | None = None
    notices = []
    if found is not None:
        done = [i for i in ids if i in found]
        missing = ", ".join(f"#{i}" for i in ids if i not in found)
        if missing:
            state = "read" if read else "unread"
            notices.append(
                Notice(
                    code=NOT_MARKED,
                    field="notification_ids",
                    message=f"Not {state} now: {missing}. OpenProject doesn't "
                    "list them any more, for example because the API key can't "
                    "see their work package now, or they changed again since.",
                )
            )
    return MarkedNotifications(
        read=read,
        notification_ids=done,
        unread_count=unread["total"],
        notices=notices,
    )
