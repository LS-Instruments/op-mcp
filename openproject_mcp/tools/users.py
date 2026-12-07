"""User and role management tools."""

from typing import Annotated, Any, Literal

from pydantic import Field

from openproject_mcp.client import OpenProjectClient, OpenProjectError
from openproject_mcp.deps import CLIENT
from openproject_mcp.params import READ_ONLY
from openproject_mcp.registry import Area
from openproject_mcp.services import users as user_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.utils.formatting import (
    BUILTIN,
    GLOBAL,
    PROJECT,
    format_role_detail,
    format_role_list,
    format_user_detail,
    format_user_list,
)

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
    client: OpenProjectClient = CLIENT,
) -> str:
    """List OpenProject users with their ID, email, login, status and admin flag.

    Use the IDs wherever a tool takes a user ID (assignee, time entries,
    memberships). Which users are visible depends on the API key's permissions.
    """
    filters_json = encode(user_queries.list_filters(name, status))

    result = await client.get_users(filters_json)
    return format_user_list(result)


@AREA.tool(annotations=READ_ONLY)
async def get_user(
    user_id: Annotated[int, Field(description="User ID (see list_users)", gt=0)],
    client: OpenProjectClient = CLIENT,
) -> str:
    """Get one user: name, email, login, status, admin flag and timestamps."""
    user = await client.get_user(user_id)
    return format_user_detail(user)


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


@AREA.tool(annotations=READ_ONLY)
async def list_roles(client: OpenProjectClient = CLIENT) -> str:
    """List the roles defined in OpenProject, with their IDs.

    Project roles come first: use their IDs as role_ids in create_membership
    and update_membership. The other roles are listed after them, each marked
    with why it can't be given in a project: built-in ("Non member",
    "Anonymous"), global, or not a project role (e.g. roles for sharing a
    single work package).
    """
    result = await client.get_roles()
    roles = result.get("_embedded", {}).get("elements", [])

    if not roles:
        return format_role_list(roles, None)
    return format_role_list(roles, await _role_kinds(client))


@AREA.tool(annotations=READ_ONLY)
async def get_role(
    role_id: Annotated[int, Field(description="Role ID (see list_roles)", gt=0)],
    client: OpenProjectClient = CLIENT,
) -> str:
    """Get one role: its name and whether it can be given in a project membership."""
    role = await client.get_role(role_id)
    return format_role_detail(role, await _role_kinds(client))
