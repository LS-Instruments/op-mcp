"""Attachment tools and the server's files (issue #137).

Over HTTP a remote client must not read or write the server's files:
paths are refused unless OP_MCP_FILES_DIR allows one directory, and then they
stay inside it. Over stdio they are unrestricted unless that is set.
"""

import errno
import os
from pathlib import Path, PureWindowsPath

import pytest
from fastmcp.exceptions import ToolError
from fastmcp.server.http import _current_http_request
from starlette.requests import Request
from system_env import posix_only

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
            "status": "uploaded",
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
    path.write_text("OPENPROJECT_API_KEY=do-not-leak\n", encoding="utf-8")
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
    target.write_text("keep", encoding="utf-8")
    (files_dir / "report.txt").symlink_to(target)
    with pytest.raises(ToolError, match=r"^Access denied: "):
        await tool_text("download_attachment", client, attachment_id=1, save_path=".")
    assert target.read_text(encoding="utf-8") == "keep"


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
    # With the tool's lead, as every other error since #440 (#472).
    assert result.content[0].text == (
        "Unavailable: Failed to upload attachment: OP_MCP_FILES_DIR is set on the "
        "server but is not a directory, so no files can be read or written"
    )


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
    target.write_text("keep", encoding="utf-8")
    (files_dir / "named.txt").symlink_to(target)
    with pytest.raises(ToolError, match=r"^Access denied: "):
        await tool_text(
            "download_attachment", client, attachment_id=1, save_path="named.txt"
        )
    assert target.read_text(encoding="utf-8") == "keep"


async def test_a_hard_link_inside_is_replaced_not_written_through(
    client, tool_text, network, files_dir, tmp_path
):
    """A hard link someone planted in the dir must not carry a download to the
    file outside it: the download replaces the name instead."""
    outside = tmp_path / "hard-target.txt"
    outside.write_text("keep", encoding="utf-8")
    os.link(outside, files_dir / "hard.txt")
    await tool_text(
        "download_attachment", client, attachment_id=1, save_path="hard.txt"
    )
    assert outside.read_text(encoding="utf-8") == "keep"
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
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "download_attachment", client, attachment_id=1, save_path="newdir/"
        )
    assert str(caught.value) == (
        "Not found: Failed to download attachment: no directory at 'newdir/'; "
        "pass an existing directory, or the path of a file in one"
    )
    assert not (tmp_path / "newdir").exists()


def test_a_name_the_file_system_cant_store_is_invalid_input(tmp_path):
    """macOS refuses an undecodable byte in a name with EILSEQ: the caller's
    path, not a fault of the server (#275), worded like the tool's other
    argument errors (#440)."""
    error = OSError(errno.EILSEQ, "Illegal byte sequence")
    path = tmp_path / "a\udc80b"
    failure = local_files._os_failure(error, path, "read")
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
    failure = local_files._os_failure(error, path, "read")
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
        "Invalid input: Failed to upload attachment: "
        f"{str(Path('afile/x'))!r}: a part of the "
        "path before the file name is a file, not a directory; pass a path in "
        "an existing directory"
    )


# --- Every path error, in full (#460) ---------------------------------------
# Each reads like the tool's other errors, "<category>: Failed to <what the
# tool does>: <why>", and the why says how to fix the call where the caller
# can (#440, #460).

UPLOAD = "Failed to upload attachment"
DOWNLOAD = "Failed to download attachment"


async def _error(tool_text, client, tool, **arguments):
    with pytest.raises(ToolError) as caught:
        await tool_text(tool, client, **arguments)
    return str(caught.value)


