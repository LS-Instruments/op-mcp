"""Membership management tools."""

from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import Field

from openproject_mcp.arguments import InvalidArgument, nothing_to_update
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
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
    require_created,
    require_updated,
)
from openproject_mcp.utils.formatting import format_success, one_line
from openproject_mcp.utils.paging import truncation_warning

AREA = Area("memberships", "Memberships")

# How the list names each kind of member (mapping.principal_kind_of_href).
_KIND_LABELS = {
    "user": "User",
    "group": "Group",
    "placeholder_user": "Placeholder user",
}


def _format_membership(member: Mapping[str, Any]) -> str:
    """One membership: member (user/group) and ID, membership ID, project, roles.

    The member's, the project's and each role's name are printed on one
    line: a user's, group's or placeholder user's name can hold a line break
    (OpenProject 15-18), and so can a role's (only an administrator can set
    it, outside the API), which would start a line that reads as another
    membership (#423). Project names can't (OpenProject 15-18 squish them),
    so other lists print them as sent; this one joins the project's anyway,
    as it joins the other names on the entry.
    """
    links = member.get("_links", {})
    principal = links.get("principal", {})
    href = principal.get("href") or ""
    kind = _KIND_LABELS[principal_kind_of_href(href)]
    principal_id = href.rstrip("/").split("/")[-1] if href else "?"
    project = links.get("project", {})
    project_href = project.get("href") or ""
    project_id = project_href.rstrip("/").split("/")[-1] if project_href else "?"
    roles = [one_line(str(r.get("title", "Unknown"))) for r in links.get("roles", [])]

    text = (
        f"- **{one_line(str(principal.get('title', 'Unknown')))}** "
        f"({kind} ID: {principal_id}), "
        f"membership ID: {member.get('id', '?')}\n"
        f"  Project: {one_line(str(project.get('title', 'Unknown')))} "
        f"(ID: {project_id})\n"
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
    client: OpenProjectClient = CLIENT,
) -> str:
    """List project members and their roles: who is a member of which project.

    Filter by project_id for a project's members, by user_id for the projects
    a user belongs to, or both. Each entry shows the member (user or group)
    with its ID, the membership ID (for get_membership, update_membership and
    delete_membership), the project with its ID, and the roles.
    """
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


@AREA.tool(annotations=READ_ONLY)
async def get_membership(
    membership_id: Annotated[
        int, Field(gt=0, description="Membership ID (see list_memberships)")
    ],
    client: OpenProjectClient = CLIENT,
) -> str:
    """Get a membership: its project, member (user or group), roles, and when
    it was created and last updated."""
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
) -> str:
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

    text = format_success("Membership created successfully!\n\n")
    text += f"**ID**: #{membership_id}\n"

    embedded = result.get("_embedded", {})
    if "project" in embedded:
        text += f"**Project**: {embedded['project'].get('name', 'Unknown')}\n"
    if "principal" in embedded:
        text += f"**User/Group**: {embedded['principal'].get('name', 'Unknown')}\n"
    if "roles" in embedded:
        roles = [r.get("name", "Unknown") for r in embedded["roles"]]
        text += f"**Roles**: {', '.join(roles)}\n"

    return text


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
) -> str:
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

    text = format_success(f"Membership #{membership_id} updated successfully!\n\n")

    embedded = result.get("_embedded", {})
    if "roles" in embedded:
        roles = [r.get("name", "Unknown") for r in embedded["roles"]]
        text += f"**Roles**: {', '.join(roles)}\n"

    return text


@AREA.tool(annotations=DESTRUCTIVE)
async def delete_membership(
    membership_id: Annotated[
        int,
        Field(
            gt=0, description="ID of the membership to delete (see list_memberships)"
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> str:
    """Remove a user or group from a project by deleting its membership."""
    success = await client.delete_membership(membership_id)

    if success:
        return format_success(f"Membership #{membership_id} deleted successfully")
    else:
        raise failure(
            OPENPROJECT_ERROR, f"Failed to delete membership #{membership_id}"
        )
