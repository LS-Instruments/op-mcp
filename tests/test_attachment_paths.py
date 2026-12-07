"""Attachment tools and the server's files (issue #137).

Over HTTP a remote client must not read or write the server's files:
paths are refused unless OP_MCP_FILES_DIR allows one directory, and then they
stay inside it. Over stdio they are unrestricted unless that is set.
"""

import errno
import os

import pytest
from fastmcp.exceptions import ToolError
from fastmcp.server.http import _current_http_request
from starlette.requests import Request

from openproject_mcp import local_files
from openproject_mcp.arguments import InvalidArgument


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
        # The attachment as OpenProject answers an upload.
        return {
            "id": 5,
            "fileName": kwargs["file_name"],
            "fileSize": len(kwargs["file_content"]),
            "contentType": "text/plain",
            "description": {"format": "plain", "raw": "", "html": ""},
            "createdAt": "2026-12-02T10:20:30.456Z",
            "_links": {"author": {"href": "/api/v3/users/3", "title": "Ada Lovelace"}},
        }


@pytest.fixture
def client():
    return _Client()


@pytest.fixture
def network():
    """Handle the tool call as if it came in over HTTP (FastMCP's own marker).
    Set before the test opens its MCP session, so the in-memory server's
    tasks, which copy the test's context, see it too."""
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
    client, tool_text, network, secret, monkeypatch
):
    monkeypatch.delenv(local_files.FILES_DIR_ENV, raising=False)
    with pytest.raises(ToolError, match=r"^Access denied: .*OP_MCP_FILES_DIR"):
        await tool_text(
            "upload_attachment", client, work_package_id=7, file_path=str(secret)
        )
    with pytest.raises(ToolError, match=r"^Access denied: "):
        await tool_text(
            "download_attachment",
            client,
            attachment_id=1,
            save_path=str(secret.parent / "out.txt"),
        )
    assert client.uploads == []
    assert not (secret.parent / "out.txt").exists()


@pytest.mark.parametrize(
    "path",
    ["../.env", "{secret}", "sub/../../.env", "~/.env", "/etc/passwd"],
)
async def test_over_http_nothing_outside_the_files_dir(
    client, tool_text, network, files_dir, secret, path
):
    (files_dir / "sub").mkdir()
    with pytest.raises(ToolError, match=r"^(Access denied|Not found): ") as caught:
        await tool_text(
            "upload_attachment",
            client,
            work_package_id=7,
            file_path=path.format(secret=secret),
        )
    assert client.uploads == []
    assert str(files_dir) not in str(caught.value)  # the server's layout stays private


async def test_a_symlink_pointing_out_is_outside(
    client, tool_text, network, files_dir, secret
):
    (files_dir / "link.env").symlink_to(secret)
    with pytest.raises(ToolError, match=r"^Access denied: "):
        await tool_text(
            "upload_attachment", client, work_package_id=7, file_path="link.env"
        )
    assert client.uploads == []


async def test_over_http_files_inside_work_relative_to_the_dir(
    client, tool_text, network, files_dir
):
    (files_dir / "report.pdf").write_bytes(b"%PDF")
    result = await tool_text(
        "upload_attachment", client, work_package_id=7, file_path="report.pdf"
    )
    assert "uploaded" in result.lower()
    assert client.uploads[0]["file_content"] == b"%PDF"

    result = await tool_text(
        "download_attachment", client, attachment_id=1, save_path="."
    )
    assert (files_dir / "report.txt").read_bytes() == b"secret-free content"
    assert str(files_dir) not in result  # shown relative to the dir
    assert "report.txt" in result


async def test_downloads_never_write_through_a_symlink(
    client, tool_text, network, files_dir, secret
):
    target = files_dir / "inside.txt"
    target.write_text("keep")
    (files_dir / "report.txt").symlink_to(target)
    with pytest.raises(ToolError, match=r"^Access denied: "):
        await tool_text("download_attachment", client, attachment_id=1, save_path=".")
    assert target.read_text() == "keep"


