"""User queries (issue #43)."""

import asyncio
from collections.abc import Iterable, Mapping
from typing import Any

from openproject_mcp.api.errors import OpenProjectError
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


# Who made a change (#355). OpenProject links an activity's user with its
# href alone (15.5.1, 16.6.10, 17.9.10, 18.0.1:
# lib/api/v3/activities/activity_representer.rb), and the activities
# collection can't embed it. The principals collection's ``id`` filter can't
# stand in for the lookups: it refuses the whole request (400) when one ID
# isn't visible to the API key (Queries::Principals::Filters::IdFilter checks
# every value against Principal.visible), and it never returns the System or
# the Deleted user (not_builtin). So each distinct user is read once, with
# GET /users/{id}, a few at a time.

NAME_LOOKUPS = 4  # users read at the same time


async def names(client: Any, user_ids: Iterable[int]) -> dict[int, str]:
    """The names of these users, by ID: one GET /users/{id} per distinct ID,
    at most ``NAME_LOOKUPS`` at the same time.

    A user whose lookup fails has no entry, and the caller prints "Unknown".
    The names only label activities already read, so a lookup never fails the
    call (like tools/users.py ``_role_kinds``), and one failure costs only that
    user's name. A lookup fails for a user the API key can't see (OpenProject
    answers 404 from 16.6.2 on; 403 is taken the same way; before 16.6.2 every
    key sees every user), or on its own (a 5xx, a timeout). Since no lookup
    raises an OpenProjectError, ``gather`` never stops part-way with lookups
    still running. The built-in users have names of their own ("System", and
    "Deleted user" in the key's language) where the key can see them.
    """
    gate = asyncio.Semaphore(NAME_LOOKUPS)

    async def name_of(user_id: int) -> str | None:
        async with gate:
            try:
                user = await client.get_user(user_id)
            except OpenProjectError:
                return None
        name = user.get("name")
        return name if isinstance(name, str) and name else None

    distinct = sorted(set(user_ids))
    found = await asyncio.gather(*(name_of(user_id) for user_id in distinct))
    return {
        user_id: name for user_id, name in zip(distinct, found, strict=True) if name
    }
