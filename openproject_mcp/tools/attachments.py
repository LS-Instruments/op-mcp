"""Attachment management tools (list, get, download, upload, delete), for
work packages and wiki pages, and get_wiki_page (#539)."""

import base64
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

# The most a file may hold when its content travels in the call or the answer
# instead of through a path (#297). The content goes through the model's
# context, and base64 is expensive there: measured with random files on Claude
# Code 2.1.345 and Opus 5.5 (2026-12-31), 8 KiB took 10,500 tokens, 16 KiB
# 20,900, 24 KiB 31,200 and 32 KiB 41,700, about one per character. All four
# arrived whole; as text alone, 32 KiB did and 40 KiB was moved to a file
# (Claude Code does that above 50,000 characters). But Claude Code documents a
# limit of 25,000 tokens per result, so 16 KiB is the largest of these sizes
# within every documented limit. Claude Desktop, which documents about 150,000
# characters, wasn't measured: the release candidate's client check covers a
# file at the cap (docs/client-check.md). OpenProject's own limit
# (maximumAttachmentFileSize, 5 MB on a fresh server) is far above it; where an
# administrator set a lower one, OpenProject refuses the upload and names it.
# Raising the cap later is compatible, lowering it is not.
MAX_CONTENT_BYTES = 16 * 1024
_MAX_BASE64_CHARS = 4 * ((MAX_CONTENT_BYTES + 2) // 3)
_CAP = f"{MAX_CONTENT_BYTES // 1024} KiB ({MAX_CONTENT_BYTES} bytes)"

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
            "content inline, or any content with as_base64."
        ),
    ] = None,
    max_inline_chars: Annotated[
        int,
        Field(
            ge=1,
            description="Inline text longer than this many characters is cut, "
            "and the answer says it was cut. Ignored when save_path or "
            "as_base64 is given.",
        ),
    ] = 50000,
    as_base64: Annotated[
        bool,
        Field(
            description="true returns the whole file in the answer, encoded as "
            f"base64, whatever its type: for a file of at most {_CAP}, when "
            "you can't use a path on the machine the server runs on. It fills "
            "the conversation with 4 characters for every 3 bytes, so leave it "
            "out for text. Not with save_path."
        ),
    ] = False,
    client: OpenProjectClient = CLIENT,
) -> DownloadedAttachment:
    """Download an attachment's content.

    With save_path, the file is written to disk on the machine the server runs
    on. Without it, text content (e.g. .txt, .md, .csv, .json) is returned
    inline; binary content, or text that isn't UTF-8, fails with a hint to
    re-run with save_path or as_base64. With as_base64, a file of at most
    16 KiB is returned in the answer as base64, which also works for a client
    on another computer than the server.
    """
    if as_base64:
        if save_path:
            raise InvalidArgument(
                "pass save_path or as_base64, not both: the file is saved on the "
                "server's machine or returned in the answer"
            )
        # The size first, from the metadata: a larger file isn't downloaded.
        meta = await client.get_attachment(attachment_id)
        _check_download_size(meta["fileName"], meta["fileSize"])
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

    if as_base64:
        _check_download_size(file_name, size)
        return attachments_mapping.base64_download(
            attachment_id, file_name, content_type, content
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
    other_way = (
        "or as_base64=true to get it in the answer as base64"
        if size <= MAX_CONTENT_BYTES
        else f"as it is larger than the {_CAP} that as_base64 can return"
    )
    raise InvalidArgument(
        f"'{file_name}' ({content_type}, {size} bytes) {what}; pass save_path "
        f"to save it to disk, {other_way}"
    )


@AREA.tool(annotations=ADDITIVE)
async def upload_attachment(
    file_path: Annotated[
        Annotated[str, Field(min_length=1)] | None,
        Field(
            description=(
                "Path to the file to upload, on the machine the server runs on; "
                "~ is expanded over stdio only. If the server sets "
                "OP_MCP_FILES_DIR, only files inside it are allowed and a "
                "relative path is relative to it; over HTTP without it, file "
                "paths are refused. Give exactly one of file_path, content_text "
                "and content_base64."
            ),
        ),
    ] = None,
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
            "content type). Omit to use the local file's name; required with "
            "content_text and content_base64."
        ),
    ] = None,
    description: Annotated[
        str | None,
        Field(description="Attachment description. Omit for none."),
    ] = None,
    content_text: Annotated[
        str | None,
        Field(
            description="The file's content as text, stored as UTF-8: for a "
            "text file (.md, .txt, .csv, .json) that isn't on the machine the "
            f"server runs on. At most {_CAP}. Needs file_name."
        ),
    ] = None,
    content_base64: Annotated[
        str | None,
        Field(
            description="The file's content encoded as base64: for a small "
            "binary file that isn't on the machine the server runs on. The "
            "standard alphabet (+ and /) with its padding, without line "
            f"breaks, spaces or a data: prefix. At most {_CAP} once decoded. "
            "Needs file_name. For a text file, use content_text."
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> UploadedAttachment:
    """Upload a file as an attachment to a work package or a wiki page.

    The file is on the machine the server runs on (file_path), or its content
    is in the call (content_text or content_base64, with file_name), which also
    works for a client on another computer. Content in the call is at most
    16 KiB; a file at a path has only OpenProject's own size limit.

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
    given = [v for v in (file_path, content_text, content_base64) if v is not None]
    if len(given) != 1:
        raise InvalidArgument(
            "pass exactly one of file_path (a file on the machine the server runs "
            "on), content_text and content_base64 (the file's content)"
        )

    if file_path is not None:
        path = local_files.resolve(file_path)  # "~/report.pdf" (#117), #137
        content = local_files.read(path, file_path)
        file_name = file_name or path.name
    else:
        # The content is in the call: no path is read or written (#297).
        if not file_name:
            raise InvalidArgument(
                "file_name is required with content_text and content_base64: pass "
                "the name to store the file under, such as 'report.md'"
            )
        content = (
            _content_of_text(content_text)
            if content_text is not None
            else _content_of_base64(content_base64 or "")
        )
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


def _check_download_size(file_name: str, size: int) -> None:
    """Refuse to return a file larger than the cap in the answer."""
    if size > MAX_CONTENT_BYTES:
        raise InvalidArgument(
            f"'{file_name}' is {size} bytes, and as_base64 returns at most {_CAP}; "
            "pass save_path to save it on the machine the server runs on, or open "
            "it in OpenProject"
        )


def _too_large(parameter: str, size: str) -> InvalidArgument:
    """Content in the call above the cap: ``size`` says how large it is."""
    return InvalidArgument(
        f"{parameter} holds {size}, and a file sent in the call can be at most "
        f"{_CAP}; pass file_path for a file on the machine the server runs on, or "
        "attach it in OpenProject"
    )


def _content_of_text(text: str) -> bytes:
    """The bytes of a file sent as text, at most MAX_CONTENT_BYTES."""
    # Every character is at least one byte: no need to encode a huge one.
    if len(text) > MAX_CONTENT_BYTES:
        raise _too_large("content_text", f"{len(text)} characters")
    try:
        content = text.encode("utf-8")
    except UnicodeEncodeError:
        raise InvalidArgument(
            "content_text is not valid Unicode; pass the text without lone "
            "surrogates, or the file's bytes as content_base64"
        ) from None
    if len(content) > MAX_CONTENT_BYTES:
        raise _too_large("content_text", f"{len(content)} bytes")
    return content


def _content_of_base64(encoded: str) -> bytes:
    """The bytes of a file sent as base64, at most MAX_CONTENT_BYTES. The size
    is checked before decoding, without what isn't content (line breaks,
    spaces, a data: prefix), so that a small file wrapped into lines isn't
    called too large. Only the exact encoding of the bytes is accepted: no
    line breaks, missing padding or left-over bits. (A character changed into
    another valid one can't be told.) An error never quotes the content."""
    blanks = sum(map(encoded.count, " \t\r\n"))
    prefix = encoded.find(",") + 1 if encoded.startswith("data:") else 0
    characters = len(encoded) - blanks - prefix
    if characters > _MAX_BASE64_CHARS:
        raise _too_large("content_base64", f"about {characters * 3 // 4} bytes")
    if blanks:
        raise InvalidArgument(
            "content_base64 contains line breaks or spaces; pass the base64 as one "
            "string without them"
        )
    try:
        # A prefix isn't decoded: it has no size limit of its own.
        content = b"" if prefix else base64.b64decode(encoded, validate=True)
        valid = base64.b64encode(content).decode("ascii") == encoded
    except ValueError:  # binascii.Error, and a character outside ASCII
        valid = False
    if not valid:
        raise InvalidArgument(
            "content_base64 is not valid base64; encode the whole file with the "
            "standard alphabet (+ and /) and its padding (=), without a data: prefix"
        )
    if len(content) > MAX_CONTENT_BYTES:
        raise _too_large("content_base64", f"{len(content)} bytes")
    return content
