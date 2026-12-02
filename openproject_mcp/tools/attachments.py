"""Attachment management tools (list, get, download, upload, delete)."""

import mimetypes
from typing import Annotated, Any

from pydantic import Field

from openproject_mcp import local_files
from openproject_mcp.server import get_client, mcp
from openproject_mcp.tool_errors import (
    NOT_FOUND,
    failure,
    invalid_input,
    tool_error,
)
from openproject_mcp.utils.formatting import format_success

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


@mcp.tool(output_schema=None)
async def list_attachments(work_package_id: int) -> str:
    """List all attachments of a work package.

    Args:
        work_package_id: The work package ID

    Returns:
        List of attachments with id, file name, size and type
    """
    try:
        client = get_client()
        result = await client.list_work_package_attachments(work_package_id)
        elements = result.get("_embedded", {}).get("elements", [])

        if not elements:
            return f"No attachments found for work package #{work_package_id}."

        text = (
            f"✅ **Attachments for Work Package #{work_package_id} "
            f"({len(elements)}):**\n\n"
        )
        for att in elements:
            text += _format_attachment(att)
        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list attachments: {str(e)}") from e


@mcp.tool(output_schema=None)
async def get_attachment(attachment_id: int) -> str:
    """Get metadata for a single attachment.

    Args:
        attachment_id: The attachment ID

    Returns:
        Attachment details
    """
    try:
        client = get_client()
        att = await client.get_attachment(attachment_id)

        text = f"✅ **Attachment #{att.get('id', attachment_id)}**\n\n"
        text += _format_attachment(att)
        return text

    except Exception as e:
        raise tool_error(e, f"Failed to get attachment: {str(e)}") from e


@mcp.tool(output_schema=None)
async def download_attachment(
    attachment_id: int,
    save_path: str | None = None,
    max_inline_chars: int = 50000,
) -> str:
    """Download an attachment's content.

    Behaviour:
    - If ``save_path`` is given, the file is written to disk on the machine the
      server runs on (a directory path is allowed; the attachment's file name is
      appended).
    - Otherwise, text content is returned inline and binary content asks you to
      re-run with ``save_path``.

    When the server is reached over HTTP/SSE, ``save_path`` works only inside
    the directory its operator allowed (OP_MCP_FILES_DIR); a relative path is
    relative to it.

    Args:
        attachment_id: The attachment ID
        save_path: Optional file or directory path to save the content to
            (``~`` is expanded to the home directory over stdio)
        max_inline_chars: Maximum number of characters to return inline for text

    Returns:
        The saved path, or the inline text content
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


@mcp.tool(output_schema=None)
async def upload_attachment(
    work_package_id: Annotated[int, Field(description="Work package ID", gt=0)],
    file_path: Annotated[
        str,
        Field(
            description=(
                "Path to the file to upload, on the machine the server runs on "
                "(absolute, or starting with ~). Over HTTP/SSE only files inside "
                "the server's OP_MCP_FILES_DIR are allowed; a relative path is "
                "relative to it."
            ),
            min_length=1,
        ),
    ],
    file_name: Annotated[
        str | None,
        Field(
            description="Override the stored file name (defaults to the local file name)"
        ),
    ] = None,
    description: Annotated[
        str | None, Field(description="Optional attachment description")
    ] = None,
) -> str:
    """Upload a local file as an attachment to a work package.

    Returns:
        Success message with the created attachment details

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
        if not path.is_file():
            raise failure(NOT_FOUND, f"File not found: {local_files.shown(path)}")

        file_name = file_name or path.name
        content_type, _ = mimetypes.guess_type(file_name)

        content = path.read_bytes()

        result = await client.upload_attachment(
            work_package_id=work_package_id,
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


@mcp.tool(output_schema=None)
async def delete_attachment(attachment_id: int) -> str:
    """Delete an attachment.

    Args:
        attachment_id: The attachment ID

    Returns:
        Success message
    """
    try:
        client = get_client()
        await client.delete_attachment(attachment_id)
        return format_success(f"Attachment #{attachment_id} deleted successfully.")

    except Exception as e:
        raise tool_error(e, f"Failed to delete attachment: {str(e)}") from e
