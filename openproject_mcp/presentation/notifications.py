"""The Markdown of the notification results (tools/notifications.py, #55).

Each notification starts with the work package it is about, then why the user
got it and whether it is read, who caused it, and its own ID. Each ID is
labelled, since a list's first one would read as the notification's. Subjects and
names are other people's text: on one line, and quoted where they could read
as list syntax (#423, #463).
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    list_value,
    notices_block,
    pagination_footer,
    sent_time,
    truncation_warning,
)
from openproject_mcp.results import Ref
from openproject_mcp.results.notifications import (
    MarkedNotifications,
    Notification,
    NotificationList,
)

NOUN = "notifications"
SINGULAR = "notification"


def _reference(ref: Ref | None, unknown: str, *, bold: bool = False) -> str:
    """A name and its ID ("Optics lab (ID: 7)"); ``unknown`` without a name."""
    name = list_value(ref.name) if ref is not None and ref.name else unknown
    if bold:
        name = f"**{name}**"
    if ref is None:
        return name
    return name if ref.id is None else f"{name} (ID: {ref.id})"


def _asked_for(show: str, noun: str) -> str:
    """The notifications asked for, as they are counted: "unread
    notifications", or without a word for all of them."""
    return noun if show == "all" else f"{show} {noun}"


def _notification(item: Notification) -> str:
    text = f"- Work package: {_reference(item.work_package, 'Unknown', bold=True)}\n"
    text += f"  Reason: {item.reason}, {'read' if item.read else 'unread'}\n"
    if item.date_alert is not None:
        value = item.date_alert.value
        text += f"  Date: {item.date_alert.field} {value or 'not set'}\n"
    if item.actor is not None:
        text += f"  From: {_reference(item.actor, 'Unknown user')}\n"
    text += f"  Project: {_reference(item.project, 'Unknown project')}\n"
    if item.activity_id is not None:
        text += f"  Activity ID: {item.activity_id}\n"
    created = sent_time(item.created_at) if item.created_at else "Unknown"
    return text + f"  Notification ID: {item.id}, created {created}\n"


@render.register
def _(result: NotificationList) -> str:
    noun = _asked_for(result.show, NOUN)
    singular = _asked_for(result.show, SINGULAR)
    footer = pagination_footer(result.page, noun, singular=singular)
    end = footer + notices_block(result.notices)
    if not result.items:
        # An empty list, or a page past the end of a longer one: the footer
        # then says so, with the total.
        return (
            f"✅ No {noun} on this page.\n" if footer else f"✅ No {noun} found."
        ) + end
    text = f"🔔 **Notifications ({result.show}), newest first:**\n\n"
    text += truncation_warning(result.page, noun, singular=singular)
    return text + "\n".join(map(_notification, result.items)) + end


@render.register
def _(result: MarkedNotifications) -> str:
    state = "read" if result.read else "unread"
    if result.notification_ids is None:
        text = f"✅ Marked all {NOUN} as {state}\n"
    else:
        ids = ", ".join(f"#{i}" for i in result.notification_ids)
        noun = SINGULAR if len(result.notification_ids) == 1 else NOUN
        text = f"✅ Marked as {state}: {noun} {ids}\n"
    text += f"   Unread notifications now: {result.unread_count}\n"
    return text + notices_block(result.notices)
