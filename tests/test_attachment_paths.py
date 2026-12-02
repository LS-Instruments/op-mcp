"""Attachment tools and the server's files (issue #137).

Over HTTP/SSE a remote client must not read or write the server's files:
paths are refused unless OP_MCP_FILES_DIR allows one directory, and then they
stay inside it. Over stdio they are unrestricted unless that is set.
"""

import os

import pytest
from fastmcp.exceptions import ToolError
from fastmcp.server.http import _current_http_request
from starlette.requests import Request

from openproject_mcp import local_files
from openproject_mcp.tools import attachments


class _Client:
    def __init__(self, file_name="report.txt"):
        self.uploads = []
        self.file_name = file_name

    async def download_attachment(self, attachment_id):
        return {
            "content": b"secret-free content",
            "file_name": self.file_name,
            "content_type": "text/plain",
        }

    async def upload_attachment(self, **kwargs):
        self.uploads.append(kwargs)
        return {"id": 5, "fileName": kwargs["file_name"]}


@pytest.fixture
def client(monkeypatch):
    fake = _Client()
    monkeypatch.setattr(attachments, "get_client", lambda: fake)
    return fake


@pytest.fixture
def network():
    """Handle the tool call as if it came in over HTTP (FastMCP's own marker)."""
    token = _current_http_request.set(Request({"type": "http", "headers": []}))
    yield
    _current_http_request.reset(token)


@pytest.fixture
def files_dir(tmp_path, monkeypatch):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    monkeypatch.setenv(local_files.FILES_DIR_ENV, str(allowed))
    return allowed


@pytest.fixture
def secret(tmp_path):
    path = tmp_path / ".env"
    path.write_text("OPENPROJECT_API_KEY=do-not-leak\n")
    return path


def test_the_network_is_detected_from_fastmcps_request_context(network):
    assert local_files.over_network()


def test_stdio_is_not_the_network():
    assert not local_files.over_network()


async def test_over_http_paths_are_refused_without_a_files_dir(
    client, network, secret, monkeypatch
):
    monkeypatch.delenv(local_files.FILES_DIR_ENV, raising=False)
    with pytest.raises(ToolError, match=r"^Access denied: .*OP_MCP_FILES_DIR"):
        await attachments.upload_attachment.fn(work_package_id=7, file_path=str(secret))
    with pytest.raises(ToolError, match=r"^Access denied: "):
        await attachments.download_attachment.fn(
            attachment_id=1, save_path=str(secret.parent / "out.txt")
        )
    assert client.uploads == []
    assert not (secret.parent / "out.txt").exists()


@pytest.mark.parametrize(
    "path",
    ["../.env", "{secret}", "sub/../../.env", "~/.env", "/etc/passwd"],
)
async def test_over_http_nothing_outside_the_files_dir(
    client, network, files_dir, secret, path
):
    (files_dir / "sub").mkdir()
    with pytest.raises(ToolError, match=r"^(Access denied|Not found): ") as caught:
        await attachments.upload_attachment.fn(
            work_package_id=7, file_path=path.format(secret=secret)
        )
    assert client.uploads == []
    assert str(files_dir) not in str(caught.value)  # the server's layout stays private


async def test_a_symlink_pointing_out_is_outside(client, network, files_dir, secret):
    (files_dir / "link.env").symlink_to(secret)
    with pytest.raises(ToolError, match=r"^Access denied: "):
        await attachments.upload_attachment.fn(work_package_id=7, file_path="link.env")
    assert client.uploads == []


async def test_over_http_files_inside_work_relative_to_the_dir(
    client, network, files_dir
):
    (files_dir / "report.pdf").write_bytes(b"%PDF")
    result = await attachments.upload_attachment.fn(
        work_package_id=7, file_path="report.pdf"
    )
    assert "uploaded" in result.lower()
    assert client.uploads[0]["file_content"] == b"%PDF"

    result = await attachments.download_attachment.fn(attachment_id=1, save_path=".")
    assert (files_dir / "report.txt").read_bytes() == b"secret-free content"
    assert str(files_dir) not in result  # shown relative to the dir
    assert "report.txt" in result


async def test_downloads_never_write_through_a_symlink(
    client, network, files_dir, secret
):
    target = files_dir / "inside.txt"
    target.write_text("keep")
    (files_dir / "report.txt").symlink_to(target)
    with pytest.raises(ToolError, match=r"^Access denied: "):
        await attachments.download_attachment.fn(attachment_id=1, save_path=".")
    assert target.read_text() == "keep"


@pytest.mark.parametrize("name", ["../../.bashrc", "..", "/etc/passwd", "a\\..\\b"])
async def test_an_attachments_own_name_cannot_add_directories(
    monkeypatch, tmp_path, name
):
    """The file name comes from OpenProject: only its last part is used."""
    fake = _Client(file_name=name)
    monkeypatch.setattr(attachments, "get_client", lambda: fake)
    monkeypatch.delenv(local_files.FILES_DIR_ENV, raising=False)
    out = tmp_path / "out"
    out.mkdir()
    await attachments.download_attachment.fn(attachment_id=9, save_path=str(out))
    written = [p.name for p in out.iterdir()]
    assert len(written) == 1 and "/" not in written[0] and written[0] not in ("", "..")
    assert sorted(os.listdir(tmp_path)) == ["out"]


async def test_stdio_without_a_files_dir_is_unrestricted(client, secret, monkeypatch):
    monkeypatch.delenv(local_files.FILES_DIR_ENV, raising=False)
    await attachments.upload_attachment.fn(work_package_id=7, file_path=str(secret))
    assert client.uploads[0]["file_content"].startswith(b"OPENPROJECT_API_KEY")


async def test_stdio_with_a_files_dir_is_confined_too(client, files_dir, secret):
    with pytest.raises(ToolError, match=r"^Access denied: "):
        await attachments.upload_attachment.fn(work_package_id=7, file_path=str(secret))


async def test_a_files_dir_that_does_not_exist_is_reported(
    client, network, monkeypatch, tmp_path
):
    monkeypatch.setenv(local_files.FILES_DIR_ENV, str(tmp_path / "missing"))
    with pytest.raises(ToolError, match=r"^Unavailable: OP_MCP_FILES_DIR"):
        await attachments.upload_attachment.fn(work_package_id=7, file_path="x")
