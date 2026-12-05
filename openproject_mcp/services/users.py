"""User queries (issue #43)."""

from collections.abc import Mapping
from typing import Any

from openproject_mcp.services.filters import Filter, compact, where


def list_filters(name: str | None = None, status: str | None = None) -> list[Filter]:
    """Users whose name contains a text, with a given status (e.g. "active")."""
    return compact(
        where("name", "~", [name]) if name else None,
        where("status", "=", [status]) if status else None,
    )


# Which roles can be given in a project membership (#196). A role resource
# carries only its name and ID on 15-18, so these come from the roles
# collection's own filters: "grantable" (false: the built-in "Non member" and
# "Anonymous") and "unit" ("project": project roles, "system": global roles).


def project_role_filters() -> list[Filter]:
    """Roles create_membership and update_membership can give: grantable project roles."""
    return [where("grantable", "=", ["t"]), where("unit", "=", ["project"])]


def global_role_filters() -> list[Filter]:
    """Global roles, given to a user outside any project."""
    return [where("unit", "=", ["system"])]


def builtin_role_filters() -> list[Filter]:
    """The built-in roles OpenProject applies itself ("Non member", "Anonymous")."""
    return [where("grantable", "=", ["f"])]


# OpenProject's built-in System user (#236): the account OpenProject itself acts
# as. On 15-18 its resource is a "User" like any other (_type "User", admin), so
# it is told apart by its empty login: every person's account has one. The
# other built-in principals with no login (Anonymous, Deleted user) can't hold
# an API key. A login the caller isn't allowed to see is absent, not empty.

SYSTEM_USER_NOTE = (
    "This API key belongs to OpenProject's built-in System user, an internal "
    "account, not a person. Everything done with it is attributed to "
    '"System", and the System user can\'t be a project member or an assignee '
    "(OpenProject refuses with a 422). Use the API key of a real user."
)


def is_system_user(user: Mapping[str, Any]) -> bool:
    """Whether a user resource (e.g. /users/me) is OpenProject's System user."""
    return "login" in user and not user["login"]
