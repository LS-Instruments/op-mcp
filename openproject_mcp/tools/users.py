"""User and role management tools."""

from typing import Annotated, Any, Literal

from pydantic import Field

from openproject_mcp.client import OpenProjectClient, OpenProjectError
from openproject_mcp.deps import get_client
from openproject_mcp.params import READ_ONLY
from openproject_mcp.registry import Area
from openproject_mcp.services import users as user_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import tool_error
from openproject_mcp.utils.formatting import yes_no
from openproject_mcp.utils.paging import truncation_warning

AREA = Area("users", "Users and roles")

# The user statuses OpenProject's users filter accepts (15-17; 18 not checked).
UserStatus = Literal["active", "registered", "locked", "invited"]


@AREA.tool(annotations=READ_ONLY)
async def list_users(
    name: Annotated[
        str | None,
        Field(
            description="Only users whose name contains this text. Omitted or "
            "empty: any name."
        ),
    ] = None,
    status: Annotated[
        UserStatus | None,
        Field(
            description="Only users with this account status: active, registered "
            "(not yet activated), locked or invited. Omitted: any status."
        ),
    ] = None,
) -> str:
    """List OpenProject users with their ID, email, login, status and admin flag.

    Use the IDs wherever a tool takes a user ID (assignee, time entries,
    memberships). Which users are visible depends on the API key's permissions.
    """
    try:
        client = get_client()

        filters_json = encode(user_queries.list_filters(name, status))

        result = await client.get_users(filters_json)
        users = result.get("_embedded", {}).get("elements", [])

        if not users:
            return "No users found."

        text = f"✅ **Found {len(users)} user(s):**\n\n"
        text += truncation_warning(
            result, "users", "Narrow the list with the status or name filters."
        )
        for user in users:
            text += (
                f"- **{user.get('name', 'Unknown')}** (ID: {user.get('id', 'N/A')})\n"
            )
            text += f"  Email: {user.get('email', 'N/A')}\n"
            text += f"  Login: {user.get('login', 'N/A')}\n"
            text += f"  Status: {user.get('status', 'N/A')}\n"
            if user.get("admin"):
                text += "  ✓ Administrator\n"
            text += "\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list users: {str(e)}") from e


@AREA.tool(annotations=READ_ONLY)
async def get_user(
    user_id: Annotated[int, Field(description="User ID (see list_users)", gt=0)],
) -> str:
    """Get one user: name, email, login, status, admin flag and timestamps."""
    try:
        client = get_client()
        user = await client.get_user(user_id)

        text = f"✅ **User #{user.get('id')}**\n\n"
        text += f"**Name**: {user.get('name', 'Unknown')}\n"
        text += f"**Email**: {user.get('email', 'N/A')}\n"
        text += f"**Login**: {user.get('login', 'N/A')}\n"
        text += f"**Status**: {user.get('status', 'N/A')}\n"
        text += f"**Admin**: {yes_no(user.get('admin'))}\n"

        if user.get("createdAt"):
            text += f"**Created**: {user['createdAt']}\n"
        if user.get("updatedAt"):
            text += f"**Updated**: {user['updatedAt']}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to get user: {str(e)}") from e


# Role kinds (#196): whether a role can be given in a project membership and, if
# not, why. Shown next to the role as a suffix.
PROJECT = "project"
GLOBAL = "global"
BUILTIN = "builtin"
OTHER = "other"

KIND_NOTES = {
    PROJECT: "project role: use it in create_membership and update_membership",
    GLOBAL: "global role: not for project memberships",
    BUILTIN: "built-in: can't be given in a project",
    OTHER: "not a project role: can't be given in a project",
}


def _ids(collection: dict[str, Any]) -> set[Any]:
    return {r.get("id") for r in collection.get("_embedded", {}).get("elements", [])}


async def _role_kinds(client: OpenProjectClient) -> dict[Any, str] | None:
    """Each role's kind by ID, from the roles collection's filters.

    The role resources carry no type or built-in flag on 15-18, but the
    collection filters "grantable" and "unit" tell them apart. None when those
    requests fail (a server that rejects the filters, a timeout), so the caller
    shows the roles unmarked rather than failing.
    """
    try:
        project = await client.get_roles(encode(user_queries.project_role_filters()))
        system = await client.get_roles(encode(user_queries.global_role_filters()))
        builtin = await client.get_roles(encode(user_queries.builtin_role_filters()))
    except OpenProjectError:
        return None
    kinds = dict.fromkeys(_ids(builtin), BUILTIN)
    kinds.update(dict.fromkeys(_ids(system), GLOBAL))
    kinds.update(dict.fromkeys(_ids(project), PROJECT))
    return kinds


def _role_line(role: dict[str, Any], note: str | None = None) -> str:
    line = f"- **{role.get('name', 'Unnamed')}** (ID: {role.get('id', 'N/A')})"
    return f"{line} ({note})\n" if note else f"{line}\n"


@AREA.tool(annotations=READ_ONLY)
async def list_roles() -> str:
    """List the roles defined in OpenProject, with their IDs.

    Project roles come first: use their IDs as role_ids in create_membership
    and update_membership. The other roles are listed after them, each marked
    with why it can't be given in a project: built-in ("Non member",
    "Anonymous"), global, or not a project role (e.g. roles for sharing a
    single work package).
    """
    try:
        client = get_client()

        result = await client.get_roles()
        roles = result.get("_embedded", {}).get("elements", [])

        if not roles:
            return "No roles found."

        text = "✅ **Available Roles:**\n\n"
        kinds = await _role_kinds(client)
        if kinds is None:
            text += (
                "(Couldn't find out which of these are project roles. The "
                'built-in "Non member" and "Anonymous" roles and global roles '
                "can't be given in a project.)\n\n"
            )
            for role in roles:
                text += _role_line(role)
            return text

        project = [r for r in roles if kinds.get(r.get("id")) == PROJECT]
        others = [r for r in roles if kinds.get(r.get("id")) != PROJECT]
        text += (
            "**Project roles** (for role_ids in create_membership and "
            "update_membership):\n"
        )
        for role in project:
            text += _role_line(role)
        if not project:
            text += "- none visible to this API key\n"
        if others:
            text += "\n**Other roles** (can't be given in a project membership):\n"
            for role in others:
                kind = kinds.get(role.get("id"), OTHER)
                text += _role_line(role, KIND_NOTES[kind])

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list roles: {str(e)}") from e


@AREA.tool(annotations=READ_ONLY)
async def get_role(
    role_id: Annotated[int, Field(description="Role ID (see list_roles)", gt=0)],
) -> str:
    """Get one role: its name, whether it can be given in a project membership
    and, when OpenProject includes them, up to 10 of its permissions."""
    try:
        client = get_client()
        role = await client.get_role(role_id)

        text = f"✅ **Role #{role.get('id')}**\n\n"
        text += f"**Name**: {role.get('name', 'Unknown')}\n"

        kinds = await _role_kinds(client)
        if kinds is not None:
            note = KIND_NOTES[kinds.get(role.get("id"), OTHER)]
            text += f"**Kind**: {note}\n"

        # Add permissions if available
        if "_embedded" in role and "permissions" in role["_embedded"]:
            perms = role["_embedded"]["permissions"]
            if perms:
                text += f"\n**Permissions** ({len(perms)}):\n"
                for perm in perms[:10]:  # Show first 10
                    text += f"- {perm.get('name', 'Unknown')}\n"
                if len(perms) > 10:
                    text += f"... and {len(perms) - 10} more\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to get role: {str(e)}") from e
