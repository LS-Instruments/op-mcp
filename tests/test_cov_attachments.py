"""Attachment tools: listing, metadata, delete and failure paths. Network-free.

Complements tests/test_attachment_tools.py (input model, text detection,
download/upload happy paths). The fakes answer as OpenProject 15-18 do: every
attachment has a file name, size, content type, description (plain text, ""
for none), author link, createdAt in UTC with milliseconds and status
(attachment_representer.rb; tests/contract/fixtures).
"""

import json
from pathlib import Path

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.mapping import attachments as attachments_mapping
from openproject_mcp.presentation import render
from openproject_mcp.results import Notice, Page, Ref
from openproject_mcp.results.attachments import (
    Attachment,
    AttachmentList,
    DownloadedAttachment,
)

PDF = {
    "id": 11,
    "fileName": "report.pdf",
    "fileSize": 2048,
    "contentType": "application/pdf",
    "description": {"format": "plain", "raw": "Monthly report"},
    "createdAt": "2026-11-30T08:00:00.000Z",
    "status": "uploaded",
    "_links": {
        "author": {"href": "/api/v3/users/3", "title": "Ada Lovelace"},
        "container": {"href": "/api/v3/work_packages/101", "title": "Monthly report"},
    },
}

NO_DESCRIPTION = {"format": "plain", "raw": "", "html": ""}

PDF_TEXT = (
    "- **report.pdf** (ID: 11)\n"
    "  Size: 2048 bytes | Type: application/pdf\n"
    "  Description: Monthly report\n"
    "  Author: Ada Lovelace (ID: 3)\n"
    "  Created: 2026-11-30T08:00:00.000Z\n  Status: uploaded\n  Attached to: work_package #101 Monthly report\n\n"
)


class _Client:
    def __init__(
        self,
        elements=(),
        attachment=PDF,
        download=None,
        upload_result=None,
        fail_with=None,
    ):
        self.elements = list(elements)
        self.attachment = attachment
        self.download = download
        self.upload_result = upload_result
        self.fail_with = fail_with
        self.calls = []

    def _maybe_fail(self):
        if self.fail_with:
            raise self.fail_with

    async def list_work_package_attachments(self, work_package_id):
        self.calls.append(("list", work_package_id))
        self._maybe_fail()
        return {"_embedded": {"elements": self.elements}}

    async def get_attachment(self, attachment_id):
        self.calls.append(("get", attachment_id))
        self._maybe_fail()
        return self.attachment

    async def download_attachment(self, attachment_id):
        self.calls.append(("download", attachment_id))
        self._maybe_fail()
        return self.download

    async def upload_attachment(self, **kwargs):
        self.calls.append(("upload", kwargs))
        self._maybe_fail()
        return self.upload_result

    async def delete_attachment(self, attachment_id):
        self.calls.append(("delete", attachment_id))
        self._maybe_fail()


async def test_list_attachments(tool_text):
    other = {
        "id": 12,
        "fileName": "notes.txt",
        "fileSize": 5,
        "contentType": "text/plain",
        "description": NO_DESCRIPTION,
        "createdAt": "2026-12-01T09:15:42.517Z",
        "status": "uploaded",
        "_links": {
            "author": {"href": "/api/v3/users/4", "title": "Alan Turing"},
            "container": {
                "href": "/api/v3/work_packages/101",
                "title": "Monthly report",
            },
        },
    }
    fake = _Client(elements=[PDF, other])
    result = await tool_text("list_attachments", fake, work_package_id=101)
    assert fake.calls == [("list", 101)]
    assert result == (
        "✅ **Attachments for Work Package #101 (2):**\n\n"
        + PDF_TEXT
        + "- **notes.txt** (ID: 12)\n  Size: 5 bytes | Type: text/plain\n"
        + "  Author: Alan Turing (ID: 4)\n  Created: 2026-12-01T09:15:42.517Z\n  Status: uploaded\n  Attached to: work_package #101 Monthly report\n\n"
        + "\n📄 **Pagination**: Showing 1-2 of 2 attachments total: the whole list\n"
    )


async def test_list_attachments_empty(tool_text):
    fake = _Client()
    assert (
        await tool_text("list_attachments", fake, work_package_id=101)
        == "No attachments found for work package #101."
    )


