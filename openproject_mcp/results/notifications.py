"""The results of the notification tools (tools/notifications.py, #55).

A notification tells the API key's user that something happened to a work
package. The tools publish which, why, who caused it and where to read more;
the change itself is in the work package's activities. No hidden fields.
"""

from datetime import date, datetime

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel


class DateAlert(ResultModel):
    """The date a date alert is about."""

    field: str = Field(
        description="Which date of the work package: start_date, due_date, or "
        "date for a milestone."
    )
    value: date | None = Field(
        description="That date as it is now; null when it isn't set any more."
    )


class Notification(ResultModel):
    """A notification of the API key's user."""

    id: int = Field(
        description="Notification ID: what mark_notifications_read takes in "
        "notification_ids."
    )
    read: bool = Field(description="Whether the user has read it.")
    reason: str = Field(
        description="Why the user got it: mentioned, assigned, responsible (they "
        "are accountable), watched, subscribed, commented, created, processed "
        "(status changed), prioritized, scheduled (dates changed), dateAlert, "
        "shared or reminder. New reasons may be added."
    )
    work_package: Ref | None = Field(
        description="The work package it is about; its name is the subject."
    )
    project: Ref | None = Field(description="The work package's project.")
    actor: Ref | None = Field(
        description="Who caused it; null for a date alert or a reminder."
    )
    activity_id: int | None = Field(
        description="The entry of the work package's history it is about (see "
        "list_work_package_activities); null when there is none."
    )
    date_alert: DateAlert | None = Field(
        description="The date it warns about; null unless the reason is dateAlert."
    )
    created_at: datetime | None = Field(description="When it was made.")


class NotificationList(ResultModel):
    """Notifications of the API key's user, newest first."""

    show: str = Field(
        description="Which notifications were asked for: unread, read or all."
    )
    items: list[Notification] = Field(description="The notifications.")
    page: Page = Field(description="Where these notifications sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class MarkedNotifications(ResultModel):
    """What mark_notifications_read marked, read back from OpenProject, which
    doesn't say it itself."""

    read: bool = Field(
        description="What they were marked as: true for read, false for unread."
    )
    notification_ids: list[int] | None = Field(
        description="The notifications named in the call that are read, or "
        "unread, now; null when all were marked."
    )
    unread_count: int = Field(
        description="How many unread notifications the user has now, in all projects."
    )
    notices: list[Notice] = Field(description="What to know about this answer.")