@pytest.fixture
def stdio_here(tmp_path, monkeypatch):
    """Over stdio, without OP_MCP_FILES_DIR, in tmp_path: relative paths are
    shown as given."""
    monkeypatch.delenv(local_files.FILES_DIR_ENV, raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def unprivileged():
    posix_only("chmod that forbids access")
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("root reads and writes whatever the permissions say")


async def test_upload_of_a_missing_file(client, tool_text, stdio_here):
    error = await _error(
        tool_text, client, "upload_attachment", work_package_id=7, file_path="nofile"
    )
    assert error == f"Not found: {UPLOAD}: no file at 'nofile'; check the path"
    assert client.uploads == []


async def test_upload_of_a_directory(client, tool_text, stdio_here):
    """It exists, so it isn't "Not found" (1.x): the caller passed the wrong
    kind of path (#460)."""
    (stdio_here / "docs").mkdir()
    error = await _error(
        tool_text, client, "upload_attachment", work_package_id=7, file_path="docs/"
    )
    assert error == (
        f"Invalid input: {UPLOAD}: 'docs': the path is a directory; pass the path "
        "of a file"
    )


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named pipes")
async def test_upload_of_a_named_pipe(client, tool_text, stdio_here):
    os.mkfifo(stdio_here / "pipe")
    error = await _error(
        tool_text, client, "upload_attachment", work_package_id=7, file_path="pipe"
    )
    assert error == (
        f"Invalid input: {UPLOAD}: 'pipe': the path is not a regular file (a "
        "device, a pipe or a socket); pass the path of a file"
    )


@pytest.fixture(params=["http", "stdio"])
def confined(request, files_dir):
    """OP_MCP_FILES_DIR set, over HTTP or over stdio: how each names a path in
    it that the caller gave as ``name``."""
    if request.param == "stdio":
        return lambda name: str(files_dir.resolve() / name)
    token = _current_http_request.set(Request({"type": "http", "headers": []}))
    request.addfinalizer(lambda: _current_http_request.reset(token))
    return lambda name: name


async def test_upload_of_a_dangling_symlink_names_the_link(
    client, tool_text, files_dir, confined
):
    """Not its target: the caller didn't pass that path (#460)."""
    (files_dir / "dangling").symlink_to(files_dir / "missing.txt")
    error = await _error(
        tool_text, client, "upload_attachment", work_package_id=7, file_path="dangling"
    )
    assert error == (
        f"Not found: {UPLOAD}: no file at {confined('dangling')!r}; check the path"
    )
    assert "missing.txt" not in error


async def test_upload_of_a_symlink_to_a_directory_names_the_link(
    client, tool_text, files_dir, confined
):
    (files_dir / "dir").mkdir()
    (files_dir / "link_dir").symlink_to(files_dir / "dir")
    error = await _error(
        tool_text, client, "upload_attachment", work_package_id=7, file_path="link_dir"
    )
    assert error == (
        f"Invalid input: {UPLOAD}: {confined('link_dir')!r}: the path is a "
        "directory; pass the path of a file"
    )


async def test_upload_of_a_dangling_symlink_unconfined(client, tool_text, stdio_here):
    (stdio_here / "dangling").symlink_to(stdio_here / "missing.txt")
    error = await _error(
        tool_text, client, "upload_attachment", work_package_id=7, file_path="dangling"
    )
    assert error == f"Not found: {UPLOAD}: no file at 'dangling'; check the path"


async def test_upload_of_an_unreadable_file(
    client, tool_text, stdio_here, unprivileged
):
    locked = stdio_here / "locked.txt"
    locked.write_bytes(b"x")
    locked.chmod(0)
    try:
        error = await _error(
            tool_text,
            client,
            "upload_attachment",
            work_package_id=7,
            file_path="locked.txt",
        )
    finally:
        locked.chmod(0o600)
    assert error == (
        f"Access denied: {UPLOAD}: 'locked.txt': the server has no permission to "
        "read it; pass a file it can read"
    )


async def test_upload_of_a_file_the_system_fails_to_read(
    client, tool_text, stdio_here, monkeypatch
):
    (stdio_here / "f.txt").write_bytes(b"x")

    def failing(self):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(type(stdio_here), "read_bytes", failing)
    error = await _error(
        tool_text, client, "upload_attachment", work_package_id=7, file_path="f.txt"
    )
    assert error == f"Internal error: {UPLOAD}: 'f.txt': Input/output error"


async def test_upload_with_a_nul_in_the_path(client, tool_text, stdio_here):
    error = await _error(
        tool_text, client, "upload_attachment", work_package_id=7, file_path="a\0b"
    )
    assert error == (
        f"Invalid input: {UPLOAD}: 'a\\x00b': a path can't contain a NUL "
        "character; pass the path without it"
    )


async def test_upload_of_a_name_too_long(client, tool_text, stdio_here):
    name = "a" * 5000
    error = await _error(
        tool_text, client, "upload_attachment", work_package_id=7, file_path=name
    )
    assert error == (
        f"Invalid input: {UPLOAD}: {name!r}: the path or a name in it is too "
        "long; pass a shorter path or file name"
    )


@pytest.mark.parametrize(
    ("tool", "arguments", "lead"),
    [
        ("upload_attachment", {"work_package_id": 7, "file_path": "x"}, UPLOAD),
        ("download_attachment", {"attachment_id": 1, "save_path": "x"}, DOWNLOAD),
    ],
    ids=["upload", "download"],
)
async def test_over_http_without_a_files_dir(
    client, tool_text, network, monkeypatch, tool, arguments, lead
):
    monkeypatch.delenv(local_files.FILES_DIR_ENV, raising=False)
    error = await _error(tool_text, client, tool, **arguments)
    assert error == (
        f"Access denied: {lead}: local file paths are disabled when the server "
        "is reached over HTTP; the server's operator can allow one directory "
        "with OP_MCP_FILES_DIR"
    )


@pytest.mark.parametrize(
    ("tool", "arguments", "lead"),
    [
        ("upload_attachment", {"work_package_id": 7, "file_path": "../.env"}, UPLOAD),
        (
            "download_attachment",
            {"attachment_id": 1, "save_path": "../.env"},
            DOWNLOAD,
        ),
    ],
    ids=["upload", "download"],
)
async def test_over_http_a_path_outside_the_files_dir(
    client, tool_text, network, files_dir, secret, tool, arguments, lead
):
    error = await _error(tool_text, client, tool, **arguments)
    assert error == (
        f"Access denied: {lead}: '../.env' is outside the allowed directory; "
        "pass a path inside it"
    )
    assert secret.read_text(encoding="utf-8") == "OPENPROJECT_API_KEY=do-not-leak\n"


async def test_over_stdio_a_path_outside_the_files_dir(
    client, tool_text, files_dir, secret
):
    """The caller runs the server: it may see the directory it set."""
    error = await _error(
        tool_text,
        client,
        "upload_attachment",
        work_package_id=7,
        file_path=str(secret),
    )
    assert error == (
        f"Access denied: {UPLOAD}: {str(secret)!r} is outside OP_MCP_FILES_DIR "
        f"({files_dir.resolve()}); pass a path inside it"
    )


async def test_upload_of_a_hard_linked_file_when_confined(
    client, tool_text, network, files_dir, secret
):
    os.link(secret, files_dir / "linked.env")
    error = await _error(
        tool_text,
        client,
        "upload_attachment",
        work_package_id=7,
        file_path="linked.env",
    )
    assert error == (
        f"Access denied: {UPLOAD}: 'linked.env' has other hard links, and one "
        "may be outside the allowed directory; pass the path of a copy of the file"
    )


async def test_download_into_a_missing_directory(client, tool_text, network, files_dir):
    error = await _error(
        tool_text,
        client,
        "download_attachment",
        attachment_id=1,
        save_path="nope/x.txt",
    )
    assert error == (
        f"Not found: {DOWNLOAD}: no directory at 'nope'; pass a path in an "
        "existing directory"
    )


async def test_download_onto_a_symlink(client, tool_text, network, files_dir, tmp_path):
    (files_dir / "named.txt").symlink_to(tmp_path / "victim.txt")
    error = await _error(
        tool_text,
        client,
        "download_attachment",
        attachment_id=1,
        save_path="named.txt",
    )
    assert error == (
        f"Access denied: {DOWNLOAD}: 'named.txt' is a symbolic link, and a "
        "download never writes through one; pass another file name, or a directory"
    )


async def test_download_into_a_directory_the_server_cant_write(
    client, tool_text, network, files_dir, unprivileged
):
    locked = files_dir / "ro"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        error = await _error(
            tool_text,
            client,
            "download_attachment",
            attachment_id=1,
            save_path="ro/x.txt",
        )
    finally:
        locked.chmod(0o700)
    assert error == (
        f"Access denied: {DOWNLOAD}: 'ro/x.txt': the server has no permission to "
        "write it; pass a path in a directory it can write to"
    )


async def test_download_onto_a_directory_of_the_attachments_name(
    client, tool_text, network, files_dir
):
    (files_dir / "report.txt").mkdir()
    error = await _error(
        tool_text, client, "download_attachment", attachment_id=1, save_path="."
    )
    assert error == (
        f"Invalid input: {DOWNLOAD}: 'report.txt': the path is a directory; pass "
        "the path of a file"
    )


async def test_download_under_a_file(client, tool_text, network, files_dir):
    (files_dir / "afile").write_bytes(b"x")
    error = await _error(
        tool_text,
        client,
        "download_attachment",
        attachment_id=1,
        save_path="afile/x.txt",
    )
    assert error == (
        f"Invalid input: {DOWNLOAD}: {str(Path('afile/x.txt'))!r}: a part of the path before "
        "the file name is a file, not a directory; pass a path in an existing "
        "directory"
    )


async def test_download_with_a_nul_in_the_path(client, tool_text, stdio_here):
    error = await _error(
        tool_text, client, "download_attachment", attachment_id=1, save_path="a\0b"
    )
    assert error == (
        f"Invalid input: {DOWNLOAD}: 'a\\x00b': a path can't contain a NUL "
        "character; pass the path without it"
    )


async def test_download_of_a_name_too_long(client, tool_text, network, files_dir):
    name = "b" * 5000
    error = await _error(
        tool_text, client, "download_attachment", attachment_id=1, save_path=name
    )
    assert error == (
        f"Invalid input: {DOWNLOAD}: {name!r}: the path or a name in it is too "
        "long; pass a shorter path or file name"
    )


async def test_download_the_system_fails_to_write(
    client, tool_text, network, files_dir, monkeypatch
):
    def failing(source, destination):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(local_files.os, "replace", failing)
    error = await _error(
        tool_text, client, "download_attachment", attachment_id=1, save_path="x.txt"
    )
    assert error == f"Internal error: {DOWNLOAD}: 'x.txt': Input/output error"
    assert [p.name for p in files_dir.iterdir()] == []  # the temporary file went


@pytest.mark.parametrize("name", ["", "missing/"], ids=["existing", "missing"])
async def test_a_directory_outside_is_refused_whether_or_not_it_exists(
    client, tool_text, network, files_dir, tmp_path, name
):
    """A missing directory outside the allowed one isn't "Not found": that
    would tell the client which directories exist on the server (#460)."""
    save_path = f"{tmp_path}/{name}"
    error = await _error(
        tool_text, client, "download_attachment", attachment_id=1, save_path=save_path
    )
    assert error == (
        f"Access denied: {DOWNLOAD}: {save_path!r} is outside the allowed "
        "directory; pass a path inside it"
    )


async def test_a_missing_directory_inside_is_not_found(
    client, tool_text, network, files_dir
):
    error = await _error(
        tool_text, client, "download_attachment", attachment_id=1, save_path="new/"
    )
    assert error == (
        f"Not found: {DOWNLOAD}: no directory at 'new/'; pass an existing "
        "directory, or the path of a file in one"
    )


# --- #472: a symbolic link loop, a file named as a directory, the files
# directory's own errors -----------------------------------------------------


def _logged_levels(caplog):
    """The levels fastmcp logged the failed calls at."""
    return [
        r.levelname for r in caplog.records if "Error calling tool" in r.getMessage()
    ]


@pytest.mark.parametrize(
    ("tool", "arguments", "lead", "shown"),
    [
        (
            "upload_attachment",
            {"work_package_id": 7, "file_path": "loop"},
            UPLOAD,
            "loop",
        ),
        (
            "download_attachment",
            {"attachment_id": 1, "save_path": "loop/x.txt"},
            DOWNLOAD,
            str(Path("loop/x.txt")),  # as the system writes it
        ),
    ],
    ids=["upload", "download"],
)
async def test_a_symbolic_link_loop_says_how_to_fix_the_call(
    client, tool_text, network, files_dir, caplog, tool, arguments, lead, shown
):
    """Still "Internal error" (another category would be breaking), but with
    a hint, and not logged as a fault of the server (#472)."""
    import logging

    (files_dir / "loop").symlink_to(files_dir / "loop")
    caplog.set_level(logging.DEBUG, logger="fastmcp")
    error = await _error(tool_text, client, tool, **arguments)
    assert error == (
        f"Internal error: {lead}: {shown!r}: the path has a symbolic link loop; "
        "pass a path without one"
    )
    assert _logged_levels(caplog) == ["DEBUG"]
    assert client.uploads == []


async def test_another_internal_error_of_a_path_is_still_a_server_fault(
    client, tool_text, network, files_dir, caplog, monkeypatch
):
    import logging

    def failing(source, destination):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(local_files.os, "replace", failing)
    caplog.set_level(logging.DEBUG, logger="fastmcp")
    await _error(
        tool_text, client, "download_attachment", attachment_id=1, save_path="x.txt"
    )
    assert _logged_levels(caplog) == ["ERROR"]


async def test_a_file_named_as_a_directory_is_said_to_be_a_file(
    client, tool_text, network, files_dir
):
    """pathlib drops the trailing "/" of "afile/": the path names the file,
    so "no directory" says why (#472)."""
    (files_dir / "afile").write_bytes(b"kept")
    error = await _error(
        tool_text, client, "download_attachment", attachment_id=1, save_path="afile/"
    )
    assert error == (
        f"Not found: {DOWNLOAD}: no directory at 'afile/': it is a file; pass a "
        "directory, or the file's path without the trailing slash"
    )
    assert (files_dir / "afile").read_bytes() == b"kept"


async def test_an_unknown_files_directory_reads_like_the_tools_other_errors(
    client, tool_text, monkeypatch
):
    class _Context:
        lifespan_context: dict = {"clients": object()}

    monkeypatch.setattr(local_files, "get_context", lambda: _Context())
    error = await _error(
        tool_text, client, "download_attachment", attachment_id=1, save_path="x.txt"
    )
    assert error == (
        f"Internal error: {DOWNLOAD}: the server's OP_MCP_FILES_DIR is unknown, "
        "so no files can be read or written"
    )


# --- Windows' own error codes (#714) ----------------------------------------
# Windows reports a wrong path with other codes than macOS and Linux. These
# run everywhere, with the errors as Windows raises them; the tests above meet
# the real ones when the suite runs on Windows.


def _windows_error(kind: type[OSError], code: int, winerror: int) -> OSError:
    error = kind(code, "what Windows says")
    error.winerror = winerror  # type: ignore[attr-defined]
    return error


@pytest.mark.parametrize(
    ("path", "error", "access", "why"),
    [
        (
            "x" * 256,
            _windows_error(OSError, errno.EINVAL, 123),
            "write",
            "the path or a name in it is too long; pass a shorter path or file name",
        ),
        (
            "x",
            _windows_error(OSError, errno.ENOENT, 206),
            "write",
            "the path or a name in it is too long; pass a shorter path or file name",
        ),
        (
            "a?b",
            _windows_error(OSError, errno.EINVAL, 123),
            "read",
            "Windows can't store this name; pass one without control "
            'characters or any of < > : " | ? *',
        ),
        (
            "report?.pdf",
            _windows_error(OSError, errno.EINVAL, 123),
            "write",
            "Windows can't store this name; pass a save_path that ends with "
            "another file name, without control characters or any of "
            '< > : " | ? *',
        ),
        (
            "a?b/x.txt",
            OSError(errno.EINVAL, "Invalid argument"),  # tempfile: no winerror
            "write",
            "Windows can't store this name; pass one without control "
            'characters or any of < > : " | ? *',
        ),
        (
            "afile/x",
            _windows_error(FileNotFoundError, errno.ENOENT, 3),
            "read",
            "a part of the path before the file name is a file, not a "
            "directory; pass a path in an existing directory",
        ),
        (
            "adir",
            _windows_error(PermissionError, errno.EACCES, 5),
            "write",
            "the path is a directory; pass the path of a file",
        ),
    ],
    ids=[
        "name-too-long",
        "path-too-long",
        "invalid-name",
        "invalid-attachment-name",
        "invalid-folder-name",
        "below-a-file",
        "directory",
    ],
)
def test_a_wrong_path_reads_the_same_on_windows(
    tmp_path, monkeypatch, path, error, access, why
):
    monkeypatch.setattr(local_files, "_WINDOWS", True)
    (tmp_path / "afile").write_bytes(b"x")
    (tmp_path / "adir").mkdir()
    failure = local_files._os_failure(error, tmp_path / path, access)
    assert isinstance(failure, InvalidArgument)
    assert str(failure) == f"{str(tmp_path / path)!r}: {why}"


def test_a_link_loop_on_windows_says_how_to_fix_the_call(tmp_path, monkeypatch):
    """Opening a file below the loop reads only "Invalid argument"; asking for
    the link itself says what is wrong."""
    monkeypatch.setattr(local_files, "_WINDOWS", True)
    stat_of = Path.stat

    def stat(self, **kwargs):
        if "loop" in self.parts:
            raise _windows_error(OSError, errno.EINVAL, 1921)
        return stat_of(self, **kwargs)

    monkeypatch.setattr(Path, "stat", stat)
    error = OSError(errno.EINVAL, "Invalid argument")
    failure = local_files._os_failure(error, tmp_path / "loop" / "x.txt", "write")
    assert isinstance(failure, local_files.PathLoop)


@pytest.mark.parametrize(
    ("error", "access", "kind"),
    [
        (_windows_error(FileNotFoundError, errno.ENOENT, 2), "read", "MissingPath"),
        (_windows_error(PermissionError, errno.EACCES, 5), "write", "RefusedPath"),
        (_windows_error(OSError, errno.EIO, 1117), "write", "FileSystemFault"),
    ],
    ids=["missing", "no-permission", "disk-error"],
)
def test_windows_other_errors_keep_their_category(
    tmp_path, monkeypatch, error, access, kind
):
    monkeypatch.setattr(local_files, "_WINDOWS", True)
    failure = local_files._os_failure(error, tmp_path / "x", access)
    assert type(failure) is getattr(local_files, kind)


@pytest.mark.skipif(os.name != "nt", reason="needs Windows' own errors")
@pytest.mark.parametrize(
    ("save_path", "attachment"),
    [("a?b/x.txt", "x.txt"), ("a|b.txt", "x.txt"), (".", "Shot 12:30.png")],
    ids=["folder", "file", "attachment-with-a-time"],
)
def test_a_name_windows_cant_store_on_windows(tmp_path, save_path, attachment):
    with pytest.raises(InvalidArgument, match="Windows can't store this name"):
        path = local_files.target(str(tmp_path / save_path), attachment)
        local_files.write_new(path, b"x")
    assert list(tmp_path.iterdir()) == []


def test_a_lone_surrogate_is_refused_on_windows_too(tmp_path, monkeypatch):
    """Windows' file name encoding lets it through."""
    monkeypatch.setattr(local_files, "_WINDOWS", True)
    monkeypatch.setattr(local_files.os, "fsencode", lambda name: b"")
    with pytest.raises(InvalidArgument, match="pass the path as valid Unicode"):
        local_files.resolve(str(tmp_path / "a\ud800b"))


# --- Names that leave their directory on Windows ------------------------------


@pytest.mark.parametrize(
    "name", ["C:.env", "C:x.txt", "C:", "C:..", "C:\\x", "..\\x", ".."]
)
def test_a_name_that_leaves_the_directory_is_refused(name):
    with pytest.raises(local_files.RefusedPath, match="not a plain file name"):
        local_files.file_in(PureWindowsPath(r"D:\files\x"), name)


def test_a_plain_name_stays_in_the_directory():
    directory = PureWindowsPath(r"D:\files")
    assert local_files.file_in(directory, "a.txt") == directory / "a.txt"


def test_every_download_goes_through_that_check(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(local_files, "file_in", lambda *given: seen.append(given))
    local_files.target(str(tmp_path), "a.txt")
    local_files.target(str(tmp_path / "b.txt"), "a.txt")
    assert seen == [(tmp_path.resolve(), "a.txt"), (tmp_path.resolve(), "b.txt")]


# "Z:" stands for another drive than the test's own when Windows runs these.
@pytest.mark.parametrize(
    "save_path", ["Z:.env", "Z:", "Z:..", "Z:x/f", "sub/Z:x/f", "f.txt:stream"]
)
@pytest.mark.parametrize("confined", [True, False])
async def test_a_colon_in_save_path_is_refused_on_windows(
    client, tool_text, monkeypatch, tmp_path, save_path, confined
):
    monkeypatch.setattr(local_files, "_WINDOWS", True)
    if confined:
        monkeypatch.setenv(local_files.FILES_DIR_ENV, str(tmp_path))
    else:
        monkeypatch.delenv(local_files.FILES_DIR_ENV, raising=False)
    if os.name != "nt":  # the folders are there: only the names are wrong
        (tmp_path / "Z:x").mkdir()
        (tmp_path / "sub" / "Z:x").mkdir(parents=True)
    before = sorted(tmp_path.rglob("*"))
    given = f"{tmp_path}/{save_path}"
    refusal = r"^Invalid input: .*Windows can't store this name; pass one"
    if confined and "Z:" in save_path:  # as before: it led out of the directory
        refusal = r"^Access denied: .* is outside "
    with pytest.raises(ToolError, match=refusal):
        await tool_text("download_attachment", client, attachment_id=1, save_path=given)
    assert sorted(tmp_path.rglob("*")) == before


@pytest.mark.parametrize("name", ["Z:.env", "x/Z:.env", "x\\Z:.env", "a:b.txt"])
async def test_an_attachments_name_with_a_colon_is_refused_on_windows(
    tool_text, monkeypatch, tmp_path, name
):
    monkeypatch.setattr(local_files, "_WINDOWS", True)
    monkeypatch.delenv(local_files.FILES_DIR_ENV, raising=False)
    fake = _Client(file_name=name)
    with pytest.raises(ToolError, match="pass a save_path that ends with another"):
        await tool_text(
            "download_attachment", fake, attachment_id=1, save_path=str(tmp_path)
        )
    assert list(tmp_path.iterdir()) == []
    # As the message says: another name, and it works.
    given = str(tmp_path / "ok.txt")
    await tool_text("download_attachment", fake, attachment_id=1, save_path=given)
    assert os.listdir(tmp_path) == ["ok.txt"]


async def test_a_colon_is_an_ordinary_character_elsewhere(
    tool_text, monkeypatch, tmp_path
):
    posix_only("colons in file names")
    monkeypatch.delenv(local_files.FILES_DIR_ENV, raising=False)
    (tmp_path / "b.txt").write_text("keep", encoding="utf-8")
    fake = _Client(file_name="a:b.txt")
    await tool_text(
        "download_attachment", fake, attachment_id=1, save_path=str(tmp_path)
    )
    given = str(tmp_path / "x:y.txt")
    await tool_text("download_attachment", fake, attachment_id=1, save_path=given)
    assert sorted(os.listdir(tmp_path)) == ["a:b.txt", "b.txt", "x:y.txt"]
    assert (tmp_path / "b.txt").read_text(encoding="utf-8") == "keep"


@pytest.mark.parametrize(
    ("path", "elsewhere"),
    [
        (r"\\host\share\x", True),
        ("//host/share/x", True),
        (r"\\host", True),
        (r"\\?\UNC\host\share\x", True),
        (r"\\.\UNC\host\share\x", True),
        (r"\\files\op\x", False),  # the allowed directory's own share
        (r"\\FILES\op\x", False),
        (r"\\?\D:\x", False),
        (r"D:\x", False),
        ("D:x", False),
        ("x", False),
    ],
)
def test_a_path_on_another_computer_is_known_by_its_text(path, elsewhere):
    base = PureWindowsPath(r"\\files\op\in")
    assert local_files._on_another_computer(PureWindowsPath(path), base) is elsewhere


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("download_attachment", {"attachment_id": 1, "save_path": "x"}),
        ("upload_attachment", {"work_package_id": 7, "file_path": "x"}),
    ],
)
async def test_a_path_on_another_computer_is_refused_before_it_is_opened(
    client, tool_text, network, files_dir, monkeypatch, tool, arguments
):
    monkeypatch.setattr(local_files, "_WINDOWS", True)
    monkeypatch.setattr(
        local_files, "_on_another_computer", lambda path, *allowed: True
    )
    resolved = []
    real = Path.resolve
    monkeypatch.setattr(
        Path, "resolve", lambda self, *a: resolved.append(self) or real(self, *a)
    )
    with pytest.raises(ToolError, match=r"^Access denied: .*outside the allowed"):
        await tool_text(tool, client, **arguments)
    assert [p for p in resolved if p.name == "x"] == []


def test_a_share_is_allowed_by_its_configured_name_too():
    """A DFS name, say, resolves to the share of another computer."""
    known = PureWindowsPath(r"\\real\share\in"), PureWindowsPath(r"\\corp\dfs\in")
    for path in (r"\\corp\dfs\in\x", r"\\real\share\in\x"):
        assert not local_files._on_another_computer(PureWindowsPath(path), *known)
    other = PureWindowsPath(r"\\corp\other\x")
    assert local_files._on_another_computer(other, *known)


async def test_the_configured_directory_is_one_of_the_allowed(
    client, tool_text, files_dir, monkeypatch
):
    seen = []
    monkeypatch.setattr(local_files, "_WINDOWS", True)
    monkeypatch.setattr(
        local_files,
        "_on_another_computer",
        lambda path, *allowed: seen.extend(allowed) or False,
    )
    await tool_text("download_attachment", client, attachment_id=1, save_path="x")
    assert seen == [files_dir.resolve(), Path(os.environ[local_files.FILES_DIR_ENV])]