async def test_get_attachment(tool_text):
    fake = _Client()
    result = await tool_text("get_attachment", fake, attachment_id=11)
    assert fake.calls == [("get", 11)]
    assert result == "✅ **Attachment #11**\n\n" + PDF_TEXT


async def test_download_non_utf8_text_is_not_inlined(tool_text):
    """A text file in another encoding isn't shown inline, and the error
    says it isn't UTF-8 rather than calling it binary."""
    download = {
        "content": b"\xff\xfe\x00bad",
        "file_name": "data.csv",
        "content_type": "text/csv",
    }
    fake = _Client(download=download)
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text("download_attachment", fake, attachment_id=3)
    assert str(caught.value) == (
        "Invalid input: Failed to download attachment: 'data.csv' (text/csv, "
        "6 bytes) isn't UTF-8 text, so it can't be shown inline; pass save_path "
        "to save it to disk, or as_base64=true to get it in the answer as base64"
    )


async def test_download_binary_names_the_file(tool_text):
    download = {
        "content": b"%PDF",
        "file_name": "doc.pdf",
        "content_type": "application/pdf",
    }
    fake = _Client(download=download)
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text("download_attachment", fake, attachment_id=3)
    assert str(caught.value) == (
        "Invalid input: Failed to download attachment: 'doc.pdf' "
        "(application/pdf, 4 bytes) is binary; pass save_path to save it to disk, or "
        "as_base64=true to get it in the answer as base64"
    )


async def test_download_to_explicit_file_path(tool_text, tmp_path):
    download = {
        "content": b"%PDF-1.7",
        "file_name": "report.pdf",
        "content_type": "application/pdf",
    }
    fake = _Client(download=download)
    target = tmp_path / "renamed.pdf"
    result = await tool_text(
        "download_attachment", fake, attachment_id=11, save_path=str(target)
    )
    assert target.read_bytes() == b"%PDF-1.7"
    assert result == (
        "✅ Downloaded 'report.pdf' (ID: 11, application/pdf, 8 bytes, the whole "
        f"file) to {target}"
    )


async def test_upload_reports_content_type(tool_text, tmp_path):
    local = tmp_path / "report.pdf"
    local.write_bytes(b"%PDF")
    fake = _Client(upload_result={**PDF, "fileSize": 4, "description": NO_DESCRIPTION})
    result = await tool_text(
        "upload_attachment", fake, work_package_id=7, file_path=str(local)
    )
    assert fake.calls == [
        (
            "upload",
            {
                "work_package_id": 7,
                "file_content": b"%PDF",
                "file_name": "report.pdf",
                "description": None,
                "content_type": "application/pdf",
            },
        )
    ]
    assert result == (
        "✅ Attachment uploaded successfully!\n\n"
        "**ID**: #11\n**File**: report.pdf\n**Size**: 4 bytes\n**Type**: application/pdf\n"
        "**Author**: Ada Lovelace (ID: 3)\n**Created**: 2026-11-30T08:00:00.000Z\n**Status**: uploaded\n**Attached to**: work_package #101 Monthly report\n"
    )


async def test_delete_attachment(tool_text):
    fake = _Client()
    assert (
        await tool_text("delete_attachment", fake, attachment_id=11)
        == "✅ Attachment #11 deleted successfully."
    )
    assert fake.calls == [("delete", 11)]


@pytest.mark.parametrize(
    "tool, kwargs, prefix",
    [
        ("list_attachments", {"work_package_id": 1}, "Failed to list attachments"),
        ("get_attachment", {"attachment_id": 1}, "Failed to get attachment"),
        ("download_attachment", {"attachment_id": 1}, "Failed to download attachment"),
        ("delete_attachment", {"attachment_id": 1}, "Failed to delete attachment"),
    ],
)
async def test_api_failure_is_reported(tool_text, tool, kwargs, prefix):
    fake = _Client(fail_with=OpenProjectAPIError(403, "Forbidden"))
    with pytest.raises(ToolError, match=r"^Access denied: ") as caught:
        await tool_text(tool, fake, **kwargs)
    assert str(caught.value) == f"Access denied: {prefix}: Forbidden"


