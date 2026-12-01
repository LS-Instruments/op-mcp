"""Time entry management tools for time tracking."""

import re
from typing import Optional
from pydantic import Field
from src import compat
from src.server import mcp, get_client
from src.utils.paging import truncation_warning
from src.utils.inputs import CoercibleModel
from src.utils.formatting import format_success, format_error


# OpenProject returns a time entry's ``hours`` as an ISO-8601 duration
# string (e.g. "PT4H", "PT1H30M"), not a number.
_ISO8601_DURATION = re.compile(
    r"^P(?:([\d.]+)D)?(?:T(?:([\d.]+)H)?(?:([\d.]+)M)?(?:([\d.]+)S)?)?$"
)


def _hours_to_float(value) -> float:
    """Convert an OpenProject duration to a number of hours.

    Time-entry ``hours`` come back as an ISO-8601 duration string such as
    ``"PT4H"`` or ``"PT1H30M"``. Returns ``0.0`` for missing/empty or
    unparseable values so one malformed entry can't break the whole
    listing; numeric values pass through unchanged.
    """
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    match = _ISO8601_DURATION.match(str(value).strip())
    if not match:
        return 0.0
    days, hours, minutes, seconds = (float(g) if g else 0.0 for g in match.groups())
    return days * 24 + hours + minutes / 60 + seconds / 3600


class CreateTimeEntryInput(CoercibleModel):
    """Input model for creating time entries."""
    work_package_id: int = Field(..., description="Work package ID", gt=0)
    hours: float = Field(..., description="Hours spent", gt=0)
    spent_on: str = Field(..., description="Date spent (YYYY-MM-DD)")
    activity_id: int = Field(..., description="Activity ID; list the allowed ones with list_time_entry_activities(work_package_id=...)", gt=0)
    comment: Optional[str] = Field(None, description="Optional comment")
    user_id: Optional[int] = Field(
        None,
        gt=0,
        description="Log the time on behalf of this user (defaults to the "
        "authenticated user). Requires the 'Log time for other users' project "
        "permission; the target user must be a project member.",
    )


class UpdateTimeEntryInput(CoercibleModel):
    """Input model for updating time entries."""
    time_entry_id: int = Field(..., description="Time entry ID to update", gt=0)
    hours: Optional[float] = Field(None, description="New hours spent", gt=0)
    spent_on: Optional[str] = Field(None, description="New date (YYYY-MM-DD)")
    activity_id: Optional[int] = Field(None, description="New activity ID", gt=0)
    comment: Optional[str] = Field(None, description="New comment")


@mcp.tool
async def list_time_entries(
    work_package_id: Optional[int] = None,
    user_id: Optional[int] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None
) -> str:
    """List time entries with optional filters.

    Args:
        work_package_id: Optional filter by work package
        user_id: Optional filter by user
        from_date: Optional start date (YYYY-MM-DD)
        to_date: Optional end date (YYYY-MM-DD)

    Returns:
        List of time entries
    """
    try:
        client = get_client()

        import json
        filters = []
        if user_id:
            filters.append({"user_id": {"operator": "=", "values": [str(user_id)]}})
        if from_date or to_date:
            # spent_on is a date filter: it takes the "between" operator (<>d)
            # with [from, to]; an empty bound leaves that side open.
            filters.append(
                {
                    "spent_on": {
                        "operator": "<>d",
                        "values": [from_date or "", to_date or ""],
                    }
                }
            )

        if work_package_id:
            # The work package filter differs by OpenProject version (entity_*
            # on 16+, work_package on 14-15); src/compat.py picks the right one.
            result = await compat.get_time_entries_for_work_package(
                client, work_package_id, filters
            )
        else:
            result = await client.get_time_entries(json.dumps(filters) if filters else None)
        entries = result.get("_embedded", {}).get("elements", [])

        if not entries:
            return "No time entries found."

        text = f"✅ **Found {len(entries)} time entr{'y' if len(entries) == 1 else 'ies'}:**\n\n"
        text += truncation_warning(
            result,
            "time entries",
            "Totals below cover only the entries shown; narrow the filters.",
        )
        total_hours = 0.0

        for entry in entries:
            hours = _hours_to_float(entry.get("hours"))
            text += f"**Time Entry #{entry.get('id', 'N/A')}**\n"
            text += f"  Hours: {round(hours, 2)}\n"
            text += f"  Date: {entry.get('spentOn', 'N/A')}\n"

            embedded = entry.get("_embedded", {})
            if "workPackage" in embedded:
                text += f"  Work Package: {embedded['workPackage'].get('subject', 'Unknown')}\n"
            if "user" in embedded:
                text += f"  User: {embedded['user'].get('name', 'Unknown')}\n"
            if "activity" in embedded:
                text += f"  Activity: {embedded['activity'].get('name', 'Unknown')}\n"

            if entry.get('comment', {}).get('raw'):
                text += f"  Comment: {entry['comment']['raw']}\n"

            total_hours += hours
            text += "\n"

        text += f"**Total Hours**: {round(total_hours, 2)}\n"

        return text

    except Exception as e:
        return format_error(f"Failed to list time entries: {str(e)}")


