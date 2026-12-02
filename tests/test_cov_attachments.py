"""Attachment tools: listing, metadata, delete and failure paths. Network-free.

Complements tests/test_attachment_tools.py (input model, text detection,
download/upload happy paths).
"""

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.tools import attachments

PDF = {
    "id": 11,
    "fileName": "report.pdf",
    "fileSize": 2048,
    "contentType": "application/pdf",
    "description": {"format": "plain", "raw": "Monthly report"},
    "createdAt": "2026-11-30T08:00:00Z",
    "_links": {"author": {"href": "/api/v3/users/3", "title": "Ada Lovelace"}},
}

PDF_TEXT = (
    "- **report.pdf** (ID: 11)\n"
    "  Size: 2048 bytes | Type: application/pdf\n"
    "  Description: Monthly report\n"
    "  Author: Ada Lovelace\n"
    "  Created: 2026-11-30T08:00:00Z\n\n"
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


def _use(monkeypatch, fake):
    monkeypatch.setattr(attachments, "get_client", lambda: fake)
    return fake


async def test_list_attachments(monkeypatch):
    other = {
        "id": 12,
        "fileName": "notes.txt",
        "fileSize": 5,
        "contentType": "text/plain",
    }
    fake = _use(monkeypatch, _Client(elements=[PDF, other]))
    result = await attachments.list_attachments.fn(work_package_id=101)
    assert fake.calls == [("list", 101)]
    assert result == (
        "✅ **Attachments for Work Package #101 (2):**\n\n"
        + PDF_TEXT
        + "- **notes.txt** (ID: 12)\n  Size: 5 bytes | Type: text/plain\n\n"
    )


async def test_list_attachments_empty(monkeypatch):
    _use(monkeypatch, _Client())
    assert (
        await attachments.list_attachments.fn(work_package_id=101)
        == "No attachments found for work package #101."
    )


async def test_get_attachment(monkeypatch):
    fake = _use(monkeypatch, _Client())
    result = await attachments.get_attachment.fn(attachment_id=11)
    assert fake.calls == [("get", 11)]
    assert result == "✅ **Attachment #11**\n\n" + PDF_TEXT


async def test_get_attachment_without_id_uses_requested_one(monkeypatch):
    _use(monkeypatch, _Client(attachment={}))
    result = await attachments.get_attachment.fn(attachment_id=11)
    assert result.startswith("✅ **Attachment #11**\n\n- **unnamed** (ID: N/A)\n")


async def test_download_undecodable_text_is_treated_as_binary(monkeypatch):
    download = {
        "content": b"\xff\xfe\x00bad",
        "file_name": "data.csv",
        "content_type": "text/csv",
    }
    _use(monkeypatch, _Client(download=download))
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await attachments.download_attachment.fn(attachment_id=3)
    assert str(caught.value) == (
        "Invalid input: 'data.csv' is binary (text/csv, 6 bytes). "
        "Re-run with save_path to download it to disk."
    )


async def test_download_to_explicit_file_path(monkeypatch, tmp_path):
    download = {
        "content": b"%PDF-1.7",
        "file_name": "report.pdf",
        "content_type": "application/pdf",
    }
    _use(monkeypatch, _Client(download=download))
    target = tmp_path / "renamed.pdf"
    result = await attachments.download_attachment.fn(
        attachment_id=11, save_path=str(target)
    )
    assert target.read_bytes() == b"%PDF-1.7"
    assert result == f"✅ Downloaded 'report.pdf' (8 bytes) to {target}"


async def test_upload_reports_content_type(monkeypatch, tmp_path):
    local = tmp_path / "report.pdf"
    local.write_bytes(b"%PDF")
    fake = _use(
        monkeypatch,
        _Client(
            upload_result={
                "id": 11,
                "fileName": "report.pdf",
                "fileSize": 4,
                "contentType": "application/pdf",
            }
        ),
    )
    result = await attachments.upload_attachment.fn(
        work_package_id=7, file_path=str(local)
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


async def test_upload_falls_back_to_local_name_and_size(monkeypatch, tmp_path):
    local = tmp_path / "blob"
    local.write_bytes(b"12345")
    _use(monkeypatch, _Client(upload_result={}))
    result = await attachments.upload_attachment.fn(
        work_package_id=7, file_path=str(local)
    )
    assert result == (
        "✅ Attachment uploaded successfully!\n\n**ID**: #N/A\n**File**: blob\n**Size**: 5 bytes\n"
    )


async def test_delete_attachment(monkeypatch):
    fake = _use(monkeypatch, _Client())
    assert (
        await attachments.delete_attachment.fn(attachment_id=11)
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
async def test_api_failure_is_reported(monkeypatch, tool, kwargs, prefix):
    # NOTE (#139): the [delete_attachment] case fails. delete_attachment raises
    # failure(OPENPROJECT_ERROR, ...) for every exception instead of
    # tool_error(e, ...), so a 403 is reported as "OpenProject error", not
    # "Access denied" (and a 404 would not be "Not found").
    _use(monkeypatch, _Client(fail_with=OpenProjectAPIError(403, "Forbidden")))
    with pytest.raises(ToolError, match=r"^Access denied: ") as caught:
        await getattr(attachments, tool).fn(**kwargs)
    assert str(caught.value) == f"Access denied: {prefix}: Forbidden"


async def test_upload_failure_is_reported(monkeypatch, tmp_path):
    local = tmp_path / "a.txt"
    local.write_bytes(b"x")
    _use(
        monkeypatch,
        _Client(fail_with=OpenProjectAPIError(413, "Payload Too Large")),
    )
    with pytest.raises(ToolError, match=r"^OpenProject error: ") as caught:
        await attachments.upload_attachment.fn(work_package_id=7, file_path=str(local))
    assert str(caught.value) == (
        "OpenProject error: Failed to upload attachment: Payload Too Large"
    )
