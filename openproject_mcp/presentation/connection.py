"""The Markdown of the connection results (tools/connection.py).

The text carries every fact the structured content carries (ADR 0006, #277
area 1). test_connection says whether op-mcp supports the version in a line
of its own, from the published ``supported``: "yes", "no", or "unknown" for
a version that isn't reported or can't be read. A notice says why for a
version that is too old, too new or unreadable; for one that isn't
reported, the version line says so. check_permissions prints a null email as "N/A", as when the email
is left out, where 1.x printed "None" (no recorded answer has one). The
notices are the warnings the text printed: a version op-mcp doesn't call
supported, and the System user.
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import notices_block, yes_no
from openproject_mcp.results.connection import Connection, CurrentUser

# Whether op-mcp supports the version, as the text says it.
SUPPORTED = {True: "yes", False: "no", None: "unknown"}


@render.register
def _(result: Connection) -> str:
    text = "✅ API connection successful!\n\n"
    if result.instance_name:
        text += f"**Instance**: {result.instance_name}\n"
    if result.openproject_version:
        text += f"**OpenProject version**: {result.openproject_version}\n"
    else:
        text += (
            "**OpenProject version**: not reported to this API key; "
            "version-specific checks are skipped.\n"
        )
    text += f"**Supported**: {SUPPORTED[result.supported]}\n"
    return text + notices_block(result.notices)


@render.register
def _(result: CurrentUser) -> str:
    email = "N/A" if result.email is None else result.email
    text = "✅ User Permissions Retrieved\n\n"
    text += f"**ID**: {result.id}\n"
    text += f"**Name**: {result.name}\n"
    text += f"**Email**: {email}\n"
    text += f"**Login**: {result.login or '(empty)'}\n"
    text += f"**Status**: {result.status}\n"
    text += f"**Admin**: {yes_no(result.admin)}\n"
    return text + notices_block(result.notices)
