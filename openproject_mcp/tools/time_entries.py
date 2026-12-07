"""Time entry management tools for time tracking."""

from typing import Annotated, Any

from pydantic import Field

from openproject_mcp import compat
from openproject_mcp.arguments import InvalidArgument, nothing_to_update
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import UNDISCLOSED, ref_of_link
from openproject_mcp.params import (
    ADDITIVE,
    DESTRUCTIVE,
    READ_ONLY,
    OptionalWorkPackageRef,
    WorkPackageRef,
)
from openproject_mcp.registry import Area
from openproject_mcp.services import time_entries as time_entry_queries
from openproject_mcp.services import work_package_refs
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    UNAVAILABLE,
    failure,
    require_created,
    require_updated,
)
from openproject_mcp.utils.durations import hours_to_float
from openproject_mcp.utils.formatting import format_success, one_line
from openproject_mcp.utils.paging import truncation_warning

AREA = Area("time_entries", "Time tracking")


def _linked_lines(links: dict[str, Any]) -> str:
    """A listed entry's Work Package, User and Activity lines, from its links:
    OpenProject's time-entry lists embed no resources (15-18). The link's
    title is the name and its href gives the ID. No line for a missing link
    or a null href (no activity, an entry on no work package), nor for one
    whose href gives no ID and that has no title.

    Each name is printed on one line: a work package's subject and a user's
    name can hold a line break (OpenProject 15-18), which would start a line
    that reads as another entry (#423)."""
    work_package = links.get("workPackage")
    entity = links.get("entity") or {}
    # 16+ deprecate workPackage for entity, which may be a meeting instead:
    # the path segment before the ID says which ("/api/v3/work_packages/38").
    kind = str(entity.get("href") or "").rstrip("/").rsplit("/", 2)[-2:-1]
    if work_package is None and kind == ["work_packages"]:
        work_package = entity
    text = ""
    for label, link in (
        ("Work Package", work_package),
        ("User", links.get("user")),
        ("Activity", links.get("activity")),
    ):
        ref = ref_of_link(link)
        if ref is None:
            continue
        name = one_line(ref.name) if ref.name else None
        if link and link.get("href") == UNDISCLOSED:
            # 17.6+: a work package the API key can't see (earlier versions
            # send its href and subject).
            text += f"  {label}: one you can't see (undisclosed)\n"
        elif ref.id is None:  # an href that doesn't end in an ID: the name only
            if name:
                text += f"  {label}: {name}\n"
        elif label == "Work Package":
            text += f"  {label}: #{ref.id}{f' {name}' if name else ''}\n"
        else:
            text += f"  {label}: {name or 'Unknown'} (ID: {ref.id})\n"
    return text


