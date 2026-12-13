"""The results of the time-entries tools (tools/time_entries.py).

No hidden fields: the text prints only what the payload carries. An
entry's project, work package, user and activity are references built from
its links, whose titles name them (a list embeds nothing; a write's answer
embeds the same resources under the same names), and its date is printed as
OpenProject sends it (YYYY-MM-DD). Hours are decimal hours (ADR 0002, part
5, Units), from OpenProject's ISO 8601 durations ("PT1H30M" is 1.5).
"""

from datetime import date

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel


class TimeEntry(ResultModel):
    """Time logged in OpenProject, usually on a work package."""

    id: int = Field(
        description="Time entry ID: what update_time_entry and delete_time_entry "
        "take as time_entry_id."
    )
    hours: float | None = Field(
        description="Hours spent, in decimal hours (1.5 = 1h30); null while the "
        "entry's timer is running."
    )
    ongoing: bool = Field(
        description="true while the entry's timer is running: its hours are "
        "set when it stops. Only a write's answer holds one: OpenProject "
        "leaves such an entry out of list_time_entries."
    )
    spent_on: date = Field(description="The day the time was spent.")
    project: Ref = Field(
        description="The project the time is logged in (see list_projects)."
    )
    work_package: Ref | None = Field(
        description="The work package the time is logged on; null when it is "
        "logged on none: on OpenProject 15, time logged on the project alone; "
        "from 16 on, time logged on a meeting."
    )
    user: Ref = Field(description="Who the time is logged for.")
    activity: Ref | None = Field(
        description="The kind of work (see list_time_entry_activities); null "
        "when the entry has none."
    )
    comment: str | None = Field(
        description="Its comment, as plain text; null when it has none."
    )


class TimeEntryList(ResultModel):
    """The time entries that match list_time_entries' filters."""

    items: list[TimeEntry] = Field(description="The time entries.")
    total_hours: float = Field(
        description="The hours of the entries listed, added up (an entry whose "
        "timer is running counts as 0). When page.truncated is true, the total "
        "of these entries only."
    )
    page: Page = Field(description="Where these entries sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class CreatedTimeEntry(TimeEntry):
    """The time entry create_time_entry logged, as OpenProject returned it."""


class UpdatedTimeEntry(TimeEntry):
    """The time entry update_time_entry changed, as it is now."""


class DeletedTimeEntry(ResultModel):
    """The time entry delete_time_entry deleted."""

    id: int = Field(description="ID of the deleted time entry.")


class TimeEntryActivity(ResultModel):
    """A kind of work time can be logged as."""

    id: int = Field(
        description="Activity ID: what create_time_entry and update_time_entry "
        "take as activity_id."
    )
    name: str = Field(description="Its name, as OpenProject shows it.")
    is_default: bool = Field(
        description="true for the activity OpenProject proposes by default."
    )


class TimeEntryActivityList(ResultModel):
    """The time entry activities OpenProject allows on a work package, or in
    a project."""

    work_package_id: int | None = Field(
        description="The work package the activities are allowed on (a "
        "project-based ID given resolved to its numeric ID); null when they are "
        "listed for a project."
    )
    project_id: int | None = Field(
        description="The project the activities are allowed in; null when they "
        "are listed for a work package, which takes precedence."
    )
    items: list[TimeEntryActivity] = Field(description="The activities.")
    page: Page = Field(description="Where these activities sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")
