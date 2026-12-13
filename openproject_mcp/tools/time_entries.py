"""Time entry management tools for time tracking."""

from typing import Annotated, Any

from pydantic import Field

from openproject_mcp import compat
from openproject_mcp.api.errors import AuthError
from openproject_mcp.arguments import InvalidArgument, nothing_to_update
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import time_entries as time_entries_mapping
from openproject_mcp.params import (
    ADDITIVE,
    DESTRUCTIVE,
    READ_ONLY,
    OptionalWorkPackageRef,
    WorkPackageRef,
)
from openproject_mcp.registry import Area
from openproject_mcp.results.time_entries import (
    CreatedTimeEntry,
    DeletedTimeEntry,
    TimeEntryActivityList,
    TimeEntryList,
    UpdatedTimeEntry,
)
from openproject_mcp.services import time_entries as time_entry_queries
from openproject_mcp.services import work_package_refs
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    UNAVAILABLE,
    after_write,
    failure,
    require_created,
    require_updated,
)

AREA = Area("time_entries", "Time tracking")


@AREA.tool(annotations=READ_ONLY)
async def list_time_entries(
    project_id: Annotated[
        int | None,
        Field(
            description="Only time logged in this project (ID; see "
            "list_projects): on its work packages, on the project itself "
            "(OpenProject 15) and on its meetings (16+). Not its subprojects': "
            "list each one's with its own ID, at every level "
            "(list_projects(parent_id=...) gives a project's direct "
            "subprojects). Omitted: any project.",
            gt=0,
        ),
    ] = None,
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
) -> TimeEntryList:
    """List time entries, optionally filtered by project, work package, user
    and dates.

    The filters combine (all must match). The answer gives each entry's ID,
    hours, date, project, work package, user, activity and comment, and the
    total of the hours listed. OpenProject leaves out an entry whose timer
    is still running: a listed entry's timer is stopped.
    """
    filters = time_entry_queries.list_filters(user_id, from_date, to_date, project_id)

    if work_package_id is not None:
        # OpenProject doesn't resolve a project-based ID in the filter.
        wp_id = await work_package_refs.resolve(client, work_package_id)
        # The work package filter differs by OpenProject version (entity_*
        # on 16+, work_package on 15); openproject_mcp/compat.py picks the right one.
        result = await compat.get_time_entries_for_work_package(client, wp_id, filters)
    else:
        result = await client.get_time_entries(encode(filters))
    return time_entries_mapping.time_entry_list(result)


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
) -> CreatedTimeEntry:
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

    try:
        result = await client.create_time_entry(data)
    except AuthError as e:
        if user_id is None or not e.has("MissingPermission"):
            raise
        raise _logging_for_another_user(e, user_id) from e
    wp_id = data["work_package_id"]
    entry_id = require_created(
        result,
        f"logged the time on work package #{wp_id}",
        f"Look for it with list_time_entries (work_package_id={wp_id})",
    )

    # A failure of the request is the registry's to report; one reading its
    # answer is not: OpenProject has logged the time by then.
    try:
        return time_entries_mapping.created_time_entry(result)
    except Exception as e:
        # Say that it was logged, so that a retry doesn't log it twice.
        raise after_write(
            e,
            f"logged time entry #{entry_id} on work package #{wp_id}",
            f"Look for it with list_time_entries (work_package_id={wp_id})",
        ) from e


def _logging_for_another_user(error: AuthError, user_id: int) -> AuthError:
    """The 403 for logging another user's time, with its likely causes (#512).

    OpenProject answers MissingPermission when the target user isn't a
    member of the project (seen on 17.9.8), and when the API key's user
    lacks "Log time" or "Log time for other users" there; the answer doesn't
    say which. The generic hint, about the caller's permissions alone, can
    point at the wrong user (an admin's key, say).
    """
    answer = str(error).split("\n\n", 1)[0]
    return AuthError(
        error.status,
        f"{answer}\n\n"
        "Access denied. With user_id, OpenProject answers this way for either "
        f"of two causes: user #{user_id} isn't a member of the work package's "
        "project with a role that may log time (see list_memberships; add one "
        "with create_membership), or the API key's user lacks 'Log time' or "
        "'Log time for other users' in that project (a project admin grants "
        "them through the user's role).",
        error.details,
    )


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
) -> UpdatedTimeEntry:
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
    check = (
        f"Look for time entry #{time_entry_id} with list_time_entries, "
        "filtered by its work_package_id, user_id or from_date/to_date"
    )
    require_updated(result, f"updated time entry #{time_entry_id}", check)

    try:
        return time_entries_mapping.updated_time_entry(result)
    except Exception as e:
        raise after_write(e, f"updated time entry #{time_entry_id}", check) from e


@AREA.tool(annotations=DESTRUCTIVE)
async def delete_time_entry(
    time_entry_id: Annotated[
        int, Field(description="Time entry ID (see list_time_entries)", gt=0)
    ],
    client: OpenProjectClient = CLIENT,
) -> DeletedTimeEntry:
    """Delete a time entry."""
    success = await client.delete_time_entry(time_entry_id)

    if success:
        return time_entries_mapping.deleted_time_entry(time_entry_id)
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
) -> TimeEntryActivityList:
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

    return time_entries_mapping.activity_list(activities, wp_id, project_id)