async def test_upload_failure_is_reported(tool_text, tmp_path):
    local = tmp_path / "a.txt"
    local.write_bytes(b"x")
    fake = _Client(fail_with=OpenProjectAPIError(413, "Payload Too Large"))
    with pytest.raises(ToolError, match=r"^OpenProject error: ") as caught:
        await tool_text(
            "upload_attachment", fake, work_package_id=7, file_path=str(local)
        )
    assert str(caught.value) == (
        "OpenProject error: Failed to upload attachment: Payload Too Large"
    )


# --- the result models (ADR 0002, #277) and their text (ADR 0006) -------------------
#
# The text states every fact the structured content gives (#277 area 2's
# parity text pull request): the author's ID, the list's footer, notices and
# warning, the upload's description, author and time, and the download's ID,
# a saved file's content type and that it is whole.

DESCRIBED_TEXT = {
    **PDF,
    "id": 13,
    "fileName": "notes.md",
    "fileSize": 7,
    "contentType": "text/markdown",
    "description": {"format": "plain", "raw": "Line one", "html": "<p>Line one</p>"},
    "createdAt": "2026-12-03T17:45:09.001Z",
    "status": "uploaded",
}
# An author link without a title: the text reads "Unknown Author (ID: 9)", the
# placeholder news uses.
UNTITLED_AUTHOR = {**PDF, "id": 14, "_links": {"author": {"href": "/api/v3/users/9"}}}

DESCRIBED_ITEM = (
    "- **notes.md** (ID: 13)\n"
    "  Size: 7 bytes | Type: text/markdown\n"
    "  Description: Line one\n"
    "  Author: Ada Lovelace (ID: 3)\n"
    "  Created: 2026-12-03T17:45:09.001Z\n  Status: uploaded\n  Attached to: work_package #101 Monthly report\n\n"
)
UNTITLED_ITEM = (
    "- **report.pdf** (ID: 14)\n"
    "  Size: 2048 bytes | Type: application/pdf\n"
    "  Description: Monthly report\n"
    "  Author: Unknown Author (ID: 9)\n"
    "  Created: 2026-11-30T08:00:00.000Z\n  Status: uploaded\n  Attached to: nothing\n\n"
)


async def test_the_list_text_states_every_fact(tool_text):
    elements = [PDF, DESCRIBED_TEXT, UNTITLED_AUTHOR]
    text = await tool_text(
        "list_attachments", _Client(elements=elements), work_package_id=101
    )
    assert text == (
        "✅ **Attachments for Work Package #101 (3):**\n\n"
        + PDF_TEXT
        + DESCRIBED_ITEM
        + UNTITLED_ITEM
        + "\n📄 **Pagination**: Showing 1-3 of 3 attachments total: the whole list\n"
    )


async def test_a_list_of_one_says_attachment(tool_text):
    """A list of one names its total in the singular (#418)."""
    text = await tool_text(
        "list_attachments", _Client(elements=[DESCRIBED_TEXT]), work_package_id=101
    )
    assert text == (
        "✅ **Attachments for Work Package #101 (1):**\n\n"
        + DESCRIBED_ITEM
        + "\n📄 **Pagination**: Showing 1-1 of 1 attachment total: the whole list\n"
    )


@pytest.mark.parametrize(
    "attachment, item",
    [
        (PDF, PDF_TEXT),
        (DESCRIBED_TEXT, DESCRIBED_ITEM),
        (UNTITLED_AUTHOR, UNTITLED_ITEM),
    ],
    ids=["described", "described text", "untitled author"],
)
async def test_the_detail_text_states_every_fact(tool_text, attachment, item):
    fake = _Client(attachment=attachment)
    text = await tool_text("get_attachment", fake, attachment_id=attachment["id"])
    assert text == f"✅ **Attachment #{attachment['id']}**\n\n" + item


