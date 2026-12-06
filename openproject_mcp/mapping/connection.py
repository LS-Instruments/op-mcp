"""The API root and /users/me (``api.types.User``) as the connection tools'
results."""

from collections.abc import Mapping, Sequence
from typing import Any

from openproject_mcp import compat
from openproject_mcp.api.types import User
from openproject_mcp.results import Notice
from openproject_mcp.results.connection import Connection, CurrentUser


def connection(root: Mapping[str, Any], notices: Sequence[Notice] = ()) -> Connection:
    """What test_connection read from the API root: the instance's name, the
    version OpenProject reports (to admin keys only) and whether op-mcp
    supports it, with a notice saying why not (compat.version_support), then
    ``notices``."""
    version = root.get("coreVersion") or None
    support = compat.version_support(version)
    found = []
    if support.code is not None and support.warning is not None:
        found.append(
            Notice(code=support.code, field="supported", message=support.warning)
        )
    return Connection(
        instance_name=root.get("instanceName") or None,
        openproject_version=version,
        supported=support.supported,
        notices=[*found, *notices],
    )


def current_user(user: User, notices: Sequence[Notice] = ()) -> CurrentUser:
    """The API key's own user, from /users/me.

    OpenProject always sends a user their own login and status, and
    ``admin`` only to admins (15-18: user_representer.rb), so for this user
    a missing ``admin`` means no.
    """
    return CurrentUser(
        id=user["id"],
        name=user["name"],
        email=user.get("email"),
        login=user["login"],
        status=user["status"],
        admin=user.get("admin") is True,
        notices=list(notices),
    )
