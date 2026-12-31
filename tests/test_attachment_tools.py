"""Attachment tools: input model, text, text detection. Network-free.

Client-side request code for attachments is covered in tests/test_client_http.py.
"""

import pytest
from fastmcp.exceptions import ToolError
from pydantic import ValidationError
from tool_args import validate_args

from openproject_mcp.mapping import attachments as attachments_mapping
from openproject_mcp.presentation import render
from openproject_mcp.tools import attachments
from openproject_mcp.tools.attachments import _looks_like_text


class _Client:
    def __init__(self, content=b"", file_name="a.txt", content_type="text/plain"):
        self.download = {
            "content": content,
            "file_name": file_name,
            "content_type": content_type,
        }
        self.uploads = []

    async def download_attachment(self, attachment_id):
        return self.download

    async def upload_attachment(self, **kwargs):
        self.uploads.append(kwargs)
        # The attachment as OpenProject answers an upload.
        return {
            "id": 11,
            "fileName": kwargs["file_name"],
            "fileSize": len(kwargs["file_content"]),
            "contentType": kwargs["content_type"] or "application/octet-stream",
            "description": {
                "format": "plain",
                "raw": kwargs["description"] or "",
                "html": "",
            },
            "createdAt": "2026-12-02T10:20:30.456Z",
            "status": "uploaded",
            "_links": {"author": {"href": "/api/v3/users/3", "title": "Ada Lovelace"}},
        }


def test_upload_input_defaults():
    model = validate_args(
        attachments.upload_attachment,
        work_package_id=1024,
        file_path="/tmp/report.pdf",
        description="Monthly report",
    )
    assert model.model_dump() == {
        "work_package_id": 1024,
        "wiki_page_id": None,
        "file_path": "/tmp/report.pdf",
        "file_name": None,
        "description": "Monthly report",
        "content_text": None,
        "content_base64": None,
    }


@pytest.mark.parametrize(
    "kwargs",
    [
        {"work_package_id": 0, "file_path": "/tmp/x"},
        {"work_package_id": -1, "file_path": "/tmp/x"},
        {"work_package_id": 1, "file_path": ""},
    ],
)
def test_upload_input_rejects_invalid(kwargs):
    with pytest.raises(ValidationError):
        validate_args(attachments.upload_attachment, **kwargs)


def test_an_attachment_text_gives_every_field():
    """An attachment as get_attachment shows it: every field, the author by
    name and ID."""
    sample = {
        "id": 577,
        "fileName": "protocol.md",
        "fileSize": 20801,
        "contentType": "text/plain",
        "description": {"format": "plain", "raw": "Meeting protocol"},
        "createdAt": "2026-06-26T12:16:05.168Z",
        "status": "uploaded",
        "_links": {"author": {"href": "/api/v3/users/5", "title": "Ivan Matveev"}},
    }
    assert render(attachments_mapping.attachment(sample)) == (
        "✅ **Attachment #577**\n\n"
        "- **protocol.md** (ID: 577)\n"
        "  Size: 20801 bytes | Type: text/plain\n"
        "  Description: Meeting protocol\n"
        "  Author: Ivan Matveev (ID: 5)\n"
        "  Created: 2026-06-26T12:16:05.168Z\n  Status: uploaded\n"
        "  Attached to: nothing\n\n"
    )


@pytest.mark.parametrize(
    "file_name,content_type,expected",
    [
        ("a.md", "text/plain", True),
        ("a.json", "application/json", True),
        ("notes", "text/markdown", True),
        ("drawing", "image/svg+xml", True),
        ("server.LOG", "application/octet-stream", True),
        ("data", None, False),
        ("photo.png", "image/png", False),
        ("doc.pdf", "application/pdf", False),
    ],
)
def test_looks_like_text(file_name, content_type, expected):
    assert _looks_like_text(file_name, content_type) is expected


async def test_download_returns_text_inline(tool_text):
    client = _Client(b"hello", "a.md", "text/markdown")
    result = await tool_text("download_attachment", client, attachment_id=1)
    assert result == (
        "✅ **a.md** (ID: 1, text/markdown, 5 bytes, the whole file):\n\nhello"
    )


async def test_download_truncates_long_text(tool_text):
    client = _Client(b"abcdefghij")
    result = await tool_text(
        "download_attachment", client, attachment_id=1, max_inline_chars=4
    )
    assert result == (
        "✅ **a.txt** (ID: 1, text/plain, 10 bytes, the first 4 characters):\n\nabcd"
    )


async def test_download_binary_asks_for_save_path(tool_text):
    client = _Client(b"%PDF", "doc.pdf", "application/pdf")
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text("download_attachment", client, attachment_id=1)
    message = str(caught.value)
    assert "binary" in message and "save_path" in message


async def test_download_saves_into_directory(tool_text, tmp_path):
    client = _Client(b"%PDF", "doc.pdf", "application/pdf")
    result = await tool_text(
        "download_attachment", client, attachment_id=1, save_path=str(tmp_path)
    )
    assert (tmp_path / "doc.pdf").read_bytes() == b"%PDF"
    assert str(tmp_path / "doc.pdf") in result


async def test_upload_missing_file(tool_text, tmp_path):
    client = _Client()
    missing = tmp_path / "nope.txt"
    with pytest.raises(ToolError, match=r"^Not found: ") as caught:
        await tool_text(
            "upload_attachment", client, work_package_id=7, file_path=str(missing)
        )
    assert str(caught.value) == (
        f"Not found: Failed to upload attachment: no file at {str(missing)!r}; "
        "check the path"
    )
    assert client.uploads == []


async def test_upload_sends_file(tool_text, tmp_path):
    client = _Client()
    local = tmp_path / "local.txt"
    local.write_bytes(b"data")
    result = await tool_text(
        "upload_attachment",
        client,
        work_package_id=7,
        file_path=str(local),
        file_name="notes.csv",
        description="d",
    )
    assert "uploaded successfully" in result
    assert client.uploads == [
        {
            "work_package_id": 7,
            "file_content": b"data",
            "file_name": "notes.csv",
            "description": "d",
            "content_type": "text/csv",
        }
    ]


@pytest.fixture
def home(monkeypatch, tmp_path):
    """A temporary home directory, so "~" resolves into tmp_path."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Windows
    return tmp_path


@pytest.mark.parametrize("save_path", ["~", "~/doc.pdf"])
async def test_download_expands_the_home_directory(tool_text, home, save_path):
    """A path starting with ~ means the home directory, not a folder named "~" (#117)."""
    client = _Client(b"%PDF", "doc.pdf", "application/pdf")
    result = await tool_text(
        "download_attachment", client, attachment_id=1, save_path=save_path
    )
    assert (home / "doc.pdf").read_bytes() == b"%PDF"
    assert str(home / "doc.pdf") in result


async def test_upload_expands_the_home_directory(tool_text, home):
    client = _Client()
    (home / "report.txt").write_bytes(b"data")
    result = await tool_text(
        "upload_attachment", client, work_package_id=7, file_path="~/report.txt"
    )
    assert "uploaded successfully" in result, result
    assert client.uploads[0]["file_content"] == b"data"
    assert client.uploads[0]["file_name"] == "report.txt"


async def test_upload_missing_file_names_the_expanded_path(tool_text, home):
    client = _Client()
    with pytest.raises(ToolError, match=r"^Not found: ") as caught:
        await tool_text(
            "upload_attachment", client, work_package_id=7, file_path="~/nope.txt"
        )
    assert f"no file at {str(home / 'nope.txt')!r}" in str(caught.value)