@pytest.mark.parametrize(
    "attachment, lines",
    [
        (
            PDF,
            "**ID**: #11\n**File**: report.pdf\n**Size**: 2048 bytes\n"
            "**Type**: application/pdf\n**Description**: Monthly report\n"
            "**Author**: Ada Lovelace (ID: 3)\n"
            "**Created**: 2026-11-30T08:00:00.000Z\n**Status**: uploaded\n**Attached to**: work_package #101 Monthly report\n",
        ),
        (
            {**DESCRIBED_TEXT, "description": NO_DESCRIPTION},
            "**ID**: #13\n**File**: notes.md\n**Size**: 7 bytes\n"
            "**Type**: text/markdown\n"
            "**Author**: Ada Lovelace (ID: 3)\n"
            "**Created**: 2026-12-03T17:45:09.001Z\n**Status**: uploaded\n**Attached to**: work_package #101 Monthly report\n",
        ),
        (
            UNTITLED_AUTHOR,
            "**ID**: #14\n**File**: report.pdf\n**Size**: 2048 bytes\n"
            "**Type**: application/pdf\n**Description**: Monthly report\n"
            "**Author**: Unknown Author (ID: 9)\n"
            "**Created**: 2026-11-30T08:00:00.000Z\n**Status**: uploaded\n**Attached to**: nothing\n",
        ),
    ],
    ids=["described", "without description", "untitled author"],
)
async def test_the_upload_text_gives_the_attachment(
    tool_text, tmp_path, attachment, lines
):
    """The confirmation gives the attachment OpenProject stored, as
    get_attachment does: its file name, size and type from the answer, not
    from the local file, and its description, author and upload time."""
    local = tmp_path / "local.bin"
    local.write_bytes(b"12345")
    fake = _Client(upload_result=attachment)
    text = await tool_text(
        "upload_attachment", fake, work_package_id=7, file_path=str(local)
    )
    assert text == "✅ Attachment uploaded successfully!\n\n" + lines


@pytest.mark.parametrize(
    "content, max_inline_chars, whole, shown",
    [
        (b"hello", 50000, "the whole file", "hello"),
        (b"abcdefghij", 4, "the first 4 characters", "abcd"),
        (b"abcd", 4, "the whole file", "abcd"),
        ("café ✓".encode(), 5, "the first 5 characters", "café "),
        (b"abc", 1, "the first character", "a"),
    ],
    ids=["whole", "cut", "exactly the limit", "characters, not bytes", "one"],
)
async def test_the_inline_download_text_states_every_fact(
    tool_text, content, max_inline_chars, whole, shown
):
    """The header says whether the text is the whole file, and how many
    characters it gives when it isn't: the cut counts characters, the size
    bytes."""
    download = {
        "content": content,
        "file_name": "a.md",
        "content_type": "text/markdown",
    }
    fake = _Client(download=download)
    text = await tool_text(
        "download_attachment", fake, attachment_id=3, max_inline_chars=max_inline_chars
    )
    assert text == (
        f"✅ **a.md** (ID: 3, text/markdown, {len(content)} bytes, {whole}):\n\n{shown}"
    )


@pytest.mark.parametrize(
    "arguments",
    [
        {"max_inline_chars": 0},
        {"max_inline_chars": -1},
        {"max_inline_chars": 0, "save_path": "saved"},
    ],
    ids=["zero", "negative", "with save_path"],
)
async def test_max_inline_chars_below_1_is_invalid_input(call_tool, arguments):
    """The schema refuses a limit below 1 (#448): 1.x gave only its note that
    the text was cut for 0, and the file without its last N characters for
    -N. The call fails with "Invalid input", naming the parameter, before
    any request, also with save_path, where the limit is ignored."""
    fake = _Client(download={"content": b"", "file_name": "a.txt"})
    result = await call_tool(
        "download_attachment", {"attachment_id": 3, **arguments}, fake
    )
    assert result.is_error
    assert result.content[0].text.startswith("Invalid input: max_inline_chars: ")
    assert fake.calls == []


@pytest.mark.parametrize(
    "content, truncated, whole",
    [
        (b"abc", True, "the first character"),
        (b"a", False, "the whole file"),
    ],
    ids=["cut", "one character"],
)
async def test_max_inline_chars_of_1_gives_the_first_character(
    call_tool, content, truncated, whole
):
    """The smallest limit the schema takes still works: the first
    character, cut when the file is longer."""
    download = {"content": content, "file_name": "a.txt", "content_type": "text/plain"}
    fake = _Client(download=download)
    result = await call_tool(
        "download_attachment", {"attachment_id": 3, "max_inline_chars": 1}, fake
    )
    assert fake.calls == [("download", 3)]
    assert result.structured_content["text"] == "a"
    assert result.structured_content["truncated"] is truncated
    assert result.content[0].text == (
        f"✅ **a.txt** (ID: 3, text/plain, {len(content)} bytes, {whole}):\n\na"
    )