@mcp.tool
async def create_time_entry(input: CreateTimeEntryInput) -> str:
    """Create a new time entry for a work package.

    Activity IDs differ per instance and project: get the allowed ones with
    list_time_entry_activities(work_package_id=...).

    Args:
        input: Time entry data including work_package_id, hours, date, activity,
            optional comment, and optional user_id (log on behalf of another user).

    Note:
        Setting user_id requires the authenticated user to hold the "Log time for
        other users" project permission and the target to be a project member;
        otherwise OpenProject returns a 403/422 error (surfaced as a clear message).

    Returns:
        Success message with created time entry details

    Example:
        {
            "work_package_id": 123,
            "hours": 2.5,
            "spent_on": "2025-01-15",
            "activity_id": 3,
            "comment": "Implemented feature X"
        }
    """
    try:
        client = get_client()

        data = {
            "work_package_id": input.work_package_id,
            "hours": str(input.hours),
            "spent_on": input.spent_on,
            "activity_id": input.activity_id,
        }

        if input.comment:
            data["comment"] = input.comment
        if input.user_id is not None:
            data["user_id"] = input.user_id

        result = await client.create_time_entry(data)

        text = format_success("Time entry created successfully!\n\n")
        text += f"**ID**: #{result.get('id', 'N/A')}\n"
        text += f"**Hours**: {result.get('hours', 0)}\n"
        text += f"**Date**: {result.get('spentOn', 'N/A')}\n"

        embedded = result.get("_embedded", {})
        if "workPackage" in embedded:
            text += f"**Work Package**: {embedded['workPackage'].get('subject', 'Unknown')}\n"
        if "activity" in embedded:
            text += f"**Activity**: {embedded['activity'].get('name', 'Unknown')}\n"
        if "user" in embedded:
            text += f"**User**: {embedded['user'].get('name', 'Unknown')}\n"

        if result.get('comment', {}).get('raw'):
            text += f"**Comment**: {result['comment']['raw']}\n"

        return text

    except Exception as e:
        return format_error(f"Failed to create time entry: {str(e)}")


@mcp.tool
async def update_time_entry(input: UpdateTimeEntryInput) -> str:
    """Update an existing time entry.

    Args:
        input: Time entry update data including time_entry_id and fields to update

    Returns:
        Success message with updated time entry details
    """
    try:
        client = get_client()

        update_data = {}

        if input.hours is not None:
            update_data["hours"] = str(input.hours)
        if input.spent_on is not None:
            update_data["spent_on"] = input.spent_on
        if input.activity_id is not None:
            update_data["activity_id"] = input.activity_id
        if input.comment is not None:
            update_data["comment"] = input.comment

        if not update_data:
            return format_error("No fields provided to update")

        result = await client.update_time_entry(input.time_entry_id, update_data)

        text = format_success(f"Time entry #{input.time_entry_id} updated successfully!\n\n")
        text += f"**Hours**: {result.get('hours', 0)}\n"
        text += f"**Date**: {result.get('spentOn', 'N/A')}\n"

        embedded = result.get("_embedded", {})
        if "activity" in embedded:
            text += f"**Activity**: {embedded['activity'].get('name', 'Unknown')}\n"

        if result.get('comment', {}).get('raw'):
            text += f"**Comment**: {result['comment']['raw']}\n"

        return text

    except Exception as e:
        return format_error(f"Failed to update time entry: {str(e)}")


@mcp.tool
async def delete_time_entry(time_entry_id: int) -> str:
    """Delete a time entry.

    Args:
        time_entry_id: ID of the time entry to delete

    Returns:
        Success or error message
    """
    try:
        client = get_client()

        success = await client.delete_time_entry(time_entry_id)

        if success:
            return format_success(f"Time entry #{time_entry_id} deleted successfully")
        else:
            return format_error(f"Failed to delete time entry #{time_entry_id}")

    except Exception as e:
        return format_error(f"Failed to delete time entry: {str(e)}")


@mcp.tool
async def list_time_entry_activities(
    work_package_id: Optional[int] = None,
    project_id: Optional[int] = None,
) -> str:
    """List the time entry activities OpenProject allows, with their IDs.

    Activities are configured per instance and can be enabled per project, so
    pass the work package (or project) the time will be logged on to get the
    exact list. Use the IDs as activity_id in create_time_entry/update_time_entry.

    Args:
        work_package_id: Work package the time will be logged on (most precise)
        project_id: Project the time will be logged in (if no work package)

    Returns:
        Allowed activities with their IDs, or an explanation if none are listed
    """
    try:
        client = get_client()
        activities = await client.get_time_entry_activities(
            work_package_id=work_package_id, project_id=project_id
        )

        if not activities:
            if not (work_package_id or project_id):
                return format_error(
                    "OpenProject lists time entry activities per project. Pass the "
                    "work_package_id (or project_id) the time will be logged on."
                )
            return format_error(
                "No time entry activities are enabled for this "
                + ("work package's project." if work_package_id else "project.")
            )

        scope = (
            f" for work package #{work_package_id}" if work_package_id
            else f" in project #{project_id}" if project_id else ""
        )
        text = f"✅ **Time entry activities{scope}:**\n\n"
        for activity in activities:
            text += f"- **{activity.get('name', 'Unnamed')}** (ID: {activity.get('id', 'N/A')})"
            if activity.get("default") or activity.get("isDefault"):
                text += " (default)"
            text += "\n"
        return text

    except Exception as e:
        return format_error(f"Failed to list time entry activities: {str(e)}")