@AREA.tool(annotations=READ_ONLY)
async def list_time_entries(
    work_package_id: Annotated[
        OptionalWorkPackageRef,
        Field(
            description="Only time logged on this work package (ID, or a "
            "project-based ID such as 'PROJ-42' on OpenProject 17.4+). Omitted: "
            "any work package.",
        ),
    ] = None,
    user_id: Annotated[
        int | None,
        Field(
            description="Only time logged by this user (ID; see list_users, or "
            "check_permissions for your own). Omitted: any user.",
            gt=0,
        ),
    ] = None,
    from_date: Annotated[
        str | None,
        Field(
            description="Only time spent on or after this date (YYYY-MM-DD, "
            "inclusive). Omitted: no lower bound."
        ),
    ] = None,
    to_date: Annotated[
        str | None,
        Field(
            description="Only time spent on or before this date (YYYY-MM-DD, "
            "inclusive). Omitted: no upper bound."
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> str:
    """List time entries, optionally filtered by work package, user and dates.

    The filters combine (all must match). Each entry shows its ID, hours, date,
    work package, user, activity and comment, followed by the total hours.
    """
    filters = time_entry_queries.list_filters(user_id, from_date, to_date)

    if work_package_id is not None:
        # OpenProject doesn't resolve a project-based ID in the filter.
        wp_id = await work_package_refs.resolve(client, work_package_id)
        # The work package filter differs by OpenProject version (entity_*
        # on 16+, work_package on 15); openproject_mcp/compat.py picks the right one.
        result = await compat.get_time_entries_for_work_package(client, wp_id, filters)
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

        text += _linked_lines(entry.get("_links") or {})

        # A comment can hold line breaks (OpenProject 15-18): one line, as
        # the names above, and no line for a comment of whitespace only.
        comment = one_line(str(entry.get("comment", {}).get("raw") or ""))
        if comment:
            text += f"  Comment: {comment}\n"

        total_hours += hours
        text += "\n"

    text += f"**Total Hours**: {round(total_hours, 2)}\n"

    return text


@AREA.tool(annotations=ADDITIVE)
async def create_time_entry(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="The work package the time is logged on: its ID, or a "
            "project-based ID such as 'PROJ-42' (OpenProject 17.4+)"
        ),
    ],
    hours: Annotated[
        float, Field(description="Hours spent, in decimal hours (1.5 = 1h30)", gt=0)
    ],
    spent_on: Annotated[str, Field(description="Day the time was spent (YYYY-MM-DD)")],
    activity_id: Annotated[
        int,
        Field(
            description="Activity ID; list the allowed ones with list_time_entry_activities(work_package_id=...)",
            gt=0,
        ),
    ],
    comment: Annotated[
        str | None,
        Field(description="Free-text comment. Omitted or empty: none."),
    ] = None,
    user_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Log the time on behalf of this user (ID; see list_users). "
            "Omitted: the authenticated user. Requires the 'Log time for other "
            "users' project permission; the target user must be a project member.",
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> str:
    """Log time on a work package.

    Activity IDs differ per instance and project: get the allowed ones with
    list_time_entry_activities(work_package_id=...).

    Setting user_id requires the authenticated user to hold the "Log time for
    other users" project permission and the target to be a project member;
    otherwise OpenProject refuses with a permission or validation error.

    Example:
        {
            "work_package_id": 123,
            "hours": 2.5,
            "spent_on": "2025-01-15",
            "activity_id": 3,
            "comment": "Implemented feature X"
        }
    """
    # OpenProject 17 ignores a project-based ID in the work package link.
    data = {
        "work_package_id": await work_package_refs.resolve(client, work_package_id),
        "hours": str(hours),
        "spent_on": spent_on,
        "activity_id": activity_id,
    }

    if comment:
        data["comment"] = comment
    if user_id is not None:
        data["user_id"] = user_id

    result = await client.create_time_entry(data)
    wp_id = data["work_package_id"]
    entry_id = require_created(
        result,
        f"logged the time on work package #{wp_id}",
        f"Look for it with list_time_entries (work_package_id={wp_id})",
    )

    text = format_success("Time entry created successfully!\n\n")
    text += f"**ID**: #{entry_id}\n"
    text += f"**Hours**: {round(hours_to_float(result.get('hours')), 2)}\n"
    text += f"**Date**: {result.get('spentOn', 'N/A')}\n"

    embedded = result.get("_embedded", {})
    if "workPackage" in embedded:
        text += (
            f"**Work Package**: {embedded['workPackage'].get('subject', 'Unknown')}\n"
        )
    if "activity" in embedded:
        text += f"**Activity**: {embedded['activity'].get('name', 'Unknown')}\n"
    if "user" in embedded:
        text += f"**User**: {embedded['user'].get('name', 'Unknown')}\n"

    if result.get("comment", {}).get("raw"):
        text += f"**Comment**: {result['comment']['raw']}\n"

    return text


@AREA.tool(annotations=None)
async def update_time_entry(
    time_entry_id: Annotated[
        int, Field(description="Time entry ID (see list_time_entries)", gt=0)
    ],
    hours: Annotated[
        float | None,
        Field(
            description="New hours spent, in decimal hours (1.5 = 1h30). Omitted: "
            "unchanged.",
            gt=0,
        ),
    ] = None,
    spent_on: Annotated[
        str | None,
        Field(
            description="New day the time was spent (YYYY-MM-DD). Omitted: unchanged."
        ),
    ] = None,
    activity_id: Annotated[
        int | None,
        Field(
            description="New activity ID (see list_time_entry_activities). "
            "Omitted: unchanged.",
            gt=0,
        ),
    ] = None,
    comment: Annotated[
        str | None,
        Field(description='New comment; "" clears it. Omitted: unchanged.'),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> str:
    """Update a time entry's hours, date, activity or comment.

    At least one field is required. The work package and the user cannot be
    changed here.
    """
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
        raise nothing_to_update("hours", "spent_on", "activity_id", "comment")

    result = await client.update_time_entry(time_entry_id, update_data)
    # An answer with no time entry: the change may be made all the same
    # (#431).
    require_updated(
        result,
        f"updated time entry #{time_entry_id}",
        f"Look for time entry #{time_entry_id} with list_time_entries, "
        "filtered by its work_package_id, user_id or from_date/to_date",
    )

    text = format_success(f"Time entry #{time_entry_id} updated successfully!\n\n")
    text += f"**Hours**: {round(hours_to_float(result.get('hours')), 2)}\n"
    text += f"**Date**: {result.get('spentOn', 'N/A')}\n"

    embedded = result.get("_embedded", {})
    if "activity" in embedded:
        text += f"**Activity**: {embedded['activity'].get('name', 'Unknown')}\n"

    if result.get("comment", {}).get("raw"):
        text += f"**Comment**: {result['comment']['raw']}\n"

    return text


@AREA.tool(annotations=DESTRUCTIVE)
async def delete_time_entry(
    time_entry_id: Annotated[
        int, Field(description="Time entry ID (see list_time_entries)", gt=0)
    ],
    client: OpenProjectClient = CLIENT,
) -> str:
    """Delete a time entry."""
    success = await client.delete_time_entry(time_entry_id)

    if success:
        return format_success(f"Time entry #{time_entry_id} deleted successfully")
    else:
        raise failure(
            OPENPROJECT_ERROR, f"Failed to delete time entry #{time_entry_id}"
        )


@AREA.tool(annotations=READ_ONLY)
async def list_time_entry_activities(
    work_package_id: Annotated[
        OptionalWorkPackageRef,
        Field(
            description="Work package the time will be logged on (ID, or a "
            "project-based ID such as 'PROJ-42' on OpenProject 17.4+; most "
            "precise). Takes precedence over project_id.",
        ),
    ] = None,
    project_id: Annotated[
        int | None,
        Field(
            description="Project the time will be logged in (ID; see "
            "list_projects). Used only when work_package_id is omitted.",
            gt=0,
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> str:
    """List the time entry activities OpenProject allows, with their IDs.

    Activities are configured per instance and can be enabled per project, so
    pass the work package (or project) the time will be logged on; without
    either, OpenProject usually lists none. Use the IDs as activity_id in
    create_time_entry and update_time_entry.
    """
    # OpenProject 17 ignores a project-based ID in the form's work package
    # link, and would list another context's activities without an error.
    wp_id = await work_package_refs.resolve_optional(client, work_package_id)
    activities = await client.get_time_entry_activities(
        work_package_id=wp_id, project_id=project_id
    )

    if not activities:
        if not (wp_id or project_id):
            raise InvalidArgument(
                "OpenProject lists time entry activities per project. Pass the "
                "work_package_id (or project_id) the time will be logged on."
            )
        raise failure(
            UNAVAILABLE,
            "No time entry activities are enabled for this "
            + ("work package's project." if wp_id else "project."),
        )

    scope = (
        f" for work package #{wp_id}"
        if wp_id
        else f" in project #{project_id}"
        if project_id
        else ""
    )
    text = f"✅ **Time entry activities{scope}:**\n\n"
    for activity in activities:
        # A name on one line: it can hold a line break (#423).
        name = one_line(str(activity.get("name", "Unnamed")))
        text += f"- **{name}** (ID: {activity.get('id', 'N/A')})"
        if activity.get("default") or activity.get("isDefault"):
            text += " (default)"
        text += "\n"
    return text
