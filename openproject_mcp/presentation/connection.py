"""The Markdown of the connection results (tools/connection.py).

The text is the one the tools wrote before they returned result models,
byte for byte (ADR 0002, part 6): ``tests/test_connection_tools.py`` and
``tests/contract/test_contract.py`` compare it with ``utils.formatting``'s
``format_connection`` and ``format_current_user``. One answer, which none
of the recorded ones is, prints otherwise: a /users/me whose email is null
printed "**Email**: None" and now prints "**Email**: N/A", as when the email
is left out. The notices are the warnings the text printed: a version op-mcp
doesn't call supported, and the System user.
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import notices_block, yes_no
from openproject_mcp.results.connection import Connection, CurrentUser


@render.register
def _(result: Connection) -> str:
    text = "✅ API connection successful!\n\n"
    if result.instance_name:
        text += f"**Instance**: {result.instance_name}\n"
    if result.openproject_version:
        text += f"**OpenProject version**: {result.openproject_version}\n"
        if result.supported:
            text += "**Supported**: yes\n"
    else:
        text += (
            "**OpenProject version**: not reported to this API key; "
            "version-specific checks are skipped.\n"
        )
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
