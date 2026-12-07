"""Users (``api.types.User``) and roles (``api.types.Named``) as the users and
roles tools' results.

OpenProject 15-18 always send a user's ID and name; the rest depends on what
the API key may see (results/users.py), and what it doesn't send is null.
A role has its ID and name, and nothing that says whether it can be given in
a project: that comes from the roles collection's filters
(``services.users``), which ``role_kinds`` reads.
"""

from collections.abc import Mapping
from typing import Any

from openproject_mcp.api.types import Collection, Named, User
from openproject_mcp.mapping.base import page_of_fetch_all, page_of_list, timestamp_of
from openproject_mcp.results import Notice
from openproject_mcp.results.users import Role, RoleList, UserItem, UserList
from openproject_mcp.results.users import User as UserResult

# A role's kind (#196), as ``Role.kind`` publishes it.
PROJECT = "project"
GLOBAL = "global"
BUILTIN = "builtin"
OTHER = "other"

# When the roles filters failed: the roles are listed without their kinds.
KINDS_UNKNOWN = Notice(
    code="role_kinds_unknown",
    field="kind",
    message="Couldn't find out which of these are project roles. The built-in "
    '"Non member" and "Anonymous" roles and global roles can\'t be given in a '
    "project.",
)


def _user_fields(user: User) -> dict[str, Any]:
    """The fields of ``UserItem``: ``admin`` as sent (OpenProject sends it to
    admins only), and what isn't sent null."""
    return {
        "id": user["id"],
        "name": user["name"],
        "email": user.get("email"),
        "login": user.get("login"),
        "status": user.get("status"),
        "admin": user.get("admin"),
    }


def user_item(user: User) -> UserItem:
    """A user as list_users shows them."""
    return UserItem(**_user_fields(user))


def user_list(result: Collection[User]) -> UserList:
    """The users list_users read: every page, up to the gateway's safety
    limit (``page_of_fetch_all``)."""
    elements = (result.get("_embedded") or {}).get("elements") or []
    return UserList(
        items=[user_item(element) for element in elements],
        page=page_of_fetch_all(result),
        notices=[],
    )


def user(user: User) -> UserResult:
    """A user as get_user shows them."""
    return UserResult(
        **_user_fields(user),
        created_at=timestamp_of(user.get("createdAt")),
        updated_at=timestamp_of(user.get("updatedAt")),
    )


def _ids(collection: Collection[Named]) -> set[Any]:
    return {
        r.get("id") for r in (collection.get("_embedded") or {}).get("elements") or []
    }


def role_kinds(
    project: Collection[Named], system: Collection[Named], builtin: Collection[Named]
) -> dict[Any, str]:
    """Each role's kind by ID, from what the roles collection's filters
    returned: grantable project roles, global roles and the built-in ones. A
    role in none of them is "other"; one in several takes the first of
    project, global, built-in."""
    kinds = dict.fromkeys(_ids(builtin), BUILTIN)
    kinds.update(dict.fromkeys(_ids(system), GLOBAL))
    kinds.update(dict.fromkeys(_ids(project), PROJECT))
    return kinds


def role(role: Named, kinds: Mapping[Any, str] | None) -> Role:
    """A role and its kind from ``kinds`` (``role_kinds``); a null kind when
    ``kinds`` is None: the filters failed."""
    kind = None if kinds is None else kinds.get(role["id"], OTHER)
    return Role(id=role["id"], name=role["name"], kind=kind)


def role_list(result: Collection[Named], kinds: Mapping[Any, str] | None) -> RoleList:
    """The roles list_roles read, the project roles first, each group in
    OpenProject's order; with ``kinds`` None, in OpenProject's order, without
    kinds, and with a notice saying so. OpenProject doesn't page the list."""
    elements = (result.get("_embedded") or {}).get("elements") or []
    roles = [role(element, kinds) for element in elements]
    items = [r for r in roles if r.kind == PROJECT] + [
        r for r in roles if r.kind != PROJECT
    ]
    notices = [KINDS_UNKNOWN] if kinds is None and items else []
    return RoleList(items=items, page=page_of_list(items), notices=notices)