async def test_a_whole_file_ending_in_a_cut_marker_still_reads_whole(tool_text):
    """Whether the text is whole is said in the header, outside the file's
    own text, so a file that ends like a cut answer can't make it read cut."""
    content = b"x\n\n... [truncated, 999 bytes total]"
    download = {
        "content": content,
        "file_name": "log.txt",
        "content_type": "text/plain",
    }
    fake = _Client(download=download)
    text = await tool_text("download_attachment", fake, attachment_id=5)
    assert text == (
        f"✅ **log.txt** (ID: 5, text/plain, {len(content)} bytes, the whole file):"
        f"\n\n{content.decode()}"
    )


async def test_the_saved_download_text_states_every_fact(tool_text, tmp_path):
    download = {
        "content": b"%PDF",
        "file_name": "doc.pdf",
        "content_type": "application/pdf",
    }
    fake = _Client(download=download)
    text = await tool_text(
        "download_attachment", fake, attachment_id=3, save_path=str(tmp_path)
    )
    assert text == (
        "✅ Downloaded 'doc.pdf' (ID: 3, application/pdf, 4 bytes, the whole file) "
        f"to {tmp_path / 'doc.pdf'}"
    )


def test_a_saved_download_says_when_it_is_not_whole():
    """download_attachment never saves part of a file, but the text states
    truncated in every state the result can hold (tests/parity.py's
    boolean_findings)."""
    saved = DownloadedAttachment(
        id=3,
        file_name="doc.pdf",
        content_type="application/pdf",
        size_bytes=4,
        saved_to="/srv/files/doc.pdf",
        text=None,
        truncated=True,
        content_base64=None,
    )
    assert render(saved) == (
        "✅ Downloaded 'doc.pdf' (ID: 3, application/pdf, 4 bytes, only part of "
        "it) to /srv/files/doc.pdf"
    )


async def test_the_delete_text_names_the_attachment(tool_text):
    text = await tool_text("delete_attachment", _Client(), attachment_id=11)
    assert text == "✅ Attachment #11 deleted successfully."


# The list's shared pieces, which list_attachments' answers don't reach
# today: OpenProject doesn't page a work package's attachments, and the tool
# sends no notice. An author the API key can't see, which OpenProject
# doesn't send for a user, reads as hidden.
HIDDEN_AUTHOR = Attachment(
    id=15,
    file_name="minutes.txt",
    size_bytes=3,
    content_type="text/plain",
    description=None,
    author=Ref(id=None, name=None),
    created_at="2026-12-04T06:07:08.009Z",
    status="uploaded",
    container=Ref(id=101, name=None),
    container_kind="work_package",
)


def _page(**fields):
    page = {
        "offset": 0,
        "count": 1,
        "total": 1,
        "total_exact": True,
        "next_offset": None,
        "truncated": False,
    }
    return Page(**{**page, **fields})


def test_a_list_prints_its_notices_and_its_warning():
    notice = Notice(code="x", field=None, message="Only some attachments are listed.")
    text = render(
        AttachmentList(
            work_package_id=101,
            items=[HIDDEN_AUTHOR],
            page=_page(total=3, truncated=True),
            notices=[notice],
        )
    )
    assert text == (
        "✅ **Attachments for Work Package #101 (1):**\n\n"
        "⚠️ Showing 1 of 3 attachments: the list was cut at the safety limit.\n\n"
        "- **minutes.txt** (ID: 15)\n"
        "  Size: 3 bytes | Type: text/plain\n"
        "  Author: hidden (a user you can't see)\n"
        "  Created: 2026-12-04T06:07:08.009Z\n  Status: uploaded\n  Attached to: work_package #101\n\n"
        "\n📄 **Pagination**: Showing 1-1 of 3 attachments total\n"
        "\n⚠️ Only some attachments are listed.\n"
    )


def test_a_page_past_the_end_gives_the_total():
    text = render(
        AttachmentList(
            work_package_id=101,
            items=[],
            page=_page(offset=40, count=0, total=3),
            notices=[],
        )
    )
    assert text == (
        "✅ No attachments for work package #101 on this page.\n"
        "\n📄 **Pagination**: offset 40 is past the end (3 attachments total)\n"
    )


PDF_DATA = {
    "id": 11,
    "file_name": "report.pdf",
    "size_bytes": 2048,
    "content_type": "application/pdf",
    "description": "Monthly report",
    "author": {"id": 3, "name": "Ada Lovelace"},
    "created_at": "2026-11-30T08:00:00Z",
    "status": "uploaded",
    "container": {"id": 101, "name": "Monthly report"},
    "container_kind": "work_package",
}


