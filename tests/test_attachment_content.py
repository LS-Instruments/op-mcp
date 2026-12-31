"""Attachments whose content travels in the call or the answer (#297).

A client on another computer than the server can't use the server's paths:
upload_attachment takes the content as text or as base64, and
download_attachment returns it as base64, up to MAX_CONTENT_BYTES. These
tests cover both directions, the cap on each side, the strict base64, and
that the server's files are never touched. Network-free; the same calls
against a real OpenProject are in tests/test_integration_attachment_content.py,
and over real stdio and HTTP in tests/test_wire_errors.py.
"""

import base64

import pytest
from fastmcp.exceptions import ToolError
from fastmcp.server.http import _current_http_request
from starlette.requests import Request

from openproject_mcp import local_files
from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.tools import attachments
from openproject_mcp.tools.attachments import MAX_CONTENT_BYTES

BINARY = bytes(range(256))  # not UTF-8, and its base64 holds "+" and "/"
CAP = f"16 KiB ({MAX_CONTENT_BYTES} bytes)"
UPLOAD = "Invalid input: Failed to upload attachment: "
DOWNLOAD = "Invalid input: Failed to download attachment: "


def b64(content: bytes) -> str:
    return base64.b64encode(content).decode("ascii")


class _Client:
    """An OpenProject client that keeps the uploads and serves one file.
    ``stated`` is the size its metadata gives, by default the real one."""

    def __init__(self, content=b"", name="a.bin", stated=None, error=None):
        self.content, self.name, self.error = content, name, error
        self.stated = len(content) if stated is None else stated
        self.uploads, self.downloads = [], 0

    async def get_attachment(self, attachment_id):
        return {"id": attachment_id, "fileName": self.name, "fileSize": self.stated}

    async def download_attachment(self, attachment_id):
        self.downloads += 1
        return {
            "content": self.content,
            "file_name": self.name,
            "content_type": "application/octet-stream",
        }

    async def upload_attachment(self, **kwargs):
        if self.error:
            raise self.error
        self.uploads.append(kwargs)
        return {
            "id": 11,
            "fileName": kwargs["file_name"],
            "fileSize": len(kwargs["file_content"]),
            "contentType": "application/octet-stream",
            "description": {"format": "plain", "raw": "", "html": ""},
            "createdAt": "2026-12-02T10:20:30.456Z",
            "status": "uploaded",
            "_links": {"author": {"href": "/api/v3/users/3", "title": "Ada Lovelace"}},
        }

    async def upload_wiki_page_attachment(self, wiki_page_id, **kwargs):
        return await self.upload_attachment(wiki_page_id=wiki_page_id, **kwargs)


@pytest.fixture(autouse=True)
def over_http_without_files(monkeypatch):
    """Every call here comes in over HTTP, on a server without
    OP_MCP_FILES_DIR, and any use of the server's files fails the test."""
    monkeypatch.delenv(local_files.FILES_DIR_ENV, raising=False)

    def touched(*args, **kwargs):
        raise AssertionError("the content-based way touched the server's files")

    for name in ("resolve", "read", "target", "write_new"):
        monkeypatch.setattr(local_files, name, touched)
    token = _current_http_request.set(Request({"type": "http", "headers": []}))
    yield
    _current_http_request.reset(token)


async def _refused(tool_text, tool, client, **arguments) -> str:
    with pytest.raises(ToolError) as caught:
        await tool_text(tool, client, **arguments)
    return str(caught.value)


