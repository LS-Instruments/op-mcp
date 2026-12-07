"""Attachment management tools (list, get, download, upload, delete)."""

import json
import mimetypes
import re
from typing import Annotated, cast

from pydantic import Field

from openproject_mcp import local_files
from openproject_mcp.api.types import Attachment, Collection
from openproject_mcp.arguments import InvalidArgument
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import attachments as attachments_mapping
from openproject_mcp.params import ADDITIVE, DESTRUCTIVE, READ_ONLY, WorkPackageRef
from openproject_mcp.registry import Area
from openproject_mcp.results.attachments import Attachment as AttachmentResult
from openproject_mcp.results.attachments import (
    AttachmentList,
    DeletedAttachment,
    DownloadedAttachment,
    UploadedAttachment,
)
from openproject_mcp.services import work_package_refs
from openproject_mcp.tool_errors import after_write, require_created

AREA = Area("attachments", "Attachments")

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
    content type, description, author and creation time."""
    wp_id = await work_package_refs.resolve(client, work_package_id)
    result = await client.list_work_package_attachments(wp_id)
    return attachments_mapping.attachment_list(
        cast(Collection[Attachment], result), wp_id
    )


@AREA.tool(annotations=READ_ONLY)
async def get_attachment(
    attachment_id: Annotated[
        int, Field(gt=0, description="Attachment ID (see list_attachments)")
    ],
    client: OpenProjectClient = CLIENT,
) -> AttachmentResult:
    """Get an attachment's metadata (not its content; see download_attachment)."""
    att = await client.get_attachment(attachment_id)
    return attachments_mapping.attachment(cast(Attachment, att))


@AREA.tool(annotations=None)
async def download_attachment(
    attachment_id: Annotated[
        int, Field(gt=0, description="Attachment ID (see list_attachments)")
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
            description="Inline text longer than this many characters is cut, "
            "and the answer says it was cut. Ignored when save_path is given."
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
        f"attachment #{attachment_id} '{file_name}' ({content_type}, {size} bytes) "
        f"{what}. Re-run with save_path to download it to disk."
    )


@AREA.tool(annotations=ADDITIVE)
async def upload_attachment(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="The work package to attach the file to: its ID, or a "
            "project-based ID such as 'PROJ-42' (OpenProject 17.4+)"
        ),
    ],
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
    """Upload a local file as an attachment to a work package.

    Example:
        {
            "work_package_id": 1024,
            "file_path": "/path/to/report.pdf",
            "description": "Monthly report"
        }
    """
    path = local_files.resolve(file_path)  # "~/report.pdf" (#117), #137
    content = local_files.read(path)

    file_name = file_name or path.name
    _check_file_name(file_name)
    content_type, _ = mimetypes.guess_type(file_name)

    wp_id = await work_package_refs.resolve(client, work_package_id)
    result = await client.upload_attachment(
        work_package_id=wp_id,
        file_content=content,
        file_name=file_name,
        description=description,
        content_type=content_type,
    )
    attachment_id = require_created(
        result,
        f"attached {json.dumps(file_name)} to work package #{wp_id}",
        f"Look for it with list_attachments (work_package_id={wp_id})",
    )

    # A failure of the request is the registry's to report; one reading its
    # answer is not: OpenProject has created the attachment by then.
    try:
        return attachments_mapping.uploaded_attachment(cast(Attachment, result))
    except Exception as e:
        # Say that it was uploaded, so that a retry doesn't upload it twice.
        raise after_write(
            e,
            f"uploaded attachment #{attachment_id} to work package #{wp_id}",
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
