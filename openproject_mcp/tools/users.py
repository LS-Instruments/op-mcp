"""User and role management tools."""

from typing import Annotated, Any, Literal, cast

from pydantic import Field

from openproject_mcp.api.types import Collection, Named
from openproject_mcp.client import OpenProjectClient, OpenProjectError
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import users as users_mapping
from openproject_mcp.params import READ_ONLY
from openproject_mcp.registry import Area
from openproject_mcp.results.users import Role, RoleList, User, UserList
from openproject_mcp.services import users as user_queries
from openproject_mcp.services.filters import encode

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
) -> UserList:
    """List OpenProject users with their ID, email, login, status and admin flag.

    Use the IDs wherever a tool takes a user ID (assignee, time entries,
    memberships). Which users are visible depends on the API key's permissions.
    """
    filters_json = encode(user_queries.list_filters(name, status))

    result = await client.get_users(filters_json)
    return users_mapping.user_list(result)


@AREA.tool(annotations=READ_ONLY)
async def get_user(
    user_id: Annotated[int, Field(description="User ID (see list_users)", gt=0)],
    client: OpenProjectClient = CLIENT,
) -> User:
    """Get one user: name, email, login, status, admin flag and timestamps."""
    user = await client.get_user(user_id)
    return users_mapping.user(user)


async def _role_kinds(client: OpenProjectClient) -> dict[Any, str] | None:
    """Each role's kind by ID, from the roles collection's filters.

    The role resources carry no type or built-in flag on 15-18, but the
    collection filters "grantable" and "unit" tell them apart. None when those
    requests fail (a server that rejects the filters, a timeout), so the caller
    lists the roles without their kinds rather than failing.
    """
    try:
        project = await client.get_roles(encode(user_queries.project_role_filters()))
        system = await client.get_roles(encode(user_queries.global_role_filters()))
        builtin = await client.get_roles(encode(user_queries.builtin_role_filters()))
    except OpenProjectError:
        return None
    return users_mapping.role_kinds(
        cast(Collection[Named], project),
        cast(Collection[Named], system),
        cast(Collection[Named], builtin),
    )


@AREA.tool(annotations=READ_ONLY)
async def list_roles(client: OpenProjectClient = CLIENT) -> RoleList:
    """List the roles defined in OpenProject, with their IDs.

    Project roles come first: use their IDs as role_ids in create_membership
    and update_membership. The other roles follow them, each with its kind,
    which says why it can't be given in a project: built-in ("Non member",
    "Anonymous"), global, or not a project role (e.g. roles for sharing a
    single work package).
    """
    result = cast(Collection[Named], await client.get_roles())
    # No roles: no kinds to find out, and no notice that they are unknown.
    if not (result.get("_embedded") or {}).get("elements"):
        return users_mapping.role_list(result, {})
    return users_mapping.role_list(result, await _role_kinds(client))


@AREA.tool(annotations=READ_ONLY)
async def get_role(
    role_id: Annotated[int, Field(description="Role ID (see list_roles)", gt=0)],
    client: OpenProjectClient = CLIENT,
) -> Role:
    """Get one role: its name and whether it can be given in a project membership."""
    role = await client.get_role(role_id)
    return users_mapping.role(cast(Named, role), await _role_kinds(client))
