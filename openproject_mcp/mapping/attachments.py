"""Attachments (``api.types.Attachment``) and downloads as the attachments
tools' results.

OpenProject 15-18 send every attachment's file name, size, content type
(validated present), description (plain text, "" for none), author link
(every attachment has an author: a deleted user's are reassigned to
OpenProject's Deleted user), createdAt and status (an enum with a default,
#449) (attachment_representer.rb, attachment.rb; every recorded response):
the mapping is strict, so an answer without one is an "Internal error"
(#277, Q6), and the author, the time and the status are never null.

The container link (``_links.container``) says what an attachment is on:
the path segment before its ID, "work_packages" or "wiki_pages"
(attachment_representer.rb; every recorded response). Any other container,
or none, leaves both references null.
"""

from collections.abc import Mapping
from typing import Any

from openproject_mcp.api.types import Attachment, Collection, WikiPage
from openproject_mcp.mapping.base import page_of_list, ref_of_link, timestamp_of
from openproject_mcp.results import Ref
from openproject_mcp.results.attachments import Attachment as AttachmentResult
from openproject_mcp.results.attachments import (
    AttachmentList,
    DeletedAttachment,
    DownloadedAttachment,
    UploadedAttachment,
)
from openproject_mcp.results.attachments import WikiPage as WikiPageResult

# The result field each container's path segment fills.
_CONTAINER_FIELDS = {"work_packages": "work_package", "wiki_pages": "wiki_page"}


def _containers(link: Mapping[str, Any] | None) -> dict[str, Ref | None]:
    """The work package and the wiki page an attachment's container link
    points to: the one its path names, the other null; both null for any
    other container ("/api/v3/meetings/5") or none."""
    containers: dict[str, Ref | None] = dict.fromkeys(_CONTAINER_FIELDS.values())
    href = str((link or {}).get("href") or "")
    segments = href.rstrip("/").split("/")
    field = _CONTAINER_FIELDS.get(segments[-2]) if len(segments) > 1 else None
    if field is not None:
        containers[field] = ref_of_link(link)
    return containers


def _fields(attachment: Attachment) -> dict[str, Any]:
    """The fields of ``Attachment``. OpenProject sends "" for an attachment
    without a description, which is null here."""
    links = attachment.get("_links") or {}
    return {
        "id": attachment["id"],
        "file_name": attachment["fileName"],
        "size_bytes": attachment["fileSize"],
        "content_type": attachment["contentType"],
        "description": (attachment.get("description") or {}).get("raw") or None,
        "author": ref_of_link(links.get("author")),
        "created_at": timestamp_of(attachment.get("createdAt")),
        "status": attachment["status"],
        **_containers(links.get("container")),
    }


def attachment(attachment: Attachment) -> AttachmentResult:
    """An attachment's metadata, as get_attachment and list_attachments show
    it."""
    return AttachmentResult(**_fields(attachment))


def attachment_list(
    result: Collection[Attachment], work_package_id: int
) -> AttachmentList:
    """The attachments list_attachments read for work package
    ``work_package_id``: the whole list, which OpenProject doesn't page."""
    elements = (result.get("_embedded") or {}).get("elements") or []
    items = [attachment(element) for element in elements]
    return AttachmentList(
        work_package_id=work_package_id,
        items=items,
        page=page_of_list(items),
        notices=[],
    )


def wiki_page(page: WikiPage) -> WikiPageResult:
    """A wiki page as get_wiki_page shows it, with every attachment
    OpenProject embeds (its attachments collection isn't paged). OpenProject
    15-18 send the title, the project link and the embedded collection
    (wiki_page.json of every major): the mapping is strict, like an
    attachment's."""
    attachments = page["_embedded"]["attachments"]
    elements = (attachments.get("_embedded") or {}).get("elements") or []
    fields: dict[str, Any] = {
        "id": page["id"],
        "title": page["title"],
        # A null link fails the model: every page is in a project.
        "project": ref_of_link(page["_links"]["project"]),
        "attachments": [attachment(element) for element in elements],
    }
    return WikiPageResult(**fields)


def uploaded_attachment(attachment: Attachment) -> UploadedAttachment:
    """The attachment upload_attachment created, as OpenProject returned it."""
    return UploadedAttachment(**_fields(attachment))


def saved_download(
    attachment_id: int, file_name: str, content_type: str, size: int, saved_to: str
) -> DownloadedAttachment:
    """A download written to ``saved_to``: no text."""
    return DownloadedAttachment(
        id=attachment_id,
        file_name=file_name,
        content_type=content_type,
        size_bytes=size,
        saved_to=saved_to,
        text=None,
        truncated=False,
    )


def inline_download(
    attachment_id: int,
    file_name: str,
    content_type: str,
    size: int,
    text: str,
    max_chars: int,
) -> DownloadedAttachment:
    """A download returned as its text, cut to its first ``max_chars``
    characters when it is longer."""
    truncated = len(text) > max_chars
    return DownloadedAttachment(
        id=attachment_id,
        file_name=file_name,
        content_type=content_type,
        size_bytes=size,
        saved_to=None,
        text=text[:max_chars] if truncated else text,
        truncated=truncated,
    )


def deleted_attachment(attachment_id: int) -> DeletedAttachment:
    """The attachment delete_attachment deleted."""
    return DeletedAttachment(id=attachment_id)
