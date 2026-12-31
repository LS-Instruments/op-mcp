"""The results of the attachments tools (tools/attachments.py).

No hidden fields: the text prints only what the payload carries. The author
is the link's title, which is the reference's name (a user link is never
undisclosed), and createdAt is printed from the timestamp in the form
OpenProject sends it (#277, Q2).

What an attachment is attached to was left out of 2.0 (#277, Q15: adding it
later is minor). It is published since 2.1 as Q15's option (c), decided on
#539: ``container``, a reference, and ``container_kind``, a vocabulary
string (``work_package``, ``wiki_page``, and every other kind OpenProject
links), so that no container is dropped. An attachment already on a wiki
page is how a user finds the page's ID (#539).
"""

from datetime import datetime

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel


class Attachment(ResultModel):
    """An attachment: its metadata, not its content (see download_attachment),
    and what it is attached to."""

    id: int = Field(
        description="Attachment ID: what get_attachment, download_attachment and "
        "delete_attachment take as attachment_id."
    )
    file_name: str = Field(description="The file's name.")
    size_bytes: int = Field(description="The file's size, in bytes.")
    content_type: str = Field(
        description="The file's media type, as OpenProject detected it "
        "(text/plain, application/pdf...)."
    )
    description: str | None = Field(
        description="Its description, as plain text; null when it has none."
    )
    author: Ref = Field(description="Who uploaded it.")
    created_at: datetime = Field(description="When it was uploaded.")
    status: str = Field(
        description="Its status in OpenProject. uploaded or scanned: a "
        "finished upload. Any other is not: prepared (a direct upload not "
        "finished yet), quarantined (a virus scan found a threat), rescan "
        "(waiting for another scan), and from OpenProject 18 import_prepared "
        "and import_failed. OpenProject may add others."
    )
    container: Ref | None = Field(
        description="What it is attached to (its kind is container_kind); "
        "null when OpenProject gives no container link. The ID of a wiki_page "
        "container is what get_wiki_page and upload_attachment take as "
        "wiki_page_id; of a work_package one, what they take as "
        "work_package_id."
    )
    container_kind: str | None = Field(
        description="What kind of item the container is: work_package, "
        "wiki_page, news, forum_message, document, budget, meeting, activity "
        "or grid; unknown for a container the API key's user can't see. "
        "OpenProject may add others, published by the name of their API "
        "path. Null when container is null."
    )


class AttachmentList(ResultModel):
    """The attachments of a work package."""

    work_package_id: int = Field(
        description="The work package whose attachments these are."
    )
    items: list[Attachment] = Field(description="The attachments.")
    page: Page = Field(description="Where these attachments sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class WikiPage(ResultModel):
    """A wiki page, as get_wiki_page reads it: its title, its project and the
    files attached to it. OpenProject's API gives no page text."""

    id: int = Field(
        description="Wiki page ID: what get_wiki_page and upload_attachment "
        "take as wiki_page_id."
    )
    title: str = Field(description="The page's title.")
    project: Ref = Field(description="The project whose wiki holds the page.")
    attachments: list[Attachment] = Field(
        description="Every file attached to the page; [] when it has none."
    )


class UploadedAttachment(Attachment):
    """The attachment upload_attachment created, as OpenProject returned it."""


class DownloadedAttachment(ResultModel):
    """What download_attachment did: the file it saved, or its content, as text
    or as base64."""

    id: int = Field(description="The attachment's ID.")
    file_name: str = Field(description="The attachment's file name.")
    content_type: str = Field(
        description="The file's media type, as OpenProject detected it (the "
        "content_type get_attachment gives), not the Content-Type header it "
        "serves the file with."
    )
    size_bytes: int = Field(description="The size of the file downloaded, in bytes.")
    saved_to: str | None = Field(
        description="Where the file was saved, on the machine the server runs "
        "on (relative to the server's files directory when it is reached over "
        "HTTP); null when its content is returned instead."
    )
    text: str | None = Field(
        description="The file's content, as text (UTF-8), cut to "
        "max_inline_chars characters when truncated is true; null when the "
        "file was saved, or returned as base64, instead."
    )
    truncated: bool = Field(
        description="true when text holds only the first max_inline_chars "
        "characters of the file; false when it holds the whole file, or the "
        "file was saved or returned as base64."
    )
    content_base64: str | None = Field(
        description="The whole file, encoded as base64 (RFC 4648, padded, "
        "without line breaks), when as_base64 asked for it; null otherwise."
    )


class DeletedAttachment(ResultModel):
    """The attachment delete_attachment deleted."""

    id: int = Field(description="ID of the deleted attachment.")