async def test_a_list_publishes_its_work_package_and_its_attachments(call_tool):
    fake = _Client(elements=[PDF, DESCRIBED_TEXT])
    result = await call_tool("list_attachments", {"work_package_id": 101}, fake)
    data = result.structured_content
    assert data["work_package_id"] == 101
    assert data["page"] == {
        "offset": 0,
        "count": 2,
        "total": 2,
        "total_exact": True,
        "next_offset": None,
        "truncated": False,
    }
    assert data["notices"] == []
    assert data["items"] == [
        PDF_DATA,
        {
            "id": 13,
            "file_name": "notes.md",
            "size_bytes": 7,
            "content_type": "text/markdown",
            "description": "Line one",
            "author": {"id": 3, "name": "Ada Lovelace"},
            "created_at": "2026-12-03T17:45:09.001000Z",
            "status": "uploaded",
            "container": {"id": 101, "name": "Monthly report"},
            "container_kind": "work_package",
        },
    ]


async def test_an_empty_list_still_names_its_work_package(call_tool):
    result = await call_tool("list_attachments", {"work_package_id": 101}, _Client())
    assert result.structured_content["work_package_id"] == 101
    assert result.structured_content["items"] == []


async def test_get_publishes_the_attachment(call_tool):
    result = await call_tool("get_attachment", {"attachment_id": 11}, _Client())
    assert result.structured_content == PDF_DATA


async def test_an_attachment_without_a_description_publishes_null(call_tool):
    fake = _Client(attachment={**PDF, "description": NO_DESCRIPTION})
    result = await call_tool("get_attachment", {"attachment_id": 11}, fake)
    assert result.structured_content["description"] is None


@pytest.mark.parametrize(
    "answer",
    [{}, {"id": 11}, {**PDF, "fileSize": None}, {**PDF, "_links": {}}],
    ids=["empty", "id only", "no size", "no author"],
)
async def test_an_attachment_op_mcp_cant_read_is_an_internal_error(tool_text, answer):
    """OpenProject always sends these fields (#277, Q6): an answer without
    one is op-mcp's to report, not a success built from placeholders."""
    with pytest.raises(ToolError, match=r"^Internal error: "):
        await tool_text("get_attachment", _Client(attachment=answer), attachment_id=11)


async def test_upload_publishes_the_attachment_openproject_returned(
    call_tool, tmp_path
):
    local = tmp_path / "report.pdf"
    local.write_bytes(b"%PDF")
    fake = _Client(upload_result=PDF)
    result = await call_tool(
        "upload_attachment", {"work_package_id": 7, "file_path": str(local)}, fake
    )
    assert result.structured_content == PDF_DATA


@pytest.mark.parametrize(
    "answer, done",
    [
        ({"id": 12}, "uploaded attachment #12 to work package #7"),
        ({**PDF, "contentType": None}, "uploaded attachment #11 to work package #7"),
    ],
    ids=["id only", "no content type"],
)
async def test_an_unreadable_upload_answer_says_the_attachment_exists(
    tool_text, tmp_path, answer, done
):
    """OpenProject created the attachment but op-mcp can't read its answer:
    the error says so, so that a retry doesn't upload it twice (#277, Q6)."""
    local = tmp_path / "blob"
    local.write_bytes(b"12345")
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "upload_attachment",
            _Client(upload_result=answer),
            work_package_id=7,
            file_path=str(local),
        )
    message = str(caught.value)
    assert message.startswith(f"Internal error: OpenProject {done}, but op-mcp ")
    assert message.endswith(
        f"Check it with get_attachment (attachment_id={answer['id']}) before retrying."
    )


async def test_an_inline_download_publishes_its_text(call_tool):
    download = {
        "content": b"abcdefghij",
        "file_name": "a.txt",
        "content_type": "text/plain",
    }
    result = await call_tool(
        "download_attachment",
        {"attachment_id": 3, "max_inline_chars": 4},
        _Client(download=download),
    )
    assert result.structured_content == {
        "id": 3,
        "file_name": "a.txt",
        "content_type": "text/plain",
        "size_bytes": 10,
        "saved_to": None,
        "text": "abcd",
        "truncated": True,
        "content_base64": None,
    }
    whole = await call_tool(
        "download_attachment", {"attachment_id": 3}, _Client(download=download)
    )
    assert whole.structured_content["text"] == "abcdefghij"
    assert whole.structured_content["truncated"] is False


