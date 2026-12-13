"""The Markdown of the time-entries results (tools/time_entries.py).

The text carries every fact the structured content carries (ADR 0006, #277
area 3):

- hours as the JSON gives them, to every digit ("1.5", "0.33",
  "120.33333333333333" for 120 hours 20 minutes), each entry's and the
  total alike (the mapping reads them exactly: ``mapping.exact_hours_of``);
  an entry whose timer is running says so after its hours, which are null
  then ("none yet, its timer is running") instead of reading as 0 hours;
- in a list, the notices, the safety limit's warning and the footer, which
  says when the list is whole ("Showing 1-3 of 3 time entries total: the
  whole list"; "1 time entry" for one, #418) and gives an empty page past
  the end its total, although both lists are read whole today and send no
  notice;
- each entry names its project, work package, user and activity with their
  IDs ("CS Tasks (ID: 98)", "#37 Subject", "Ada Lovelace (ID: 5)"), and
  create_time_entry's and update_time_entry's confirmations name them as
  the list does, in the list's order;
- a work package the API key can't see reads "hidden (a work package you
  can't see)", as versions word a hidden project and attachments a hidden
  author.

Each value an entry prints is written in one place (``_hours``,
``_entry_hours``, ``_reference``), so a change to how one field is printed is one edit. A
list prints each name and comment on one line (#423); a confirmation prints
them as OpenProject sent them.
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    list_value,
    notices_block,
    one_line,
    pagination_footer,
    truncation_warning,
)
from openproject_mcp.results import Ref
from openproject_mcp.results.time_entries import (
    CreatedTimeEntry,
    DeletedTimeEntry,
    TimeEntry,
    TimeEntryActivity,
    TimeEntryActivityList,
    TimeEntryList,
    UpdatedTimeEntry,
)

NOUN = "time entries"
SINGULAR = "time entry"
ACTIVITIES = "time entry activities"
ACTIVITY = "time entry activity"
# The safety limit's warning says what that means for the total.
TOTALS_HINT = "Totals below cover only the entries shown; narrow the filters."
# After an entry's hours while its timer is running (they are null then, not
# 0: "none yet, its timer is running").
RUNNING = ", its timer is running"
# A reference the API key can't see (a work package, 17.6+): no ID, no name.
# Worded as versions word a hidden project and attachments a hidden author.
HIDDEN = {
    "Project": "hidden (a project you can't see)",
    "Work Package": "hidden (a work package you can't see)",
    "User": "hidden (a user you can't see)",
    "Activity": "hidden (an activity you can't see)",
}


def _hours(hours: float) -> str:
    """Hours as the JSON gives them, every digit ("1.5", "2.0",
    "0.3333333333333333"): the shortest decimal that reads back as the same
    float."""
    return repr(hours)


def _entry_hours(entry: TimeEntry) -> str:
    """An entry's hours (``_hours``), and whether its timer is running:
    "1.5"; "none yet, its timer is running" while it runs, when OpenProject
    sends no hours; "none" for no hours without a timer."""
    if entry.hours is None:
        hours = "none yet" if entry.ongoing else "none"
    else:
        hours = _hours(entry.hours)
    return hours + (RUNNING if entry.ongoing else "")


def _references(entry: TimeEntry) -> tuple[tuple[str, Ref | None], ...]:
    """What an entry names, labelled, in the order it names them."""
    return (
        ("Project", entry.project),
        ("Work Package", entry.work_package),
        ("User", entry.user),
        ("Activity", entry.activity),
    )


def _reference(label: str, ref: Ref | None, *, listed: bool) -> str | None:
    """The project, work package, user or activity, as a line's value: None
    (no line) for none, or for a reference without an ID whose name is
    blank; "hidden (a work package you can't see)", "hidden (a user you
    can't see)" and so on for one the API key can't see (``HIDDEN``); the name
    alone without an ID; else the work package as "#37 Subject", the others
    as "Name (ID: 5)", "Unknown" without a name. A list prints the name as
    it prints a name (``list_value``): on one line, since a subject or a
    user's name can hold a line break, which would start a line that reads
    as another entry (#423), and quoted when it could read as list syntax
    (#463)."""
    if ref is None:
        return None
    if ref.id is None and ref.name is None:
        return HIDDEN[label]
    name = (list_value(ref.name) if listed else ref.name) if ref.name else None
    if ref.id is None:
        return name or None
    if label == "Work Package":
        return f"#{ref.id}{f' {name}' if name else ''}"
    return f"{name or 'Unknown'} (ID: {ref.id})"


def _entry(entry: TimeEntry) -> str:
    """A time entry as list_time_entries shows it."""
    text = f"**Time Entry #{entry.id}**\n"
    text += f"  Hours: {_entry_hours(entry)}\n"
    text += f"  Date: {entry.spent_on}\n"
    for label, ref in _references(entry):
        value = _reference(label, ref, listed=True)
        if value is not None:
            text += f"  {label}: {value}\n"
    # On one line too, and none for a comment of whitespace only (#423).
    comment = one_line(entry.comment or "")
    if comment:
        text += f"  Comment: {comment}\n"
    return text + "\n"


@render.register
def _(result: TimeEntryList) -> str:
    footer = pagination_footer(result.page, NOUN, singular=SINGULAR)
    if not result.items:
        # An empty list, or an empty page of a longer one: the footer says
        # where the page is and how many entries the list holds in all.
        head = (
            "✅ No time entries on this page.\n" if footer else "No time entries found."
        )
        return head + footer + notices_block(result.notices)
    count = len(result.items)
    text = f"✅ **Found {count} time entr{'y' if count == 1 else 'ies'}:**\n\n"
    text += truncation_warning(result.page, NOUN, TOTALS_HINT)
    text += "".join(_entry(entry) for entry in result.items)
    text += f"**Total Hours**: {_hours(result.total_hours)}\n"
    return text + footer + notices_block(result.notices)


def _written(entry: TimeEntry) -> str:
    """What create_time_entry and update_time_entry confirm after the
    entry's ID: its hours, date, project, work package, user, activity and
    comment,
    in the list's order, the names and the comment as OpenProject sent
    them."""
    text = f"**Hours**: {_entry_hours(entry)}\n"
    text += f"**Date**: {entry.spent_on}\n"
    for label, ref in _references(entry):
        value = _reference(label, ref, listed=False)
        if value is not None:
            text += f"**{label}**: {value}\n"
    if entry.comment:
        text += f"**Comment**: {entry.comment}\n"
    return text


@render.register
def _(result: CreatedTimeEntry) -> str:
    text = "✅ Time entry created successfully!\n\n"
    return text + f"**ID**: #{result.id}\n" + _written(result)


@render.register
def _(result: UpdatedTimeEntry) -> str:
    return f"✅ Time entry #{result.id} updated successfully!\n\n" + _written(result)


@render.register
def _(result: DeletedTimeEntry) -> str:
    return f"✅ Time entry #{result.id} deleted successfully"


def _activity(activity: TimeEntryActivity) -> str:
    default = " (default)" if activity.is_default else ""
    # A name on one line: it can hold a line break (#423).
    return f"- **{list_value(activity.name)}** (ID: {activity.id}){default}\n"


@render.register
def _(result: TimeEntryActivityList) -> str:
    if result.work_package_id is not None:
        scope = f" for work package #{result.work_package_id}"
    elif result.project_id is not None:
        scope = f" in project #{result.project_id}"
    else:
        scope = ""
    text = f"✅ **Time entry activities{scope}:**\n\n"
    text += truncation_warning(result.page, ACTIVITIES)
    text += "".join(_activity(activity) for activity in result.items)
    footer = pagination_footer(result.page, ACTIVITIES, singular=ACTIVITY)
    return text + footer + notices_block(result.notices)
