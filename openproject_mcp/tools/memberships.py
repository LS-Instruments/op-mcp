"""Membership management tools."""

from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import Field

from openproject_mcp.deps import get_client
from openproject_mcp.mapping import principal_kind_of_href
from openproject_mcp.params import (
    ADDITIVE,
    DESTRUCTIVE,
    READ_ONLY,
    NonEmptyIdList,
    RequiredIdList,
)
from openproject_mcp.registry import Area
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    failure,
    invalid_input,
    tool_error,
)
from openproject_mcp.utils.formatting import format_success
from openproject_mcp.utils.paging import truncation_warning

AREA = Area("memberships", "Memberships")

# How the list names each kind of member (mapping.principal_kind_of_href).
_KIND_LABELS = {
    "user": "User",
    "group": "Group",
    "placeholder_user": "Placeholder user",
}


def _format_membership(member: Mapping[str, Any]) -> str:
    """One membership: member (user/group) and ID, membership ID, project, roles."""
    links = member.get("_links", {})
    principal = links.get("principal", {})
    href = principal.get("href") or ""
    kind = _KIND_LABELS[principal_kind_of_href(href)]
    principal_id = href.rstrip("/").split("/")[-1] if href else "?"
    project = links.get("project", {})
    project_href = project.get("href") or ""
    project_id = project_href.rstrip("/").split("/")[-1] if project_href else "?"
    roles = [r.get("title", "Unknown") for r in links.get("roles", [])]

    text = (
        f"- **{principal.get('title', 'Unknown')}** ({kind} ID: {principal_id}), "
        f"membership ID: {member.get('id', '?')}\n"
        f"  Project: {project.get('title', 'Unknown')} (ID: {project_id})\n"
    )
    if roles:
        text += f"  Roles: {', '.join(roles)}\n"
    return text + "\n"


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
            "the projects the user belongs to. A group ID works too. Omit for "
            "all members.",
        ),
    ] = None,
) -> str:
    """List project members and their roles: who is a member of which project.

    Filter by project_id for a project's members, by user_id for the projects
    a user belongs to, or both. Each entry shows the member (user or group)
    with its ID, the membership ID (for get_membership, update_membership and
    delete_membership), the project with its ID, and the roles.
    """
    try:
        client = get_client()

        result = await client.get_memberships(project_id=project_id, user_id=user_id)
        memberships = result.get("_embedded", {}).get("elements", [])

        if not memberships:
            return "No memberships found."

        text = f"✅ **Found {len(memberships)} membership(s):**\n\n"
        text += truncation_warning(
            result, "memberships", "Filter by project_id or user_id."
        )
        for member in memberships:
            text += _format_membership(member)
        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list memberships: {str(e)}") from e


@AREA.tool(annotations=READ_ONLY)
async def get_membership(
    membership_id: Annotated[
        int, Field(gt=0, description="Membership ID (see list_memberships)")
    ],
) -> str:
    """Get a membership: its project, member (user or group), roles, and when
    it was created and last updated."""
    try:
        client = get_client()
        member = await client.get_membership(membership_id)

        text = f"✅ **Membership #{member.get('id')}**\n\n"

        links = member.get("_links", {})

        # Get project from _links
        project_link = links.get("project", {})
        if project_link:
            text += f"**Project**: {project_link.get('title', 'Unknown')}\n"

        # Get principal (user/group) from _links
        principal_link = links.get("principal", {})
        if principal_link:
            text += f"**User/Group**: {principal_link.get('title', 'Unknown')}\n"

        # Get roles from _links
        role_links = links.get("roles", [])
        if role_links:
            role_names = [r.get("title", "Unknown") for r in role_links]
            text += f"**Roles**: {', '.join(role_names)}\n"

        if member.get("createdAt"):
            text += f"**Created**: {member['createdAt']}\n"
        if member.get("updatedAt"):
            text += f"**Updated**: {member['updatedAt']}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to get membership: {str(e)}") from e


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
) -> str:
    """Add a user or a group to a project with the given roles.

    Example:
        {
            "project_id": 5,
            "user_id": 7,
            "role_ids": [1, 3]
        }
    """
    try:
        client = get_client()

        data: dict[str, Any] = {"project_id": project_id}

        # Add user or group
        if user_id and group_id:
            raise invalid_input("Pass user_id or group_id, not both")
        if user_id:
            data["user_id"] = user_id
        elif group_id:
            data["group_id"] = group_id
        else:
            raise invalid_input("Either user_id or group_id is required")

        # Add roles
        data["role_ids"] = role_ids

        if notification_message:
            data["notification_message"] = notification_message

        result = await client.create_membership(data)

        text = format_success("Membership created successfully!\n\n")
        text += f"**ID**: #{result.get('id', 'N/A')}\n"

        embedded = result.get("_embedded", {})
        if "project" in embedded:
            text += f"**Project**: {embedded['project'].get('name', 'Unknown')}\n"
        if "principal" in embedded:
            text += f"**User/Group**: {embedded['principal'].get('name', 'Unknown')}\n"
        if "roles" in embedded:
            roles = [r.get("name", "Unknown") for r in embedded["roles"]]
            text += f"**Roles**: {', '.join(roles)}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to create membership: {str(e)}") from e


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
) -> str:
    """Change a membership's roles (role_ids replaces them all)."""
    try:
        client = get_client()

        update_data: dict[str, Any] = {}

        if role_ids:
            update_data["role_ids"] = role_ids

        if notification_message:
            update_data["notification_message"] = notification_message

        if not update_data:
            raise invalid_input("No fields provided to update")

        result = await client.update_membership(membership_id, update_data)

        text = format_success(f"Membership #{membership_id} updated successfully!\n\n")

        embedded = result.get("_embedded", {})
        if "roles" in embedded:
            roles = [r.get("name", "Unknown") for r in embedded["roles"]]
            text += f"**Roles**: {', '.join(roles)}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to update membership: {str(e)}") from e


@AREA.tool(annotations=DESTRUCTIVE)
async def delete_membership(
    membership_id: Annotated[
        int,
        Field(
            gt=0, description="ID of the membership to delete (see list_memberships)"
        ),
    ],
) -> str:
    """Remove a user or group from a project by deleting its membership."""
    try:
        client = get_client()

        success = await client.delete_membership(membership_id)

        if success:
            return format_success(f"Membership #{membership_id} deleted successfully")
        else:
            raise failure(
                OPENPROJECT_ERROR, f"Failed to delete membership #{membership_id}"
            )

    except Exception as e:
        raise tool_error(e, f"Failed to delete membership: {str(e)}") from e