async def test_a_saved_download_publishes_where_it_went(call_tool, tmp_path):
    download = {
        "content": b"%PDF",
        "file_name": "doc.pdf",
        "content_type": "application/pdf",
    }
    result = await call_tool(
        "download_attachment",
        {"attachment_id": 3, "save_path": str(tmp_path)},
        _Client(download=download),
    )
    assert result.structured_content == {
        "id": 3,
        "file_name": "doc.pdf",
        "content_type": "application/pdf",
        "size_bytes": 4,
        "saved_to": str(tmp_path / "doc.pdf"),
        "text": None,
        "truncated": False,
        "content_base64": None,
    }


async def test_delete_publishes_the_id(call_tool):
    result = await call_tool("delete_attachment", {"attachment_id": 11}, _Client())
    assert result.structured_content == {"id": 11}


# --- #449: each attachment's status --------------------------------------------
#
# Every recorded attachment is "uploaded"; the others are built from the
# representer (attachment.rb's status enum).


@pytest.mark.parametrize("status", ["uploaded", "scanned"])
async def test_a_finished_upload_states_its_status(tool_text, status):
    fake = _Client(elements=[{**PDF, "status": status}])
    text = await tool_text("list_attachments", fake, work_package_id=101)
    assert f"  Status: {status}\n" in text


@pytest.mark.parametrize(
    "status",
    ["prepared", "quarantined", "rescan", "import_prepared", "import_failed"],
)
async def test_an_attachment_that_isnt_a_finished_upload_says_so(
    tool_text, call_tool, status
):
    """In the list, the detail and the upload's answer, and published (#449):
    it is listed, never filtered out."""
    unfinished = {**PDF, "status": status}
    listed = await tool_text(
        "list_attachments", _Client(elements=[PDF, unfinished]), work_package_id=101
    )
    assert "  Status: uploaded\n" in listed
    assert f"  Status: {status} (not a finished upload)\n" in listed
    detail = await tool_text(
        "get_attachment", _Client(attachment=unfinished), attachment_id=11
    )
    assert f"  Status: {status} (not a finished upload)\n" in detail
    result = await call_tool(
        "get_attachment", {"attachment_id": 11}, _Client(attachment=unfinished)
    )
    assert result.structured_content["status"] == status
    uploaded = render(attachments_mapping.uploaded_attachment(unfinished))
    assert f"**Status**: {status} (not a finished upload)\n" in uploaded


async def test_an_attachment_without_a_status_is_an_internal_error(tool_text):
    """OpenProject 15-18 always send it (#449): the mapping is strict."""
    fake = _Client(attachment={k: v for k, v in PDF.items() if k != "status"})
    with pytest.raises(ToolError, match=r"^Internal error: "):
        await tool_text("get_attachment", fake, attachment_id=11)


# --- #539: what an attachment is attached to -------------------------------------

FIXTURES = Path(__file__).resolve().parent / "contract" / "fixtures"
MAJORS = sorted((d.name for d in FIXTURES.iterdir() if d.is_dir()), key=int)


def _recorded(major, name):
    return json.loads((FIXTURES / major / f"{name}.json").read_text(encoding="utf-8"))[
        "body"
    ]


@pytest.mark.parametrize("major", MAJORS)
def test_a_recorded_attachment_names_its_container(major):
    on_work_package = attachments_mapping.attachment(_recorded(major, "attachment"))
    assert on_work_package.container_kind == "work_package"
    assert on_work_package.container is not None
    assert on_work_package.container.id is not None
    assert on_work_package.container.name == "Contract fixture (edited)"
    on_wiki_page = attachments_mapping.attachment(
        _recorded(major, "wiki_page_attachment")
    )
    assert on_wiki_page.container_kind == "wiki_page"
    assert on_wiki_page.container is not None
    assert on_wiki_page.container.name == "Contract report"
    container = _recorded(major, "wiki_page_attachment")["_links"]["container"]
    assert container["href"] == f"/api/v3/wiki_pages/{on_wiki_page.container.id}"


def _on(href, title="Round 3 report"):
    links = {**PDF["_links"], "container": {"href": href, "title": title}}
    return {**PDF, "_links": links}


