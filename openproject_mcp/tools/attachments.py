"""Attachment management tools (list, get, download, upload, delete)."""

import mimetypes
import re
from typing import Annotated, Any

from pydantic import Field

from openproject_mcp import local_files
from openproject_mcp.deps import get_client
from openproject_mcp.params import ADDITIVE, DESTRUCTIVE, READ_ONLY, WorkPackageRef
from openproject_mcp.registry import Area
from openproject_mcp.services import work_package_refs
from openproject_mcp.tool_errors import (
    invalid_input,
    tool_error,
)
from openproject_mcp.utils.formatting import format_success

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


def _format_attachment(att: dict[str, Any]) -> str:
    """Format a single attachment resource as markdown."""
    aid = att.get("id", "N/A")
    name = att.get("fileName", "unnamed")
    size = att.get("fileSize", "?")
    ctype = att.get("contentType", "unknown")

    text = f"- **{name}** (ID: {aid})\n"
    text += f"  Size: {size} bytes | Type: {ctype}\n"

    desc = att.get("description", {})
    if isinstance(desc, dict) and desc.get("raw"):
        text += f"  Description: {desc['raw']}\n"

    author = att.get("_links", {}).get("author", {}).get("title")
    if author:
        text += f"  Author: {author}\n"

    if att.get("createdAt"):
        text += f"  Created: {att['createdAt']}\n"

    return text + "\n"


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
) -> str:
    """List the attachments of a work package: ID, file name, size in bytes,
    content type, description, author and creation time."""
    try:
        client = get_client()
        wp_id = await work_package_refs.resolve(client, work_package_id)
        result = await client.list_work_package_attachments(wp_id)
        elements = result.get("_embedded", {}).get("elements", [])

        if not elements:
            return f"No attachments found for work package #{wp_id}."

        text = f"✅ **Attachments for Work Package #{wp_id} ({len(elements)}):**\n\n"
        for att in elements:
            text += _format_attachment(att)
        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list attachments: {str(e)}") from e


@AREA.tool(annotations=READ_ONLY)
async def get_attachment(
    attachment_id: Annotated[
        int, Field(gt=0, description="Attachment ID (see list_attachments)")
    ],
) -> str:
    """Get an attachment's metadata (not its content; see download_attachment)."""
    try:
        client = get_client()
        att = await client.get_attachment(attachment_id)

        text = f"✅ **Attachment #{att.get('id', attachment_id)}**\n\n"
        text += _format_attachment(att)
        return text

    except Exception as e:
        raise tool_error(e, f"Failed to get attachment: {str(e)}") from e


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
            description="Inline text longer than this many characters is cut "
            "(with a note). Ignored when save_path is given."
        ),
    ] = 50000,
) -> str:
    """Download an attachment's content.

    With save_path, the file is written to disk on the machine the server runs
    on. Without it, text content (e.g. .txt, .md, .csv, .json) is returned
    inline; binary content fails with a hint to re-run with save_path.
    """
    try:
        client = get_client()
        result = await client.download_attachment(attachment_id)
        content = result["content"]
        file_name = result["file_name"]
        content_type = result["content_type"]
        size = len(content)

        if save_path:
            name = local_files.safe_file_name(file_name, f"attachment-{attachment_id}")
            path = local_files.target(save_path, name)  # "~/Downloads" (#117), #137
            local_files.write_new(path, content)
            return format_success(
                f"Downloaded '{file_name}' ({size} bytes) to {local_files.shown(path)}"
            )

        if _looks_like_text(file_name, content_type):
            try:
                text = content.decode("utf-8")
            except UnicodeDecodeError:
                text = None
            if text is not None:
                if len(text) > max_inline_chars:
                    text = (
                        text[:max_inline_chars]
                        + f"\n\n... [truncated, {size} bytes total]"
                    )
                return f"✅ **{file_name}** ({content_type}, {size} bytes):\n\n{text}"

        raise invalid_input(
            f"'{file_name}' is binary ({content_type}, {size} bytes). "
            f"Re-run with save_path to download it to disk."
        )

    except Exception as e:
        raise tool_error(e, f"Failed to download attachment: {str(e)}") from e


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
) -> str:
    """Upload a local file as an attachment to a work package.

    Example:
        {
            "work_package_id": 1024,
            "file_path": "/path/to/report.pdf",
            "description": "Monthly report"
        }
    """
    try:
        client = get_client()

        path = local_files.resolve(file_path)  # "~/report.pdf" (#117), #137
        content = local_files.read(path)

        file_name = file_name or path.name
        _check_file_name(file_name)
        content_type, _ = mimetypes.guess_type(file_name)

        result = await client.upload_attachment(
            work_package_id=await work_package_refs.resolve(client, work_package_id),
            file_content=content,
            file_name=file_name,
            description=description,
            content_type=content_type,
        )

        text = format_success("Attachment uploaded successfully!\n\n")
        text += f"**ID**: #{result.get('id', 'N/A')}\n"
        text += f"**File**: {result.get('fileName', file_name)}\n"
        text += f"**Size**: {result.get('fileSize', len(content))} bytes\n"
        if result.get("contentType"):
            text += f"**Type**: {result['contentType']}\n"
        return text

    except Exception as e:
        raise tool_error(e, f"Failed to upload attachment: {str(e)}") from e


@AREA.tool(annotations=DESTRUCTIVE)
async def delete_attachment(
    attachment_id: Annotated[
        int, Field(gt=0, description="ID of the attachment to delete")
    ],
) -> str:
    """Delete an attachment permanently. This cannot be undone."""
    try:
        client = get_client()
        await client.delete_attachment(attachment_id)
        return format_success(f"Attachment #{attachment_id} deleted successfully.")

    except Exception as e:
        raise tool_error(e, f"Failed to delete attachment: {str(e)}") from e


def _check_file_name(name: str) -> None:
    """Refuse a file name an upload can't send: one with control characters
    (a newline, a NUL) or that isn't valid Unicode (a lone surrogate). The
    caller can fix it ("Invalid input"); left to aiohttp, it would fail as an
    internal error."""
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        raise invalid_input(f"file name {name!r} is not valid Unicode") from None
    if _HEADER_UNSAFE.search(name):
        raise invalid_input(f"file name {name!r} contains a control character")