# --- upload ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "content"),
    [
        ({"content_text": "# Café ✓\r\n"}, "# Café ✓\r\n".encode()),
        ({"content_text": ""}, b""),
        ({"content_text": "x" * MAX_CONTENT_BYTES}, b"x" * MAX_CONTENT_BYTES),
        ({"content_base64": b64(BINARY)}, BINARY),
        ({"content_base64": ""}, b""),
        (
            {"content_base64": b64(b"\xff" * MAX_CONTENT_BYTES)},
            b"\xff" * MAX_CONTENT_BYTES,
        ),
    ],
    ids=["text", "no text", "text cap", "base64", "no base64", "base64 cap"],
)
@pytest.mark.parametrize("on", ["work_package_id", "wiki_page_id"])
async def test_the_content_sent_is_the_file_uploaded(tool_text, given, content, on):
    client = _Client()
    text = await tool_text(
        "upload_attachment", client, file_name="report.md", **{on: 7}, **given
    )
    assert f"**Size**: {len(content)} bytes" in text
    assert client.uploads == [
        {
            on: 7,
            "file_content": content,
            "file_name": "report.md",
            "description": None,
            "content_type": "text/markdown",
        }
    ]


TOO_LARGE_ADVICE = (
    f", and a file sent in the call can be at most {CAP}; pass file_path for a "
    "file on the machine the server runs on, or attach it in OpenProject"
)