async def test_an_attachment_on_a_wiki_page_says_so(tool_text, call_tool):
    fake = _Client(attachment=_on("/api/v3/wiki_pages/4"))
    text = await tool_text("get_attachment", fake, attachment_id=11)
    assert "  Attached to: wiki_page #4 Round 3 report\n" in text
    result = await call_tool("get_attachment", {"attachment_id": 11}, fake)
    assert result.structured_content["container"] == {
        "id": 4,
        "name": "Round 3 report",
    }
    assert result.structured_content["container_kind"] == "wiki_page"


# Every path OpenProject v18.0.1 links an attachable item at
# (path_helper.rb), and two it doesn't name: no singular is guessed.
KINDS = [
    ("/api/v3/work_packages/5", "work_package"),
    ("/api/v3/wiki_pages/5", "wiki_page"),
    ("/api/v3/news/5", "news"),
    ("/api/v3/messages/5", "forum_message"),
    ("/api/v3/documents/5", "document"),
    ("/api/v3/budgets/5", "budget"),
    ("/api/v3/meetings/5", "meeting"),
    ("/api/v3/activities/5", "activity"),
    ("/api/v3/grids/5", "grid"),
    ("/api/v3/statuses/5", "statuses"),
    ("/api/v3/cost-reports/5", "cost_reports"),
]


@pytest.mark.parametrize(("href", "kind"), KINDS, ids=[kind for _, kind in KINDS])
async def test_every_kind_of_container_is_kept(tool_text, call_tool, href, kind):
    """A kind comes from a fixed table; any other path segment is published
    as it is, its hyphens as underscores: no container is dropped (#539)."""
    fake = _Client(attachment=_on(href, title="Weekly"))
    text = await tool_text("get_attachment", fake, attachment_id=11)
    assert f"  Attached to: {kind} #5 Weekly\n" in text
    data = (
        await call_tool("get_attachment", {"attachment_id": 11}, fake)
    ).structured_content
    assert data["container_kind"] == kind


@pytest.mark.parametrize(
    "href",
    ["/api/v3/documents/8/", "/openproject/api/v3/wiki_pages/4"],
    ids=["trailing slash", "path prefix"],
)
def test_a_kind_is_read_from_the_segment_before_the_id(href):
    kind = attachments_mapping.container_kind_of_href(href)
    assert (
        kind
        == {"documents": "document", "wiki_pages": "wiki_page"}[
            href.rstrip("/").split("/")[-2]
        ]
    )


async def test_a_container_the_key_cant_see(tool_text, call_tool):
    fake = _Client(
        attachment=_on("urn:openproject-org:api:v3:undisclosed", title="Hidden")
    )
    text = await tool_text("get_attachment", fake, attachment_id=11)
    assert "  Attached to: unknown (one you can't see)\n" in text
    data = (
        await call_tool("get_attachment", {"attachment_id": 11}, fake)
    ).structured_content
    assert data["container"] == {"id": None, "name": None}
    assert data["container_kind"] == "unknown"


@pytest.mark.parametrize("link", [{"href": None}, None], ids=["null href", "no link"])
async def test_an_attachment_without_a_container(tool_text, call_tool, link):
    links = {"author": PDF["_links"]["author"]}
    if link is not None:
        links["container"] = link
    fake = _Client(attachment={**PDF, "_links": links})
    text = await tool_text("get_attachment", fake, attachment_id=11)
    assert "  Attached to: nothing\n" in text
    data = (
        await call_tool("get_attachment", {"attachment_id": 11}, fake)
    ).structured_content
    assert data["container"] is None and data["container_kind"] is None


async def test_a_list_quotes_a_container_name_that_reads_as_list_syntax(tool_text):
    """A name next to an ID goes through list_value (#463); a detail prints
    it as sent."""
    sample = _on("/api/v3/work_packages/101", title="Fix **all** (ID: 9)")
    listed = await tool_text(
        "list_attachments", _Client(elements=[sample]), work_package_id=101
    )
    assert '  Attached to: work_package #101 "Fix **all** (ID: 9)"\n' in listed
    detail = await tool_text(
        "get_attachment", _Client(attachment=sample), attachment_id=11
    )
    assert "  Attached to: work_package #101 Fix **all** (ID: 9)\n" in detail
