"""Connection and permission checking tools."""

from typing import Any

from openproject_mcp import compat
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.params import READ_ONLY
from openproject_mcp.registry import Area
from openproject_mcp.tool_errors import OPENPROJECT_ERROR, failure
from openproject_mcp.utils.formatting import format_connection, format_current_user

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


@AREA.tool(annotations=READ_ONLY)
async def test_connection(client: OpenProjectClient = CLIENT) -> str:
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

    return format_connection(result, await _me(client))


@AREA.tool(annotations=READ_ONLY)
async def check_permissions(client: OpenProjectClient = CLIENT) -> str:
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

    return format_current_user(result)
