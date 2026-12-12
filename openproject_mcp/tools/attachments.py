"""Attachment management tools (list, get, download, upload, delete), for
work packages and wiki pages, and get_wiki_page (#539)."""

import json
import mimetypes
import re
from typing import Annotated

from pydantic import Field

from openproject_mcp import local_files
from openproject_mcp.api.errors import NotFound
from openproject_mcp.arguments import InvalidArgument
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import attachments as attachments_mapping
from openproject_mcp.params import (
    ADDITIVE,
    DESTRUCTIVE,
    READ_ONLY,
    OptionalWorkPackageRef,
    WorkPackageRef,
)
from openproject_mcp.registry import Area
from openproject_mcp.results.attachments import Attachment as AttachmentResult
from openproject_mcp.results.attachments import (
    AttachmentList,
    DeletedAttachment,
    DownloadedAttachment,
    UploadedAttachment,
    WikiPage,
)
from openproject_mcp.services import work_package_refs
from openproject_mcp.tool_errors import after_write, require_created, tool_error

AREA = Area("attachments", "Attachments")

# Where a user finds a wiki page's numeric ID: its web address uses the
# page's name, and the API can't list a wiki's pages or look a name up. The
# Watch item of the page's menu links /wiki_pages/<id>/watch on OpenProject
# 15-18, and an attachment's container link names the page (#571).
WIKI_PAGE_ID_HELP = (
    "A wiki page's address shows its name, not its ID. To find the ID: on the "
    "page in OpenProject, open the ⋯ (More) menu, right-click Watch (or "
    "Unwatch) and copy the link; the number after /wiki_pages/ is the ID. "
    "For a page that already has a file attached, get_attachment on that "
    "file gives its container (kind wiki_page), whose ID is the page's ID."
)

# OpenProject answers 404 for a page the API key's user can't see, a page in
# a project they aren't a member of included, not 403 (#571).
WIKI_PAGE_NOT_FOUND_HINT = (
    "A wiki page in a project the API key's user is not a member of answers "
    "this way too."
)

# Characters an HTTP header can't hold; aiohttp refuses them in the file name
# of an upload with a ValueError (#275).
_HEADER_UNSAFE = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")

# Content types that are safe to render inline as text.
_TEXT_CONTENT_TYPES = {
    "application/json",
    "application/xml",
    "application/x-yaml",
    "application/yaml",
    "application/markdown",
    "image/svg+xml",
}
_TEXT_EXTENSIONS = (
    ".md",
    ".txt",
    ".csv",
    ".tsv",
    ".json",
    ".xml",
    ".yaml",
    ".yml",
    ".log",
)


def _looks_like_text(file_name: str, content_type: str) -> bool:
    """Heuristically decide whether content can be shown inline as text."""
    ctype = (content_type or "").lower()
    if ctype.startswith("text/"):
        return True
    if ctype in _TEXT_CONTENT_TYPES:
        return True
    return file_name.lower().endswith(_TEXT_EXTENSIONS)


