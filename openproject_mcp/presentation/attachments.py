"""The Markdown of the attachments results (tools/attachments.py).

The text is the one the tools wrote before they returned result models,
byte for byte (ADR 0002, part 6): ``tests/test_cov_attachments.py``,
``tests/test_attachment_tools.py`` and ``tests/contract/test_contract.py``
compare it with ``utils.formatting``'s attachment formatters. What it
doesn't say yet that the structured content carries, the parity check lists
in ``tests/parity_lists.py`` (GAPS), for the area's parity text pull
request (ADR 0006, Q7 (b1)).

createdAt is printed from the timestamp in the form OpenProject sends it
(``sent_time``; #277, Q2), and the author by the reference's name, the
author link's title.
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import sent_time
from openproject_mcp.results.attachments import (
    Attachment,
    AttachmentList,
    DeletedAttachment,
    DownloadedAttachment,
    UploadedAttachment,
)


def _attachment(attachment: Attachment) -> str:
    """An attachment as a list item, as list_attachments and get_attachment
    show it."""
    text = f"- **{attachment.file_name}** (ID: {attachment.id})\n"
    text += f"  Size: {attachment.size_bytes} bytes | Type: {attachment.content_type}\n"
    if attachment.description:
        text += f"  Description: {attachment.description}\n"
    if attachment.author.name:
        text += f"  Author: {attachment.author.name}\n"
    text += f"  Created: {sent_time(attachment.created_at)}\n"
    return text + "\n"


@render.register
def _(result: AttachmentList) -> str:
    if not result.items:
        return f"No attachments found for work package #{result.work_package_id}."
    text = (
        f"✅ **Attachments for Work Package #{result.work_package_id} "
        f"({len(result.items)}):**\n\n"
    )
    return text + "".join(_attachment(item) for item in result.items)


@render.register
def _(result: Attachment) -> str:
    return f"✅ **Attachment #{result.id}**\n\n" + _attachment(result)


@render.register
def _(result: UploadedAttachment) -> str:
    text = "✅ Attachment uploaded successfully!\n\n"
    text += f"**ID**: #{result.id}\n"
    text += f"**File**: {result.file_name}\n"
    text += f"**Size**: {result.size_bytes} bytes\n"
    if result.content_type:
        text += f"**Type**: {result.content_type}\n"
    return text


@render.register
def _(result: DownloadedAttachment) -> str:
    size = result.size_bytes
    if result.text is None:
        return f"✅ Downloaded '{result.file_name}' ({size} bytes) to {result.saved_to}"
    text = result.text
    if result.truncated:
        text += f"\n\n... [truncated, {size} bytes total]"
    return f"✅ **{result.file_name}** ({result.content_type}, {size} bytes):\n\n{text}"


@render.register
def _(result: DeletedAttachment) -> str:
    return f"✅ Attachment #{result.id} deleted successfully."
