"""Membership management tools."""

from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import Field

from openproject_mcp.server import get_client, mcp
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    failure,
    invalid_input,
    tool_error,
)
from openproject_mcp.utils.formatting import format_success
from openproject_mcp.utils.paging import truncation_warning


def _format_membership(member: Mapping[str, Any]) -> str:
    """One membership: member (user/group) and ID, membership ID, project, roles."""
    links = member.get("_links", {})
    principal = links.get("principal", {})
    href = principal.get("href") or ""
    if "/groups/" in href:
        kind = "Group"
    elif "/placeholder_users/" in href:
        kind = "Placeholder user"
    else:
        kind = "User"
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


@mcp.tool(output_schema=None)
async def list_memberships(
    project_id: Annotated[
        int | None,
        Field(gt=0, description="Only this project's members (project ID)"),
    ] = None,
    user_id: Annotated[
        int | None,
        Field(gt=0, description="Only the projects this user is a member of"),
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


@mcp.tool(output_schema=None)
async def get_membership(membership_id: int) -> str:
    """Get detailed information about a specific membership.

    Args:
        membership_id: The membership ID

    Returns:
        Detailed membership information
    """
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


@mcp.tool(output_schema=None)
async def create_membership(
    project_id: Annotated[int, Field(description="Project ID", gt=0)],
    role_ids: Annotated[
        list[Annotated[int, Field(gt=0)]],
        Field(min_length=1, description="Role IDs to give (see list_roles), e.g. [3]"),
    ],
    user_id: Annotated[
        int | None,
        Field(description="User ID (required if group_id not provided)", gt=0),
    ] = None,
    group_id: Annotated[
        int | None,
        Field(description="Group ID (required if user_id not provided)", gt=0),
    ] = None,
    notification_message: Annotated[
        str | None, Field(description="Optional notification message")
    ] = None,
) -> str:
    """Create a new membership (add user/group to project).

    Returns:
        Success message with created membership details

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


@mcp.tool(output_schema=None)
async def update_membership(
    membership_id: Annotated[int, Field(description="Membership ID to update", gt=0)],
    role_ids: Annotated[
        list[Annotated[int, Field(gt=0)]] | None,
        Field(
            min_length=1, description="The new role IDs; they replace the current roles"
        ),
    ] = None,
    notification_message: Annotated[
        str | None, Field(description="Optional notification message")
    ] = None,
) -> str:
    """Update an existing membership (change roles).

    Returns:
        Success message with updated membership details
    """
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


@mcp.tool(output_schema=None)
async def delete_membership(membership_id: int) -> str:
    """Delete a membership (remove user/group from project).

    Args:
        membership_id: ID of the membership to delete

    Returns:
        Success or error message
    """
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
