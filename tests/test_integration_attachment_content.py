"""Attachments sent and fetched by their content, against a real OpenProject
(#297): what a client on another computer than the server uses.

Locked in on every supported major: a binary file at op-mcp's cap and a text
file come back byte for byte, an empty file is accepted, OpenProject's own
limit is above op-mcp's, and a file above the cap is refused with the cap in
the error, on the way in and on the way out. The calls are handled as if they
came in over HTTP, on a server without OP_MCP_FILES_DIR.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_attachment_content.py -m integration -v
"""

import base64

import pytest
from fastmcp.exceptions import ToolError
from fastmcp.server.http import _current_http_request
from starlette.requests import Request

from openproject_mcp import local_files
from openproject_mcp.tools.attachments import MAX_CONTENT_BYTES

pytestmark = pytest.mark.integration


@pytest.fixture
def over_http(monkeypatch):
    monkeypatch.delenv(local_files.FILES_DIR_ENV, raising=False)
    token = _current_http_request.set(Request({"type": "http", "headers": []}))
    yield
    _current_http_request.reset(token)


@pytest.fixture
def call(openproject_target, call_tool, over_http):
    """call(tool, **arguments) -> structured content; an error raises."""

    async def run(name: str, /, **arguments):
        result = await call_tool(name, arguments, openproject_target.client)
        if result.is_error:
            raise ToolError(result.content[0].text)
        return result.structured_content

    return run


@pytest.fixture
async def work_package(openproject_target) -> int:
    created = await openproject_target.client.create_work_package(
        {
            "project": openproject_target.project_id,
            "type": openproject_target.type_id,
            "subject": "Attachment content",
        }
    )
    return created["id"]


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("all-bytes.bin", bytes(range(256)) * (MAX_CONTENT_BYTES // 256)),
        ("empty.bin", b""),
    ],
    ids=["at the cap", "empty"],
)
async def test_a_binary_file_there_and_back(call, work_package, name, content):
    encoded = base64.b64encode(content).decode()
    uploaded = await call(
        "upload_attachment",
        work_package_id=work_package,
        file_name=name,
        content_base64=encoded,
        description="Sent by content",
    )
    assert uploaded["file_name"] == name
    assert uploaded["size_bytes"] == len(content)
    assert uploaded["description"] == "Sent by content"
    fetched = await call(
        "download_attachment", attachment_id=uploaded["id"], as_base64=True
    )
    assert fetched["content_base64"] == encoded
    assert fetched["file_name"] == name
    assert fetched["size_bytes"] == len(content)


async def test_a_text_file_there_and_back(call, work_package):
    text = "# Report\r\n\r\nCafé ✓\n"
    uploaded = await call(
        "upload_attachment",
        work_package_id=work_package,
        file_name="report.md",
        content_text=text,
    )
    as_text = await call("download_attachment", attachment_id=uploaded["id"])
    assert as_text["text"] == text
    fetched = await call(
        "download_attachment", attachment_id=uploaded["id"], as_base64=True
    )
    assert base64.b64decode(fetched["content_base64"]) == text.encode()


async def test_above_the_cap_both_ways(openproject_target, call, work_package):
    content = b"\xff" * (MAX_CONTENT_BYTES + 1)
    with pytest.raises(ToolError, match=r"^Invalid input: .*at most 16 KiB"):
        await call(
            "upload_attachment",
            work_package_id=work_package,
            file_name="large.bin",
            content_base64=base64.b64encode(content).decode(),
        )
    client = openproject_target.client
    listed = await client.list_work_package_attachments(work_package)
    assert listed["total"] == 0  # refused before OpenProject was asked

    # Put there another way, it can't be fetched in the answer either.
    large = await client.upload_attachment(work_package, content, "large.bin")
    with pytest.raises(ToolError, match=r"^Invalid input: .*at most 16 KiB"):
        await call("download_attachment", attachment_id=large["id"], as_base64=True)


async def test_openprojects_own_limit_is_above_op_mcps(openproject_target):
    configuration = await openproject_target.client._request("GET", "/configuration")
    assert configuration["maximumAttachmentFileSize"] >= MAX_CONTENT_BYTES