@pytest.mark.parametrize("name", ["../../.bashrc", "..", "/etc/passwd", "a\\..\\b"])
async def test_an_attachments_own_name_cannot_add_directories(
    monkeypatch, tool_text, tmp_path, name
):
    """The file name comes from OpenProject: only its last part is used."""
    fake = _Client(file_name=name)
    monkeypatch.delenv(local_files.FILES_DIR_ENV, raising=False)
    out = tmp_path / "out"
    out.mkdir()
    await tool_text("download_attachment", fake, attachment_id=9, save_path=str(out))
    written = [p.name for p in out.iterdir()]
    assert len(written) == 1 and "/" not in written[0] and written[0] not in ("", "..")
    assert sorted(os.listdir(tmp_path)) == ["out"]


async def test_stdio_without_a_files_dir_is_unrestricted(
    client, tool_text, secret, monkeypatch
):
    monkeypatch.delenv(local_files.FILES_DIR_ENV, raising=False)
    await tool_text(
        "upload_attachment", client, work_package_id=7, file_path=str(secret)
    )
    assert client.uploads[0]["file_content"].startswith(b"OPENPROJECT_API_KEY")


async def test_stdio_with_a_files_dir_is_confined_too(
    client, tool_text, files_dir, secret
):
    with pytest.raises(ToolError, match=r"^Access denied: "):
        await tool_text(
            "upload_attachment", client, work_package_id=7, file_path=str(secret)
        )


async def test_a_files_dir_that_does_not_exist_is_reported(
    client, mcp_session, network, monkeypatch, tmp_path
):
    # One missing at start-up is refused there (#279, test_settings_today.py);
    # one removed while the server runs is reported at the call.
    missing = tmp_path / "missing"
    missing.mkdir()
    monkeypatch.setenv(local_files.FILES_DIR_ENV, str(missing))
    async with mcp_session(client) as session:
        missing.rmdir()
        result = await session.call_tool(
            "upload_attachment",
            {"work_package_id": 7, "file_path": "x"},
            raise_on_error=False,
        )
    assert result.is_error
    assert result.content[0].text.startswith("Unavailable: OP_MCP_FILES_DIR")


# --- From the review of #137 ------------------------------------------------


@pytest.mark.parametrize("save_path", ["../out.txt", "{outside}", "sub/../../out.txt"])
async def test_downloads_stay_inside_the_files_dir(
    client, tool_text, network, files_dir, tmp_path, save_path
):
    (files_dir / "sub").mkdir()
    outside = tmp_path / "out.txt"
    with pytest.raises(ToolError, match=r"^Access denied: "):
        await tool_text(
            "download_attachment",
            client,
            attachment_id=1,
            save_path=save_path.format(outside=outside),
        )
    assert not outside.exists()


async def test_a_symlink_named_as_save_path_is_refused(
    client, tool_text, network, files_dir, tmp_path
):
    target = tmp_path / "victim.txt"
    target.write_text("keep")
    (files_dir / "named.txt").symlink_to(target)
    with pytest.raises(ToolError, match=r"^Access denied: "):
        await tool_text(
            "download_attachment", client, attachment_id=1, save_path="named.txt"
        )
    assert target.read_text() == "keep"


async def test_a_hard_link_inside_is_replaced_not_written_through(
    client, tool_text, network, files_dir, tmp_path
):
    """A hard link someone planted in the dir must not carry a download to the
    file outside it: the download replaces the name instead."""
    outside = tmp_path / "hard-target.txt"
    outside.write_text("keep")
    os.link(outside, files_dir / "hard.txt")
    await tool_text(
        "download_attachment", client, attachment_id=1, save_path="hard.txt"
    )
    assert outside.read_text() == "keep"
    assert (files_dir / "hard.txt").read_bytes() == b"secret-free content"