@pytest.mark.parametrize(
    ("given", "holds"),
    [
        (
            {"content_text": "x" * (MAX_CONTENT_BYTES + 1)},
            f"content_text holds {MAX_CONTENT_BYTES + 1} characters",
        ),
        # Few enough characters, too many bytes.
        (
            {"content_text": "é" * (MAX_CONTENT_BYTES // 2 + 1)},
            f"content_text holds {MAX_CONTENT_BYTES + 2} bytes",
        ),
        # As long as the cap's own base64: only decoding tells.
        (
            {"content_base64": b64(b"x" * (MAX_CONTENT_BYTES + 1))},
            f"content_base64 holds {MAX_CONTENT_BYTES + 1} bytes",
        ),
        (
            {"content_base64": b64(b"x" * 300_000)},
            "content_base64 holds about 300000 bytes",
        ),
    ],
)
async def test_content_above_the_cap_is_refused(tool_text, given, holds):
    client = _Client()
    error = await _refused(
        tool_text,
        "upload_attachment",
        client,
        work_package_id=7,
        file_name="a.txt",
        **given,
    )
    assert error == UPLOAD + holds + TOO_LARGE_ADVICE
    assert client.uploads == []


async def test_the_size_is_checked_before_decoding(tool_text, monkeypatch):
    def decoded(*args, **kwargs):
        raise AssertionError("decoded")

    monkeypatch.setattr(attachments.base64, "b64decode", decoded)
    error = await _refused(
        tool_text,
        "upload_attachment",
        _Client(),
        work_package_id=7,
        file_name="a.bin",
        content_base64="!" * 1_000_000,
    )
    assert "content_base64 holds about 750000 bytes" in error


@pytest.mark.parametrize(
    "encoded",
    [
        "c2VjcmV0",  # the control: valid
        "data:text/plain;base64,c2VjcmV0",
        "-_-_",  # the URL-safe alphabet
        "c2VjcmV",  # a character lost
        "c2VjcmU",  # no padding
        "c2VjcmU==",  # too much padding
        "c2VjcmV=",  # bits left over that a decoder would drop
        "=c2VjcmU",
        "c2VjcmU=c2Vj",
        "c2Vjcmé0",
        "====",
    ],
)
async def test_only_strict_base64_is_accepted(tool_text, encoded):
    client = _Client()
    call = {"work_package_id": 7, "file_name": "a.bin", "content_base64": encoded}
    if encoded == "c2VjcmV0":
        await tool_text("upload_attachment", client, **call)
        assert client.uploads[0]["file_content"] == b"secret"
        return
    error = await _refused(tool_text, "upload_attachment", client, **call)
    # The whole message: it never quotes the content.
    assert error == (
        UPLOAD + "content_base64 is not valid base64; encode the whole file with "
        "the standard alphabet (+ and /) and its padding (=), without a data: prefix"
    )
    assert client.uploads == []


def _wrapped(content: bytes) -> str:
    """base64 as the base64 command wraps it: 76 characters a line."""
    return base64.encodebytes(content).decode("ascii")


@pytest.mark.parametrize(
    ("encoded", "says"),
    [
        ("c2Vj cmV0", "contains line breaks or spaces"),
        ("c2VjcmV0\n", "contains line breaks or spaces"),
        ("c2Vj\r\ncmV0", "contains line breaks or spaces"),
        # The line breaks take these past the length of the cap's base64, but
        # the file isn't too large.
        (_wrapped(b"x" * MAX_CONTENT_BYTES), "contains line breaks or spaces"),
        ("data:a/b;base64," + b64(b"x" * MAX_CONTENT_BYTES), "is not valid base64"),
        ("data:" + "x" * 100_000 + ",QUJD", "is not valid base64"),
        # This one is, whatever its line breaks.
        (_wrapped(b"x" * 30_000), "holds about 30000 bytes"),
    ],
    ids=[
        "space",
        "end",
        "CRLF",
        "wrapped, at the cap",
        "prefix, at the cap",
        "long prefix",
        "large",
    ],
)
async def test_line_breaks_are_named_not_counted(tool_text, encoded, says):
    client = _Client()
    error = await _refused(
        tool_text,
        "upload_attachment",
        client,
        work_package_id=7,
        file_name="a.bin",
        content_base64=encoded,
    )
    assert error.startswith(UPLOAD + f"content_base64 {says}")
    assert client.uploads == []


@pytest.mark.parametrize(
    "given",
    [
        {},
        {"file_path": "/etc/passwd", "content_text": "x"},
        {"file_path": "/etc/passwd", "content_base64": "eA=="},
        {"content_text": "x", "content_base64": "eA=="},
        {"file_path": "/etc/passwd", "content_text": "x", "content_base64": "eA=="},
    ],
)
async def test_exactly_one_source_is_needed(tool_text, given):
    client = _Client()
    error = await _refused(
        tool_text,
        "upload_attachment",
        client,
        work_package_id=7,
        file_name="a.txt",
        **given,
    )
    assert error == (
        UPLOAD + "pass exactly one of file_path (a file on the machine the server "
        "runs on), content_text and content_base64 (the file's content)"
    )
    assert client.uploads == []


@pytest.mark.parametrize("name", [{}, {"file_name": ""}])
@pytest.mark.parametrize("given", [{"content_text": "x"}, {"content_base64": "eA=="}])
async def test_content_needs_a_file_name(tool_text, name, given):
    error = await _refused(
        tool_text, "upload_attachment", _Client(), work_package_id=7, **name, **given
    )
    assert error == (
        UPLOAD + "file_name is required with content_text and content_base64: pass "
        "the name to store the file under, such as 'report.md'"
    )


async def test_the_file_name_is_only_openprojects(tool_text):
    """A name that reads as a path goes to OpenProject as it is: nothing on
    the server is looked up under it."""
    client = _Client()
    await tool_text(
        "upload_attachment",
        client,
        work_package_id=7,
        file_name="../../etc/passwd",
        content_text="x",
    )
    assert client.uploads[0]["file_name"] == "../../etc/passwd"


async def test_a_file_name_an_upload_cant_send_is_refused(tool_text):
    error = await _refused(
        tool_text,
        "upload_attachment",
        _Client(),
        work_package_id=7,
        file_name="a\nb.txt",
        content_text="x",
    )
    assert "contains a control character" in error


async def test_text_that_isnt_unicode_is_refused():
    with pytest.raises(ToolError, match=r"^Invalid input: .*not valid Unicode"):
        await attachments.upload_attachment(
            work_package_id=7,
            file_name="a.txt",
            content_text="\ud800",
            client=_Client(),
        )


async def test_openprojects_own_lower_limit_is_passed_on(tool_text):
    refusal = OpenProjectAPIError(422, "File is too large (maximum size is 10 KB).")
    error = await _refused(
        tool_text,
        "upload_attachment",
        _Client(error=refusal),
        work_package_id=7,
        file_name="a.txt",
        content_text="x" * 12_000,
    )
    assert error.startswith("Invalid input: Failed to upload attachment: ")
    assert "maximum size is 10 KB" in error


# --- download ----------------------------------------------------------------


@pytest.mark.parametrize(
    "content",
    [BINARY, b"plain text", b"", b"\xff" * MAX_CONTENT_BYTES],
    ids=["binary", "text", "empty", "cap"],
)
async def test_a_file_is_returned_whole_as_base64(call_tool, content):
    client = _Client(content)
    result = await call_tool(
        "download_attachment",
        {"attachment_id": 3, "as_base64": True, "max_inline_chars": 1},
        client,
    )
    assert result.structured_content == {
        "id": 3,
        "file_name": "a.bin",
        "content_type": "application/octet-stream",
        "size_bytes": len(content),
        "saved_to": None,
        "text": None,
        "truncated": False,
        "content_base64": b64(content),
    }
    assert result.content[0].text == (
        f"✅ **a.bin** (ID: 3, application/octet-stream, {len(content)} bytes, "
        f"the whole file, as base64):\n\n{b64(content)}"
    )
    assert base64.b64decode(result.structured_content["content_base64"]) == content


@pytest.mark.parametrize(
    ("stated", "downloads"),
    [(MAX_CONTENT_BYTES + 1, 0), (1, 1)],
    ids=["not downloaded", "metadata too small"],
)
async def test_a_file_above_the_cap_is_refused(tool_text, stated, downloads):
    client = _Client(b"x" * (MAX_CONTENT_BYTES + 1), stated=stated)
    error = await _refused(
        tool_text, "download_attachment", client, attachment_id=3, as_base64=True
    )
    assert error == (
        DOWNLOAD
        + f"'a.bin' is {MAX_CONTENT_BYTES + 1} bytes, and as_base64 returns at most {CAP}; "
        "pass save_path to save it on the machine the server runs on, or open it "
        "in OpenProject"
    )
    assert client.downloads == downloads


async def test_a_path_and_base64_exclude_each_other(tool_text):
    client = _Client(b"x")
    error = await _refused(
        tool_text,
        "download_attachment",
        client,
        attachment_id=3,
        save_path="/tmp/a.bin",
        as_base64=True,
    )
    assert error == (
        DOWNLOAD + "pass save_path or as_base64, not both: the file is saved on "
        "the server's machine or returned in the answer"
    )
    assert client.downloads == 0


@pytest.mark.parametrize(
    ("size", "advice"),
    [
        (
            MAX_CONTENT_BYTES,
            "to save it to disk, or as_base64=true to get it in the answer as base64",
        ),
        (
            MAX_CONTENT_BYTES + 1,
            f"to save it to disk, as it is larger than the {CAP} that as_base64 "
            "can return",
        ),
    ],
)
async def test_binary_content_still_fails_without_as_base64(tool_text, size, advice):
    """The answer of 2.2 stays an error (docs/versioning.md); it names the new
    way only where that works."""
    error = await _refused(
        tool_text, "download_attachment", _Client(b"\xff" * size), attachment_id=3
    )
    assert error == (
        DOWNLOAD + f"'a.bin' (application/octet-stream, {size} bytes) is binary; "
        f"pass save_path {advice}"
    )


# --- what the tools say --------------------------------------------------------


async def test_the_descriptions_state_the_cap(mcp_session):
    """The docstrings can't use the constant, so check them against it."""
    async with mcp_session(_Client()) as session:
        tools = {tool.name: tool for tool in await session.list_tools()}
    assert MAX_CONTENT_BYTES == 16 * 1024
    for name, parameters in (
        ("upload_attachment", ("content_text", "content_base64")),
        ("download_attachment", ("as_base64",)),
    ):
        tool = tools[name]
        assert "16 KiB" in " ".join(tool.description.split())
        for parameter in parameters:
            assert CAP in tool.input_schema["properties"][parameter]["description"]
