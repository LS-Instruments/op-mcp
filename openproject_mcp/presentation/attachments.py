"""The Markdown of the attachments results (tools/attachments.py).

The text carries every fact the structured content carries (ADR 0006, #277
area 2):

- each attachment's author by name and ID ("Ada Lovelace (ID: 3)"), from
  the published reference; an author link without a title reads "Unknown
  Author (ID: 9)", as in news, and a reference with neither, which
  OpenProject doesn't send for a user, "hidden (a user you can't see)", as
  versions word a hidden project;
- in a list, the notices, the safety limit's warning and the footer, which
  says when the list is whole ("Showing 1-2 of 2 attachments total: the
  whole list"; "1 attachment" for one, #418) and gives an empty page past
  the end its total, although list_attachments reads the whole list today
  and sends no notice;
- upload_attachment's confirmation gives the new attachment as
  get_attachment does: its description, author and upload time too;
- download_attachment names the attachment's ID and content type, and both
  its lines say, before the file's own text, whether the whole file is
  given: "the whole file", or for cut inline text "the first 5 characters"
  ("the first character" for one; the cut counts characters, the size
  bytes).

createdAt is printed from the timestamp in the form OpenProject sends it
(``sent_time``; #277, Q2), in a list too. A description is printed as
OpenProject sent it, also in a list (as in versions, #423).
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    notices_block,
    pagination_footer,
    sent_time,
    truncation_warning,
)
from openproject_mcp.results import Ref
from openproject_mcp.results.attachments import (
    Attachment,
    AttachmentList,
    DeletedAttachment,
    DownloadedAttachment,
    UploadedAttachment,
)

NOUN = "attachments"
SINGULAR = "attachment"
# An author the API key can't see: a reference without ID or name. A user
# link is never undisclosed, so OpenProject doesn't send one; the wording is
# versions' for a hidden project.
HIDDEN_AUTHOR = "hidden (a user you can't see)"


def _author(author: Ref) -> str:
    """The author: its name and ID ("Ada Lovelace (ID: 3)"), "Unknown
    Author (ID: 9)" for a link without a title, "hidden" for one the API key
    can't see."""
    if author.id is None and author.name is None:
        return HIDDEN_AUTHOR
    name = author.name or "Unknown Author"
    return name if author.id is None else f"{name} (ID: {author.id})"


def _attachment(attachment: Attachment) -> str:
    """An attachment as a list item, as list_attachments and get_attachment
    show it."""
    text = f"- **{attachment.file_name}** (ID: {attachment.id})\n"
    text += f"  Size: {attachment.size_bytes} bytes | Type: {attachment.content_type}\n"
    if attachment.description:
        text += f"  Description: {attachment.description}\n"
    text += f"  Author: {_author(attachment.author)}\n"
    text += f"  Created: {sent_time(attachment.created_at)}\n"
    return text + "\n"


@render.register
def _(result: AttachmentList) -> str:
    footer = pagination_footer(result.page, NOUN, say_complete=True, singular=SINGULAR)
    if not result.items:
        # An empty list, or an empty page of a longer one: the footer says
        # where the page is and how many attachments the list holds in all.
        head = (
            f"✅ No attachments for work package #{result.work_package_id} "
            "on this page.\n"
            if footer
            else f"No attachments found for work package #{result.work_package_id}."
        )
        return head + footer + notices_block(result.notices)
    text = (
        f"✅ **Attachments for Work Package #{result.work_package_id} "
        f"({len(result.items)}):**\n\n"
    )
    text += truncation_warning(result.page, NOUN)
    text += "".join(_attachment(item) for item in result.items)
    return text + footer + notices_block(result.notices)


@render.register
def _(result: Attachment) -> str:
    return f"✅ **Attachment #{result.id}**\n\n" + _attachment(result)


@render.register
def _(result: UploadedAttachment) -> str:
    text = "✅ Attachment uploaded successfully!\n\n"
    text += f"**ID**: #{result.id}\n"
    text += f"**File**: {result.file_name}\n"
    text += f"**Size**: {result.size_bytes} bytes\n"
    text += f"**Type**: {result.content_type}\n"
    if result.description:
        text += f"**Description**: {result.description}\n"
    text += f"**Author**: {_author(result.author)}\n"
    text += f"**Created**: {sent_time(result.created_at)}\n"
    return text


@render.register
def _(result: DownloadedAttachment) -> str:
    size = result.size_bytes
    about = f"ID: {result.id}, {result.content_type}, {size} bytes"
    if result.text is None:
        # A saved file is always whole: truncated is true only for text. The
        # text still states truncated in every state the result can hold, as
        # tests/parity.py's boolean_findings requires, so this branch stays.
        whole = "only part of it" if result.truncated else "the whole file"
        return (
            f"✅ Downloaded '{result.file_name}' ({about}, {whole}) to "
            f"{result.saved_to}"
        )
    # Whether the text is whole is said in the header, outside the file's own
    # text, which could end in anything. The cut is in characters
    # (max_inline_chars), so the header counts characters.
    text = result.text
    if not result.truncated:
        shown = "the whole file"
    elif len(text) == 1:
        shown = "the first character"
    else:
        shown = f"the first {len(text)} characters"
    return f"✅ **{result.file_name}** ({about}, {shown}):\n\n{text}"


@render.register
def _(result: DeletedAttachment) -> str:
    return f"✅ Attachment #{result.id} deleted successfully."
