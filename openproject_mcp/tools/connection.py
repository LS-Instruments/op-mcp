"""Connection and permission checking tools."""

from openproject_mcp import compat
from openproject_mcp.params import READ_ONLY
from openproject_mcp.server import get_client, mcp
from openproject_mcp.tool_errors import OPENPROJECT_ERROR, failure, tool_error
from openproject_mcp.utils.formatting import yes_no


@mcp.tool(output_schema=None, annotations=READ_ONLY)
async def test_connection() -> str:
    """Test the connection to the OpenProject API.

    Returns the connection status, the instance name, the OpenProject version
    and whether that version is supported (the last four major versions).
    OpenProject reports its version only to admin API keys. Useful for
    checking the API key and that the server is reachable.
    """
    try:
        client = get_client()
        result = await client.test_connection()
        version = result.get("coreVersion") or None
        compat.remember_version(client, version)

        text = "✅ API connection successful!\n\n"
        if result.get("instanceName"):
            text += f"**Instance**: {result['instanceName']}\n"
        if version:
            text += f"**OpenProject version**: {version}\n"
            warning = compat.support_warning(version)
            text += f"\n⚠️ {warning}\n" if warning else "**Supported**: yes\n"
        else:
            text += (
                "**OpenProject version**: not reported to this API key; "
                "version-specific checks are skipped.\n"
            )
        return text

    except Exception as e:
        raise tool_error(e, f"Connection test failed: {e}") from e


@mcp.tool(output_schema=None, annotations=READ_ONLY)
async def check_permissions() -> str:
    """Show who the API key belongs to: user ID, name, email, login, status,
    and whether the user is an admin.

    The ID is the connected user's: pass it as user_id or assignee_id when a
    request is about "me" (e.g. list_time_entries, list_work_packages). Also
    useful for debugging permission problems (admin or not).
    """
    try:
        client = get_client()
        result = await client.check_permissions()

        if not result:
            raise failure(
                OPENPROJECT_ERROR,
                "OpenProject returned no information about this API key",
            )

        text = "✅ User Permissions Retrieved\n\n"
        text += f"**ID**: {result.get('id', 'Unknown')}\n"
        text += f"**Name**: {result.get('name', 'Unknown')}\n"
        text += f"**Email**: {result.get('email', 'N/A')}\n"
        text += f"**Login**: {result.get('login', 'N/A')}\n"
        text += f"**Status**: {result.get('status', 'Unknown')}\n"
        text += f"**Admin**: {yes_no(result.get('admin'))}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to check permissions: {e}") from e
