"""Attachment tools: listing, metadata, delete and failure paths. Network-free.

Complements tests/test_attachment_tools.py (input model, text detection,
download/upload happy paths). The fakes answer as OpenProject 15-18 do: every
attachment has a file name, size, content type, description (plain text, ""
for none), author link and createdAt in UTC with milliseconds
(attachment_representer.rb; tests/contract/fixtures).
"""

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.utils.formatting import (
    format_attachment_detail,
    format_attachment_list,
    format_deleted_attachment,
    format_inline_download,
    format_saved_download,
    format_uploaded_attachment,
)

PDF = {
    "id": 11,
    "fileName": "report.pdf",
    "fileSize": 2048,
    "contentType": "application/pdf",
    "description": {"format": "plain", "raw": "Monthly report"},
    "createdAt": "2026-11-30T08:00:00.000Z",
    "_links": {"author": {"href": "/api/v3/users/3", "title": "Ada Lovelace"}},
}

NO_DESCRIPTION = {"format": "plain", "raw": "", "html": ""}

PDF_TEXT = (
    "- **report.pdf** (ID: 11)\n"
    "  Size: 2048 bytes | Type: application/pdf\n"
    "  Description: Monthly report\n"
    "  Author: Ada Lovelace\n"
    "  Created: 2026-11-30T08:00:00.000Z\n\n"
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
        "_links": {"author": {"href": "/api/v3/users/4", "title": "Alan Turing"}},
    }
    fake = _Client(elements=[PDF, other])
    result = await tool_text("list_attachments", fake, work_package_id=101)
    assert fake.calls == [("list", 101)]
    assert result == (
        "✅ **Attachments for Work Package #101 (2):**\n\n"
        + PDF_TEXT
        + "- **notes.txt** (ID: 12)\n  Size: 5 bytes | Type: text/plain\n"
        + "  Author: Alan Turing\n  Created: 2026-12-01T09:15:42.517Z\n\n"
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


async def test_download_undecodable_text_is_treated_as_binary(tool_text):
    download = {
        "content": b"\xff\xfe\x00bad",
        "file_name": "data.csv",
        "content_type": "text/csv",
    }
    fake = _Client(download=download)
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text("download_attachment", fake, attachment_id=3)
    assert str(caught.value) == (
        "Invalid input: 'data.csv' is binary (text/csv, 6 bytes). "
        "Re-run with save_path to download it to disk."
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
    assert result == f"✅ Downloaded 'report.pdf' (8 bytes) to {target}"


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


# --- the result models (ADR 0002, #277) ---------------------------------------------
#
# Before they returned result models, the tools wrote their text with
# utils.formatting's attachment formatters. The renderers write the same
# text, byte for byte, for every answer these tests give (and for every
# recorded one: tests/contract/test_contract.py).

DESCRIBED_TEXT = {
    **PDF,
    "id": 13,
    "fileName": "notes.md",
    "fileSize": 7,
    "contentType": "text/markdown",
    "description": {"format": "plain", "raw": "Line one", "html": "<p>Line one</p>"},
    "createdAt": "2026-12-03T17:45:09.001Z",
}
# An author link without a title: the text prints no Author line.
UNTITLED_AUTHOR = {**PDF, "id": 14, "_links": {"author": {"href": "/api/v3/users/9"}}}

LISTS = {
    "the shapes": [PDF, DESCRIBED_TEXT, UNTITLED_AUTHOR],
    "one": [DESCRIBED_TEXT],
    "empty": [],
}


@pytest.mark.parametrize("elements", LISTS.values(), ids=LISTS)
async def test_the_list_text_is_todays(tool_text, elements):
    text = await tool_text(
        "list_attachments", _Client(elements=elements), work_package_id=101
    )
    assert text == format_attachment_list(elements, 101)


@pytest.mark.parametrize("attachment", [PDF, DESCRIBED_TEXT, UNTITLED_AUTHOR])
async def test_the_detail_text_is_todays(tool_text, attachment):
    fake = _Client(attachment=attachment)
    text = await tool_text("get_attachment", fake, attachment_id=attachment["id"])
    assert text == format_attachment_detail(attachment, attachment["id"])


@pytest.mark.parametrize("attachment", [PDF, DESCRIBED_TEXT, UNTITLED_AUTHOR])
async def test_the_upload_text_is_todays(tool_text, tmp_path, attachment):
    local = tmp_path / "local.bin"
    local.write_bytes(b"12345")
    fake = _Client(upload_result=attachment)
    text = await tool_text(
        "upload_attachment", fake, work_package_id=7, file_path=str(local)
    )
    assert text == format_uploaded_attachment(
        attachment, attachment["id"], "local.bin", 5
    )


@pytest.mark.parametrize(
    "content, max_inline_chars",
    [(b"hello", 50000), (b"abcdefghij", 4), (b"abcd", 4), ("café ✓".encode(), 5)],
    ids=["whole", "cut", "exactly the limit", "characters, not bytes"],
)
async def test_the_inline_download_text_is_todays(tool_text, content, max_inline_chars):
    download = {
        "content": content,
        "file_name": "a.md",
        "content_type": "text/markdown",
    }
    fake = _Client(download=download)
    text = await tool_text(
        "download_attachment", fake, attachment_id=3, max_inline_chars=max_inline_chars
    )
    assert text == format_inline_download(
        "a.md", "text/markdown", len(content), content.decode(), max_inline_chars
    )


async def test_the_saved_download_text_is_todays(tool_text, tmp_path):
    download = {
        "content": b"%PDF",
        "file_name": "doc.pdf",
        "content_type": "application/pdf",
    }
    fake = _Client(download=download)
    text = await tool_text(
        "download_attachment", fake, attachment_id=3, save_path=str(tmp_path)
    )
    assert text == format_saved_download("doc.pdf", 4, str(tmp_path / "doc.pdf"))


async def test_the_delete_text_is_todays(tool_text):
    text = await tool_text("delete_attachment", _Client(), attachment_id=11)
    assert text == format_deleted_attachment(11)


PDF_DATA = {
    "id": 11,
    "file_name": "report.pdf",
    "size_bytes": 2048,
    "content_type": "application/pdf",
    "description": "Monthly report",
    "author": {"id": 3, "name": "Ada Lovelace"},
    "created_at": "2026-11-30T08:00:00Z",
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
    }


async def test_delete_publishes_the_id(call_tool):
    result = await call_tool("delete_attachment", {"attachment_id": 11}, _Client())
    assert result.structured_content == {"id": 11}
