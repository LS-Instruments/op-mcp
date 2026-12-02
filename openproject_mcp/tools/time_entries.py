"""Time entry management tools for time tracking."""

from typing import Annotated, Any

from pydantic import Field

from openproject_mcp import compat
from openproject_mcp.server import get_client, mcp
from openproject_mcp.services import time_entries as time_entry_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    UNAVAILABLE,
    failure,
    invalid_input,
    tool_error,
)
from openproject_mcp.utils.durations import hours_to_float
from openproject_mcp.utils.formatting import format_success
from openproject_mcp.utils.paging import truncation_warning


@mcp.tool(output_schema=None)
async def list_time_entries(
    work_package_id: int | None = None,
    user_id: int | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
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

        filters = time_entry_queries.list_filters(user_id, from_date, to_date)

        if work_package_id:
            # The work package filter differs by OpenProject version (entity_*
            # on 16+, work_package on 14-15); openproject_mcp/compat.py picks the right one.
            result = await compat.get_time_entries_for_work_package(
                client, work_package_id, filters
            )
        else:
            result = await client.get_time_entries(encode(filters))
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
            hours = hours_to_float(entry.get("hours"))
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

            if entry.get("comment", {}).get("raw"):
                text += f"  Comment: {entry['comment']['raw']}\n"

            total_hours += hours
            text += "\n"

        text += f"**Total Hours**: {round(total_hours, 2)}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list time entries: {str(e)}") from e


@mcp.tool(output_schema=None)
async def create_time_entry(
    work_package_id: Annotated[int, Field(description="Work package ID", gt=0)],
    hours: Annotated[float, Field(description="Hours spent", gt=0)],
    spent_on: Annotated[str, Field(description="Date spent (YYYY-MM-DD)")],
    activity_id: Annotated[
        int,
        Field(
            description="Activity ID; list the allowed ones with list_time_entry_activities(work_package_id=...)",
            gt=0,
        ),
    ],
    comment: Annotated[str | None, Field(description="Optional comment")] = None,
    user_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Log the time on behalf of this user (defaults to the "
            "authenticated user). Requires the 'Log time for other users' project "
            "permission; the target user must be a project member.",
        ),
    ] = None,
) -> str:
    """Create a new time entry for a work package.

    Activity IDs differ per instance and project: get the allowed ones with
    list_time_entry_activities(work_package_id=...).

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
            "work_package_id": work_package_id,
            "hours": str(hours),
            "spent_on": spent_on,
            "activity_id": activity_id,
        }

        if comment:
            data["comment"] = comment
        if user_id is not None:
            data["user_id"] = user_id

        result = await client.create_time_entry(data)

        text = format_success("Time entry created successfully!\n\n")
        text += f"**ID**: #{result.get('id', 'N/A')}\n"
        text += f"**Hours**: {round(hours_to_float(result.get('hours')), 2)}\n"
        text += f"**Date**: {result.get('spentOn', 'N/A')}\n"

        embedded = result.get("_embedded", {})
        if "workPackage" in embedded:
            text += f"**Work Package**: {embedded['workPackage'].get('subject', 'Unknown')}\n"
        if "activity" in embedded:
            text += f"**Activity**: {embedded['activity'].get('name', 'Unknown')}\n"
        if "user" in embedded:
            text += f"**User**: {embedded['user'].get('name', 'Unknown')}\n"

        if result.get("comment", {}).get("raw"):
            text += f"**Comment**: {result['comment']['raw']}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to create time entry: {str(e)}") from e


@mcp.tool(output_schema=None)
async def update_time_entry(
    time_entry_id: Annotated[int, Field(description="Time entry ID to update", gt=0)],
    hours: Annotated[float | None, Field(description="New hours spent", gt=0)] = None,
    spent_on: Annotated[str | None, Field(description="New date (YYYY-MM-DD)")] = None,
    activity_id: Annotated[
        int | None, Field(description="New activity ID", gt=0)
    ] = None,
    comment: Annotated[str | None, Field(description="New comment")] = None,
) -> str:
    """Update an existing time entry.

    Returns:
        Success message with updated time entry details
    """
    try:
        client = get_client()

        update_data: dict[str, Any] = {}

        if hours is not None:
            update_data["hours"] = str(hours)
        if spent_on is not None:
            update_data["spent_on"] = spent_on
        if activity_id is not None:
            update_data["activity_id"] = activity_id
        if comment is not None:
            update_data["comment"] = comment

        if not update_data:
            raise invalid_input("No fields provided to update")

        result = await client.update_time_entry(time_entry_id, update_data)

        text = format_success(f"Time entry #{time_entry_id} updated successfully!\n\n")
        text += f"**Hours**: {round(hours_to_float(result.get('hours')), 2)}\n"
        text += f"**Date**: {result.get('spentOn', 'N/A')}\n"

        embedded = result.get("_embedded", {})
        if "activity" in embedded:
            text += f"**Activity**: {embedded['activity'].get('name', 'Unknown')}\n"

        if result.get("comment", {}).get("raw"):
            text += f"**Comment**: {result['comment']['raw']}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to update time entry: {str(e)}") from e


@mcp.tool(output_schema=None)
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
            raise failure(
                OPENPROJECT_ERROR, f"Failed to delete time entry #{time_entry_id}"
            )

    except Exception as e:
        raise tool_error(e, f"Failed to delete time entry: {str(e)}") from e


@mcp.tool(output_schema=None)
async def list_time_entry_activities(
    work_package_id: int | None = None,
    project_id: int | None = None,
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
                raise invalid_input(
                    "OpenProject lists time entry activities per project. Pass the "
                    "work_package_id (or project_id) the time will be logged on."
                )
            raise failure(
                UNAVAILABLE,
                "No time entry activities are enabled for this "
                + ("work package's project." if work_package_id else "project."),
            )

        scope = (
            f" for work package #{work_package_id}"
            if work_package_id
            else f" in project #{project_id}"
            if project_id
            else ""
        )
        text = f"✅ **Time entry activities{scope}:**\n\n"
        for activity in activities:
            text += f"- **{activity.get('name', 'Unnamed')}** (ID: {activity.get('id', 'N/A')})"
            if activity.get("default") or activity.get("isDefault"):
                text += " (default)"
            text += "\n"
        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list time entry activities: {str(e)}") from e
