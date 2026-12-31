"""Attachments (``api.types.Attachment``) and downloads as the attachments
tools' results.

OpenProject 15-18 send every attachment's file name, size, content type
(validated present), description (plain text, "" for none), author link
(every attachment has an author: a deleted user's are reassigned to
OpenProject's Deleted user), createdAt and status (an enum with a default,
#449) (attachment_representer.rb, attachment.rb; every recorded response):
the mapping is strict, so an answer without one is an "Internal error"
(#277, Q6), and the author, the time and the status are never null.

The container link (``_links.container``) says what an attachment is on,
and the path segment before its ID ("work_packages", "wiki_pages") its
kind (attachment_representer.rb; every recorded response). The kinds come
from a fixed table of the paths OpenProject v18.0.1 links its attachable
items at (path_helper.rb; decided on #539): no singular is guessed, as
"news" and "messages" (forum messages) show. Every kind is kept: any other
segment is published as it is, its hyphens as underscores, and a link
without one (the undisclosed URN of a container the key can't see)
"unknown". No link, or a null href, is no container.
"""

import base64
from collections.abc import Mapping
from typing import Any

from openproject_mcp.api.types import Attachment, Collection, WikiPage
from openproject_mcp.mapping.base import page_of_list, ref_of_link, timestamp_of
from openproject_mcp.results.attachments import Attachment as AttachmentResult
from openproject_mcp.results.attachments import (
    AttachmentList,
    DeletedAttachment,
    DownloadedAttachment,
    UploadedAttachment,
)
from openproject_mcp.results.attachments import WikiPage as WikiPageResult

# The path segment OpenProject links each attachable item at, and its kind
# (path_helper.rb at v18.0.1). Forum messages are /api/v3/messages/{id}.
_CONTAINER_KINDS = {
    "work_packages": "work_package",
    "wiki_pages": "wiki_page",
    "news": "news",
    "messages": "forum_message",
    "documents": "document",
    "budgets": "budget",
    "meetings": "meeting",
    "activities": "activity",
    "grids": "grid",
}
UNKNOWN_KIND = "unknown"


def container_kind_of_href(href: str) -> str:
    """The kind of item an attachment's container href points to, from the
    path segment before its ID: "/api/v3/wiki_pages/4" -> "wiki_page",
    "/api/v3/messages/3" -> "forum_message" (``_CONTAINER_KINDS``); any
    other segment as it is, its hyphens as underscores ("cost-reports" ->
    "cost_reports"); "unknown" for an href without one."""
    segments = href.rstrip("/").split("/")
    segment = segments[-2] if len(segments) > 1 else ""
    if segment in _CONTAINER_KINDS:
        return _CONTAINER_KINDS[segment]
    return segment.replace("-", "_") or UNKNOWN_KIND


def _container(link: Mapping[str, Any] | None) -> dict[str, Any]:
    """The container an attachment's link points to, and its kind; both
    null when there is none."""
    container = ref_of_link(link)
    if container is None or link is None:
        return {"container": None, "container_kind": None}
    kind = container_kind_of_href(str(link.get("href")))
    return {"container": container, "container_kind": kind}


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
        **_container(links.get("container")),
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
        content_base64=None,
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
        content_base64=None,
    )


def base64_download(
    attachment_id: int, file_name: str, content_type: str, content: bytes
) -> DownloadedAttachment:
    """A download returned whole, as base64 (#297)."""
    return DownloadedAttachment(
        id=attachment_id,
        file_name=file_name,
        content_type=content_type,
        size_bytes=len(content),
        saved_to=None,
        text=None,
        truncated=False,
        content_base64=base64.b64encode(content).decode("ascii"),
    )


def deleted_attachment(attachment_id: int) -> DeletedAttachment:
    """The attachment delete_attachment deleted."""
    return DeletedAttachment(id=attachment_id)