@AREA.tool(annotations=READ_ONLY)
async def list_attachments(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="Work package ID, or a project-based ID such as "
            "'PROJ-42' (OpenProject 17.4+)"
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> AttachmentList:
    """List the attachments of a work package: ID, file name, size in bytes,
    content type, description, author, creation time and status. For a wiki
    page's attachments, see get_wiki_page."""
    wp_id = await work_package_refs.resolve(client, work_package_id)
    result = await client.list_work_package_attachments(wp_id)
    return attachments_mapping.attachment_list(result, wp_id)


@AREA.tool(annotations=READ_ONLY, failing="get wiki page #{wiki_page_id}")
async def get_wiki_page(
    wiki_page_id: Annotated[
        int,
        Field(gt=0, description="Wiki page ID. " + WIKI_PAGE_ID_HELP),
    ],
    client: OpenProjectClient = CLIENT,
) -> WikiPage:
    """Get a wiki page by its ID: its title, its project and the files
    attached to it (ID, file name, size, content type, description, author,
    creation time and status of each).

    OpenProject's API doesn't give a page's text, and can't list a wiki's
    pages or find one by its name. To attach a file to the page, use
    upload_attachment with wiki_page_id; get_attachment, download_attachment
    and delete_attachment take the IDs of its files.
    """
    try:
        page = await client.get_wiki_page(wiki_page_id)
    except NotFound as e:
        raise tool_error(
            e,
            f"Failed to get wiki page #{wiki_page_id}: {e} {WIKI_PAGE_NOT_FOUND_HINT}",
        ) from e
    return attachments_mapping.wiki_page(page)


@AREA.tool(annotations=READ_ONLY)
async def get_attachment(
    attachment_id: Annotated[
        int,
        Field(
            gt=0, description="Attachment ID (see list_attachments or get_wiki_page)"
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> AttachmentResult:
    """Get an attachment's metadata (not its content; see download_attachment)."""
    att = await client.get_attachment(attachment_id)
    return attachments_mapping.attachment(att)


@AREA.tool(annotations=None)
async def download_attachment(
    attachment_id: Annotated[
        int,
        Field(
            gt=0, description="Attachment ID (see list_attachments or get_wiki_page)"
        ),
    ],
    save_path: Annotated[
        str | None,
        Field(
            description="File or directory to save the content to, on the "
            "machine the server runs on. For a directory, the attachment's file "
            "name is used; an existing file is replaced. ~ is expanded over "
            "stdio only. If the server sets OP_MCP_FILES_DIR, only paths inside "
            "it are allowed and a relative path is relative to it; over "
            "HTTP without it, file paths are refused. Omit to get text "
            "content inline."
        ),
    ] = None,
    max_inline_chars: Annotated[
        int,
        Field(
            ge=1,
            description="Inline text longer than this many characters is cut, "
            "and the answer says it was cut. Ignored when save_path is given.",
        ),
    ] = 50000,
    client: OpenProjectClient = CLIENT,
) -> DownloadedAttachment:
    """Download an attachment's content.

    With save_path, the file is written to disk on the machine the server runs
    on. Without it, text content (e.g. .txt, .md, .csv, .json) is returned
    inline; binary content, or text that isn't UTF-8, fails with a hint to
    re-run with save_path.
    """
    result = await client.download_attachment(attachment_id)
    content = result["content"]
    file_name = result["file_name"]
    content_type = result["content_type"]
    size = len(content)

    if save_path:
        name = local_files.safe_file_name(file_name, f"attachment-{attachment_id}")
        path = local_files.target(save_path, name)  # "~/Downloads" (#117), #137
        local_files.write_new(path, content)
        return attachments_mapping.saved_download(
            attachment_id, file_name, content_type, size, local_files.shown(path)
        )

    looks_textual = _looks_like_text(file_name, content_type)
    if looks_textual:
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            text = None
        if text is not None:
            return attachments_mapping.inline_download(
                attachment_id, file_name, content_type, size, text, max_inline_chars
            )

    # A text file in another encoding (Latin-1, UTF-16) isn't called binary.
    what = (
        "isn't UTF-8 text, so it can't be shown inline"
        if looks_textual
        else "is binary"
    )
    raise InvalidArgument(
        f"'{file_name}' ({content_type}, {size} bytes) {what}; pass save_path "
        "to save it to disk"
    )


@AREA.tool(annotations=ADDITIVE)
async def upload_attachment(
    file_path: Annotated[
        str,
        Field(
            description=(
                "Path to the file to upload, on the machine the server runs on; "
                "~ is expanded over stdio only. If the server sets "
                "OP_MCP_FILES_DIR, only files inside it are allowed and a "
                "relative path is relative to it; over HTTP without it, file "
                "paths are refused."
            ),
            min_length=1,
        ),
    ],
    work_package_id: Annotated[
        OptionalWorkPackageRef,
        Field(
            description="The work package to attach the file to: its ID, or a "
            "project-based ID such as 'PROJ-42' (OpenProject 17.4+). Give "
            "exactly one of work_package_id and wiki_page_id."
        ),
    ] = None,
    wiki_page_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="The wiki page to attach the file to: its ID. Give "
            "exactly one of work_package_id and wiki_page_id. " + WIKI_PAGE_ID_HELP,
        ),
    ] = None,
    file_name: Annotated[
        str | None,
        Field(
            description="File name to store it under (also used to guess the "
            "content type). Omit to use the local file's name."
        ),
    ] = None,
    description: Annotated[
        str | None,
        Field(description="Attachment description. Omit for none."),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> UploadedAttachment:
    """Upload a local file as an attachment to a work package or a wiki page.

    OpenProject detects the stored content type itself: a Markdown file is
    stored as text/plain.

    Example:
        {
            "file_path": "/path/to/report.pdf",
            "work_package_id": 1024,
            "description": "Monthly report"
        }
    """
    if work_package_id is not None and wiki_page_id is not None:
        raise InvalidArgument(
            "pass work_package_id or wiki_page_id, not both: a file is attached "
            "to one of them"
        )
    if work_package_id is None and wiki_page_id is None:
        raise InvalidArgument(
            "work_package_id or wiki_page_id is required: pass the work package "
            "or the wiki page to attach the file to"
        )

    path = local_files.resolve(file_path)  # "~/report.pdf" (#117), #137
    content = local_files.read(path, file_path)

    file_name = file_name or path.name
    _check_file_name(file_name)
    content_type, _ = mimetypes.guess_type(file_name)

    if wiki_page_id is not None:
        target = f"wiki page #{wiki_page_id}"
        look = f"Look for it with get_wiki_page (wiki_page_id={wiki_page_id})"
        try:
            result = await client.upload_wiki_page_attachment(
                wiki_page_id=wiki_page_id,
                file_content=content,
                file_name=file_name,
                description=description,
                content_type=content_type,
            )
        except NotFound as e:
            raise tool_error(
                e, f"Failed to upload attachment: {e} {WIKI_PAGE_NOT_FOUND_HINT}"
            ) from e
    else:
        wp_id = await work_package_refs.resolve(client, work_package_id)
        target = f"work package #{wp_id}"
        look = f"Look for it with list_attachments (work_package_id={wp_id})"
        result = await client.upload_attachment(
            work_package_id=wp_id,
            file_content=content,
            file_name=file_name,
            description=description,
            content_type=content_type,
        )
    attachment_id = require_created(
        result, f"attached {json.dumps(file_name)} to {target}", look
    )

    # A failure of the request is the registry's to report; one reading its
    # answer is not: OpenProject has created the attachment by then.
    try:
        return attachments_mapping.uploaded_attachment(result)
    except Exception as e:
        # Say that it was uploaded, so that a retry doesn't upload it twice.
        raise after_write(
            e,
            f"uploaded attachment #{attachment_id} to {target}",
            f"Check it with get_attachment (attachment_id={attachment_id})",
        ) from e


@AREA.tool(annotations=DESTRUCTIVE)
async def delete_attachment(
    attachment_id: Annotated[
        int, Field(gt=0, description="ID of the attachment to delete")
    ],
    client: OpenProjectClient = CLIENT,
) -> DeletedAttachment:
    """Delete an attachment permanently. This cannot be undone."""
    await client.delete_attachment(attachment_id)
    return attachments_mapping.deleted_attachment(attachment_id)


def _check_file_name(name: str) -> None:
    """Refuse a file name an upload can't send: one with control characters
    (a newline, a NUL) or that isn't valid Unicode (a lone surrogate). The
    caller can fix it ("Invalid input"); left to aiohttp, it would fail as an
    internal error."""
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        raise InvalidArgument(
            f"file name {name!r} is not valid Unicode; pass another file_name"
        ) from None
    if _HEADER_UNSAFE.search(name):
        raise InvalidArgument(
            f"file name {name!r} contains a control character; pass another file_name"
        )
