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
- each attachment's status, on every list line and in every detail, with
  "(not a finished upload)" after any status but uploaded and scanned
  (#449);
- what each attachment is attached to: its container's kind as the
  published value, its ID and its name ("wiki_page #4 Contract report",
  "meeting #5 Weekly"), "(one you can't see)" for a container without
  either, and "nothing" when there is no container link (#539);
- get_wiki_page gives the page's ID, title and project, by name and ID,
  then each attachment as get_attachment does, or "none";
- upload_attachment's confirmation gives the new attachment as
  get_attachment does: its description, author, upload time and status
  too;
- download_attachment names the attachment's ID and content type, and both
  its lines say, before the file's own text, whether the whole file is
  given: "the whole file", or for cut inline text "the first 5 characters"
  ("the first character" for one; the cut counts characters, the size
  bytes). A file returned as base64 says so there: "the whole file, as
  base64" (#297).

createdAt is printed from the timestamp in the form OpenProject sends it
(``sent_time``; #277, Q2), in a list too. A list prints each description
and author name on one line, its lines joined with single spaces, so a line
break in either can't start a line that reads as another attachment (#423:
OpenProject 15-18 keep line breaks in both; a description of whitespace only
gets no line there); get_attachment and upload_attachment print them as
OpenProject sent them. A file name needs no joining: OpenProject stores it
with every character outside letters, digits and ".-+_" replaced by "_".
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    list_value,
    notices_block,
    one_line,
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
    WikiPage,
)

NOUN = "attachments"
SINGULAR = "attachment"
# An author the API key can't see: a reference without ID or name. A user
# link is never undisclosed, so OpenProject doesn't send one; the wording is
# versions' for a hidden project.
HIDDEN_AUTHOR = "hidden (a user you can't see)"
# The statuses of a finished upload (results.attachments.Attachment.status).
FINISHED = ("uploaded", "scanned")


def _status(status: str) -> str:
    """An attachment's status, saying when it isn't a finished upload (#449).
    A value of OpenProject's enum: it holds no line break."""
    if status in FINISHED:
        return status
    return f"{status} (not a finished upload)"


def _author(author: Ref, *, listed: bool = False) -> str:
    """The author: its name and ID ("Ada Lovelace (ID: 3)"), "Unknown
    Author (ID: 9)" for a link without a title, "hidden" for one the API key
    can't see; ``listed``, the name as a list prints it (``list_value``: on
    one line, #423, quoted when it could read as list syntax, #463)."""
    if author.id is None and author.name is None:
        return HIDDEN_AUTHOR
    name = author.name or "Unknown Author"
    if listed:
        name = list_value(name)
    return name if author.id is None else f"{name} (ID: {author.id})"


def _container(attachment: Attachment, *, listed: bool = False) -> str:
    """What the attachment is attached to: its container's kind as the
    published value, its ID and its name ("wiki_page #4 Contract report");
    ``listed``, the name as a list prints it (``list_value``)."""
    container = attachment.container
    if container is None:
        return "nothing"
    kind = attachment.container_kind or "unknown"
    if container.id is None and container.name is None:
        return f"{kind} (one you can't see)"
    name = container.name
    if name is not None and listed:
        name = list_value(name)
    parts = [kind, None if container.id is None else f"#{container.id}", name]
    return " ".join(part for part in parts if part is not None)


def attachment_entry(attachment: Attachment, *, listed: bool = False) -> str:
    """An attachment as a list item, as list_attachments and get_attachment
    show it; ``listed``, in a list, with its description and author name on
    one line (#423)."""
    flat = one_line if listed else str
    description = flat(attachment.description or "")
    text = f"- **{attachment.file_name}** (ID: {attachment.id})\n"
    text += f"  Size: {attachment.size_bytes} bytes | Type: {attachment.content_type}\n"
    if description:
        text += f"  Description: {description}\n"
    text += f"  Author: {_author(attachment.author, listed=listed)}\n"
    text += f"  Created: {sent_time(attachment.created_at)}\n"
    text += f"  Status: {_status(attachment.status)}\n"
    text += f"  Attached to: {_container(attachment, listed=listed)}\n"
    return text + "\n"


@render.register
def _(result: AttachmentList) -> str:
    footer = pagination_footer(result.page, NOUN, singular=SINGULAR)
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
    text += "".join(attachment_entry(item, listed=True) for item in result.items)
    return text + footer + notices_block(result.notices)


@render.register
def _(result: Attachment) -> str:
    return f"✅ **Attachment #{result.id}**\n\n" + attachment_entry(result)


@render.register
def _(result: WikiPage) -> str:
    project = result.project
    name = project.name or "Unknown Project"
    text = f"✅ **Wiki page #{result.id}: {result.title}**\n\n"
    text += "Project: " + (name if project.id is None else f"{name} (ID: {project.id})")
    if not result.attachments:
        return text + "\nAttachments: none\n"
    # A bullet list, as list_attachments prints one: a line break in a
    # description can't start another item (#423).
    text += f"\n\n**Attachments ({len(result.attachments)}):**\n\n"
    items = (attachment_entry(item, listed=True) for item in result.attachments)
    return text + "".join(items)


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
    text += f"**Status**: {_status(result.status)}\n"
    text += f"**Attached to**: {_container(result)}\n"
    return text


@render.register
def _(result: DownloadedAttachment) -> str:
    size = result.size_bytes
    about = f"ID: {result.id}, {result.content_type}, {size} bytes"
    if result.text is None:
        # A saved file, or one returned as base64, is always whole: truncated is
        # true only for text. The text still states truncated in every state the
        # result can hold, as tests/parity.py's boolean_findings requires, so
        # this branch stays.
        whole = "only part of it" if result.truncated else "the whole file"
        if result.content_base64 is not None:
            return (
                f"✅ **{result.file_name}** ({about}, {whole}, as base64):\n\n"
                f"{result.content_base64}"
            )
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
