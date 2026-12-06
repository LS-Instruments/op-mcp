"""Connection and permission checking tools."""

from collections.abc import Mapping
from typing import Any

from openproject_mcp import compat
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import connection as connection_mapping
from openproject_mcp.params import READ_ONLY
from openproject_mcp.registry import Area
from openproject_mcp.results import Notice
from openproject_mcp.results.connection import Connection, CurrentUser
from openproject_mcp.services.users import SYSTEM_USER_NOTE, is_system_user
from openproject_mcp.tool_errors import OPENPROJECT_ERROR, failure

AREA = Area("connection", "Connection and permissions")


async def _me(client: OpenProjectClient) -> Any:
    """The API key's own user (/users/me), for test_connection's warning when
    it is the System user (#236); None when the read fails.

    Best effort: one extra GET /users/me. The connection test has already
    succeeded by then, so nothing that goes wrong here may fail it.
    """
    try:
        return await client.check_permissions()
    except Exception:
        return None


def _system_user_notices(user: Any) -> list[Notice]:
    """The notice that the API key belongs to OpenProject's System user, when
    ``user`` (/users/me) is that user (#236); else none."""
    if isinstance(user, Mapping) and is_system_user(user):
        return [Notice(code="system_user", field=None, message=SYSTEM_USER_NOTE)]
    return []


@AREA.tool(annotations=READ_ONLY)
async def test_connection(client: OpenProjectClient = CLIENT) -> Connection:
    """Test the connection to the OpenProject API.

    Returns the connection status, the instance name, the OpenProject version
    and whether that version is supported (the last four major versions).
    OpenProject reports its version only to admin API keys. Useful for
    checking the API key and that the server is reachable. Also warns when the
    API key belongs to OpenProject's built-in System user.
    """
    result = await client.test_connection()
    version = result.get("coreVersion") or None
    compat.remember_version(client, version)

    notices = _system_user_notices(await _me(client))
    return connection_mapping.connection(result, notices)


@AREA.tool(annotations=READ_ONLY)
async def check_permissions(client: OpenProjectClient = CLIENT) -> CurrentUser:
    """Show who the API key belongs to: user ID, name, email, login, status,
    and whether the user is an admin.

    The ID is the connected user's: pass it as user_id or assignee_id when a
    request is about "me" (e.g. list_time_entries, list_work_packages). Also
    useful for debugging permission problems (admin or not). Says when the key
    belongs to OpenProject's built-in System user, an internal account that
    can't be a project member or an assignee.
    """
    result = await client.check_permissions()

    if not result:
        raise failure(
            OPENPROJECT_ERROR,
            "OpenProject returned no information about this API key",
        )

    return connection_mapping.current_user(result, _system_user_notices(result))
