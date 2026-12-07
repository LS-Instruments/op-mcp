"""Membership management tools."""

from typing import Annotated, Any

from pydantic import Field

from openproject_mcp.arguments import InvalidArgument, nothing_to_update
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import memberships as memberships_mapping
from openproject_mcp.params import (
    ADDITIVE,
    DESTRUCTIVE,
    READ_ONLY,
    NonEmptyIdList,
    RequiredIdList,
)
from openproject_mcp.registry import Area
from openproject_mcp.results.memberships import (
    CreatedMembership,
    DeletedMembership,
    Membership,
    MembershipList,
    UpdatedMembership,
)
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    after_write,
    failure,
    require_created,
    require_updated,
)

AREA = Area("memberships", "Memberships")


@AREA.tool(annotations=READ_ONLY)
async def list_memberships(
    project_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Only this project's members (project ID). Omit for "
            "all projects.",
        ),
    ] = None,
    user_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Only the memberships of this user (ID; see list_users): "
            "the projects the user belongs to. A group's or placeholder user's "
            "ID works too. Omit for all members.",
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> MembershipList:
    """List project members and their roles: who is a member of which project.

    Filter by project_id for a project's members, by user_id for the projects
    a user belongs to, or both. Each entry shows the member (a user, a group
    or a placeholder user, and which of them) with its ID, the membership ID
    (for get_membership, update_membership and delete_membership), the project
    with its ID, and the roles.
    """
    result = await client.get_memberships(project_id=project_id, user_id=user_id)
    return memberships_mapping.membership_list(result)


@AREA.tool(annotations=READ_ONLY)
async def get_membership(
    membership_id: Annotated[
        int, Field(gt=0, description="Membership ID (see list_memberships)")
    ],
    client: OpenProjectClient = CLIENT,
) -> Membership:
    """Get a membership: its project, member (a user, a group or a placeholder
    user), roles, and when it was created and last updated."""
    member = await client.get_membership(membership_id)
    return memberships_mapping.membership(member)


@AREA.tool(annotations=ADDITIVE)
async def create_membership(
    project_id: Annotated[
        int, Field(description="ID of the project to add the member to", gt=0)
    ],
    role_ids: Annotated[
        RequiredIdList,
        Field(description="Role IDs to give (see list_roles), e.g. [3]"),
    ],
    user_id: Annotated[
        int | None,
        Field(
            description="ID of the user to add (see list_users). Give exactly "
            "one of user_id and group_id.",
            gt=0,
        ),
    ] = None,
    group_id: Annotated[
        int | None,
        Field(
            description="ID of the group to add. Give exactly one of user_id and "
            "group_id.",
            gt=0,
        ),
    ] = None,
    notification_message: Annotated[
        str | None,
        Field(
            description="Custom text for the notification OpenProject sends "
            "to the new member, in place of the standard one. Omit for the "
            "standard notification."
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> CreatedMembership:
    """Add a user or a group to a project with the given roles.

    Example:
        {
            "project_id": 5,
            "user_id": 7,
            "role_ids": [1, 3]
        }
    """
    data: dict[str, Any] = {"project_id": project_id}

    # Add user or group
    if user_id and group_id:
        raise InvalidArgument("pass user_id or group_id, not both")
    if user_id:
        data["user_id"] = user_id
    elif group_id:
        data["group_id"] = group_id
    else:
        raise InvalidArgument(
            "user_id or group_id is required: pass the user or the group to add "
            "(see list_users)"
        )

    # Add roles
    data["role_ids"] = role_ids

    if notification_message:
        data["notification_message"] = notification_message

    result = await client.create_membership(data)
    principal = f"user #{user_id}" if user_id else f"group #{group_id}"
    membership_id = require_created(
        result,
        f"added {principal} to project #{project_id}",
        f"Look for it with list_memberships (project_id={project_id})",
    )

    # A failure of the request is the registry's to report; one reading its
    # answer is not: OpenProject has added the member by then.
    try:
        return memberships_mapping.created_membership(result)
    except Exception as e:
        # Say that it was added, so that a retry doesn't fail on (or add)
        # the membership again.
        raise after_write(
            e,
            f"added {principal} to project #{project_id} as membership "
            f"#{membership_id}",
            f"Check it with get_membership (membership_id={membership_id})",
        ) from e


@AREA.tool(annotations=None)
async def update_membership(
    membership_id: Annotated[
        int,
        Field(
            description="ID of the membership to update (see list_memberships)", gt=0
        ),
    ],
    role_ids: Annotated[
        NonEmptyIdList,
        Field(
            description="The new role IDs (see list_roles); they replace the "
            "current roles. Omit to keep them.",
        ),
    ] = None,
    notification_message: Annotated[
        str | None,
        Field(
            description="Custom text for the notification OpenProject sends "
            "about the role change, in place of the standard one; only with "
            "role_ids."
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> UpdatedMembership:
    """Change a membership's roles (role_ids replaces them all)."""
    update_data: dict[str, Any] = {}

    if role_ids:
        update_data["role_ids"] = role_ids

    if notification_message:
        update_data["notification_message"] = notification_message

    if not update_data:
        raise nothing_to_update("role_ids", "notification_message")

    result = await client.update_membership(membership_id, update_data)
    # An answer with no membership: the change may be made all the same
    # (#431).
    require_updated(
        result,
        f"updated membership #{membership_id}",
        f"Check it with get_membership (membership_id={membership_id})",
    )

    try:
        return memberships_mapping.updated_membership(result)
    except Exception as e:
        raise after_write(
            e,
            f"updated membership #{membership_id}",
            f"Check it with get_membership (membership_id={membership_id})",
        ) from e


@AREA.tool(annotations=DESTRUCTIVE)
async def delete_membership(
    membership_id: Annotated[
        int,
        Field(
            gt=0, description="ID of the membership to delete (see list_memberships)"
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> DeletedMembership:
    """Remove a user, group or placeholder user from a project by deleting its
    membership."""
    success = await client.delete_membership(membership_id)

    if success:
        return memberships_mapping.deleted_membership(membership_id)
    else:
        raise failure(
            OPENPROJECT_ERROR, f"Failed to delete membership #{membership_id}"
        )