async def test_a_hard_linked_file_is_not_read_when_confined(
    client, tool_text, network, files_dir, secret
):
    os.link(secret, files_dir / "linked.env")
    with pytest.raises(ToolError, match=r"^Access denied: .*hard links"):
        await tool_text(
            "upload_attachment", client, work_package_id=7, file_path="linked.env"
        )
    assert client.uploads == []


@pytest.mark.parametrize(
    "tool, arguments, category",
    [
        (
            "download_attachment",
            {"attachment_id": 1, "save_path": "nope/x.txt"},
            "Not found",
        ),
        (
            "upload_attachment",
            {"work_package_id": 7, "file_path": "a" * 5000},
            "Invalid input",
        ),
        (
            "download_attachment",
            {"attachment_id": 1, "save_path": "b" * 5000},
            "Invalid input",
        ),
    ],
    ids=["missing-subdir", "long-upload-name", "long-download-name"],
)
async def test_filesystem_errors_never_show_the_servers_layout(
    client, tool_text, network, files_dir, tool, arguments, category
):
    with pytest.raises(ToolError, match=rf"^{category}: ") as caught:
        await tool_text(tool, client, **arguments)
    assert str(files_dir) not in str(caught.value)
    assert str(files_dir.parent) not in str(caught.value)


async def test_a_missing_directory_with_a_trailing_slash_is_not_a_file_name(
    client, tool_text, tmp_path, monkeypatch
):
    monkeypatch.delenv(local_files.FILES_DIR_ENV, raising=False)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(
        ToolError, match=r"^Not found: directory 'newdir/' does not exist"
    ):
        await tool_text(
            "download_attachment", client, attachment_id=1, save_path="newdir/"
        )
    assert not (tmp_path / "newdir").exists()


def test_a_name_the_file_system_cant_store_is_invalid_input(tmp_path):
    """macOS refuses an undecodable byte in a name with EILSEQ: the caller's
    path, not a fault of the server (#275), worded like the tool's other
    argument errors (#440)."""
    error = OSError(errno.EILSEQ, "Illegal byte sequence")
    path = tmp_path / "a\udc80b"
    failure = local_files._os_failure(error, path)
    assert isinstance(failure, InvalidArgument)
    assert str(failure) == (
        f"{str(path)!r}: the file system can't store this name; pass the name "
        "as valid Unicode"
    )


@pytest.mark.parametrize(
    ("error", "why"),
    [
        (
            OSError(errno.EISDIR, "Is a directory"),
            "the path is a directory; pass the path of a file",
        ),
        (
            IsADirectoryError("a folder"),
            "the path is a directory; pass the path of a file",
        ),
        (
            OSError(errno.ENOTDIR, "Not a directory"),
            "a part of the path before the file name is a file, not a "
            "directory; pass a path in an existing directory",
        ),
        (
            OSError(errno.ENAMETOOLONG, "File name too long"),
            "the path or a name in it is too long; pass a shorter path or file name",
        ),
    ],
    ids=["EISDIR", "IsADirectoryError", "ENOTDIR", "ENAMETOOLONG"],
)
def test_a_path_the_caller_got_wrong_says_how_to_fix_it(tmp_path, error, why):
    """Each argument error names the path, quoted, and how to fix the call
    (#440), not the bare OS text."""
    path = tmp_path / "x"
    failure = local_files._os_failure(error, path)
    assert isinstance(failure, InvalidArgument)
    assert str(failure) == f"{str(path)!r}: {why}"


async def test_a_file_where_a_directory_should_be_says_how_to_fix_it(
    client, tool_text, tmp_path, monkeypatch
):
    monkeypatch.delenv(local_files.FILES_DIR_ENV, raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "afile").write_bytes(b"x")
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "upload_attachment", client, work_package_id=1, file_path="afile/x"
        )
    assert str(caught.value) == (
        "Invalid input: Failed to upload attachment: 'afile/x': a part of the "
        "path before the file name is a file, not a directory; pass a path in "
        "an existing directory"
    )
