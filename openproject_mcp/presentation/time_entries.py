"""The Markdown of the time-entries results (tools/time_entries.py).

The text is the one the tools wrote before they returned result models,
byte for byte (ADR 0002, part 6): ``tests/test_cov_time_entries.py`` and
``tests/contract/test_contract.py`` compare it with ``utils.formatting``'s
time-entry formatters. What it doesn't say yet that the structured content
carries, the parity check lists in ``tests/parity_lists.py`` (GAPS), for
the area's parity text pull request (ADR 0006, Q7 (b1)).

Each value an entry prints is written in one place (``_hours``, ``_ref``,
``_entry``), so a change to how one field is printed is one edit.
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import truncation_warning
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
# The safety limit's warning says what that means for the total.
TOTALS_HINT = "Totals below cover only the entries shown; narrow the filters."


def _hours(hours: float | None) -> str:
    """Hours to two decimals ("1.5", "0.33"); 0.0 for an entry whose timer is
    running (null), as 1.x printed it. Both differ from the JSON: recorded
    gaps for the area's parity text pull request (tests/parity_lists.py,
    the hours gaps)."""
    return str(round(hours or 0.0, 2))


def _ref(label: str, ref: Ref | None) -> str:
    """A listed entry's work package, user or activity line: none without
    one; "one you can't see (undisclosed)" for one the API key can't see; the
    name alone without an ID; else the work package as "#37 Subject", the
    others as "Name (ID: 5)", "Unknown" without a name."""
    if ref is None:
        return ""
    if ref.id is None and ref.name is None:
        return f"  {label}: one you can't see (undisclosed)\n"
    if ref.id is None:
        return f"  {label}: {ref.name}\n"
    if label == "Work Package":
        return f"  {label}: #{ref.id}{f' {ref.name}' if ref.name else ''}\n"
    return f"  {label}: {ref.name or 'Unknown'} (ID: {ref.id})\n"


def _entry(entry: TimeEntry) -> str:
    """A time entry as list_time_entries shows it."""
    text = f"**Time Entry #{entry.id}**\n"
    text += f"  Hours: {_hours(entry.hours)}\n"
    text += f"  Date: {entry.spent_on}\n"
    text += _ref("Work Package", entry.work_package)
    text += _ref("User", entry.user)
    text += _ref("Activity", entry.activity)
    if entry.comment:
        text += f"  Comment: {entry.comment}\n"
    return text + "\n"


@render.register
def _(result: TimeEntryList) -> str:
    if not result.items:
        return "No time entries found."
    count = len(result.items)
    text = f"✅ **Found {count} time entr{'y' if count == 1 else 'ies'}:**\n\n"
    text += truncation_warning(result.page, NOUN, TOTALS_HINT)
    text += "".join(_entry(entry) for entry in result.items)
    return text + f"**Total Hours**: {_hours(result.total_hours)}\n"


@render.register
def _(result: CreatedTimeEntry) -> str:
    text = "✅ Time entry created successfully!\n\n"
    text += f"**ID**: #{result.id}\n"
    text += f"**Hours**: {_hours(result.hours)}\n"
    text += f"**Date**: {result.spent_on}\n"
    if result.work_package is not None:
        text += f"**Work Package**: {result.work_package.name or 'Unknown'}\n"
    if result.activity is not None:
        text += f"**Activity**: {result.activity.name or 'Unknown'}\n"
    text += f"**User**: {result.user.name or 'Unknown'}\n"
    if result.comment:
        text += f"**Comment**: {result.comment}\n"
    return text


@render.register
def _(result: UpdatedTimeEntry) -> str:
    text = f"✅ Time entry #{result.id} updated successfully!\n\n"
    text += f"**Hours**: {_hours(result.hours)}\n"
    text += f"**Date**: {result.spent_on}\n"
    if result.activity is not None:
        text += f"**Activity**: {result.activity.name or 'Unknown'}\n"
    if result.comment:
        text += f"**Comment**: {result.comment}\n"
    return text


@render.register
def _(result: DeletedTimeEntry) -> str:
    return f"✅ Time entry #{result.id} deleted successfully"


def _activity(activity: TimeEntryActivity) -> str:
    default = " (default)" if activity.is_default else ""
    return f"- **{activity.name}** (ID: {activity.id}){default}\n"


@render.register
def _(result: TimeEntryActivityList) -> str:
    if result.work_package_id is not None:
        scope = f" for work package #{result.work_package_id}"
    elif result.project_id is not None:
        scope = f" in project #{result.project_id}"
    else:
        scope = ""
    text = f"✅ **Time entry activities{scope}:**\n\n"
    return text + "".join(_activity(activity) for activity in result.items)
