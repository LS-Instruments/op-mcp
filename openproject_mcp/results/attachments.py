"""The results of the attachments tools (tools/attachments.py).

No hidden fields: the text prints only what the payload carries. The author
is the link's title, which is the reference's name (a user link is never
undisclosed), and createdAt is printed from the timestamp in the form
OpenProject sends it (#277, Q2).
"""

from datetime import datetime

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel


# What an attachment is attached to isn't published (#277, Q15).
class Attachment(ResultModel):
    """An attachment: its metadata, not its content (see download_attachment).
    What it is attached to (a work package, a wiki page, a meeting...) isn't
    included."""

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


class AttachmentList(ResultModel):
    """The attachments of a work package."""

    work_package_id: int = Field(
        description="The work package whose attachments these are."
    )
    items: list[Attachment] = Field(description="The attachments.")
    page: Page = Field(description="Where these attachments sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class UploadedAttachment(Attachment):
    """The attachment upload_attachment created, as OpenProject returned it."""


class DownloadedAttachment(ResultModel):
    """What download_attachment did: the file it saved, or its text."""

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
        "HTTP); null when its text is returned instead."
    )
    text: str | None = Field(
        description="The file's content, as text (UTF-8), cut to "
        "max_inline_chars characters when truncated is true; null when the "
        "file was saved instead."
    )
    truncated: bool = Field(
        description="true when text holds only the first max_inline_chars "
        "characters of the file; false when it holds the whole file, or the "
        "file was saved."
    )


class DeletedAttachment(ResultModel):
    """The attachment delete_attachment deleted."""

    id: int = Field(description="ID of the deleted attachment.")
