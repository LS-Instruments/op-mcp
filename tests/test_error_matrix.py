"""Every failure category, as an MCP client receives it (#139, #262, #274).

One call per category through an in-memory MCP session: the error result
(``isError``), the category that starts its first line, the level fastmcp logs
it at (only an internal error is a fault of the server, logged at ERROR), and
the same text whether or not the server masks error details. Also the
failures that happen before a tool runs: an unknown tool, arguments the
schema rejects.

"Invalid input" means the request itself is wrong (#275): arguments the
schema rejects, a value op-mcp checked, or a request OpenProject refused
(400/422). Any other ValueError, and a pydantic error from building a
result, is op-mcp's fault: "Internal error", logged as one.
"""

import logging

import pytest

from openproject_mcp import tool_errors as te
from openproject_mcp.api.errors import (
    FeatureUnavailable,
    OpenProjectAPIError,
    TransportError,
)
from openproject_mcp.arguments import InvalidArgument
from openproject_mcp.results import Ref


def _transport_error_from_timeout() -> TransportError:
    """As api/transport.py raises it: a TransportError whose cause is the
    TimeoutError (or aiohttp error) underneath."""
    try:
        try:
            raise TimeoutError()
        except TimeoutError as timeout:
            raise TransportError("Network error: TimeoutError") from timeout
    except TransportError as error:
        return error


def _model_build_error() -> Exception:
    """The pydantic ValidationError a result model raises when it can't hold
    what OpenProject sent (ADR 0003)."""
    try:
        Ref(id="not a number", name=None)
    except Exception as error:
        return error
    raise AssertionError("Ref accepted a non-integer ID")


class _Failing:
    """An OpenProject client whose get_work_package raises ``error``."""

    def __init__(self, error: BaseException):
        self.error = error

    async def aclose(self) -> None:
        pass

    async def get_work_package(self, *args, **kwargs):
        raise self.error


CASES = [
    (OpenProjectAPIError(422, "Subject can't be blank."), te.INVALID_INPUT),
    (OpenProjectAPIError(400, "Bad filter."), te.INVALID_INPUT),
    (InvalidArgument("sort_by must be one of due_date, ..."), te.INVALID_INPUT),
    (
        OpenProjectAPIError(404, "The requested resource could not be found."),
        te.NOT_FOUND,
    ),
    (OpenProjectAPIError(403, "You are not authorized."), te.ACCESS_DENIED),
    (OpenProjectAPIError(409, "Outdated lock version."), te.CONFLICT),
    (FeatureUnavailable("sprints need OpenProject 17.3 or later"), te.UNAVAILABLE),
    (TransportError("Network error: connection refused"), te.CONNECTION_FAILED),
    (_transport_error_from_timeout(), te.CONNECTION_FAILED),
    (OpenProjectAPIError(500, "Internal server error."), te.SERVER_ERROR),
    (OpenProjectAPIError(418, "I'm a teapot."), te.OPENPROJECT_ERROR),
    (KeyError("a bug"), te.INTERNAL_ERROR),
    # Not the caller's fault, so not "Invalid input" (#275).
    (ValueError("Unexpected API link: urn:x"), te.INTERNAL_ERROR),
    (_model_build_error(), te.INTERNAL_ERROR),
]


@pytest.fixture
def fastmcp_records():
    """The records fastmcp logs, at every level."""
    records: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = records.append
    logger = logging.getLogger("fastmcp")
    old_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    yield records
    logger.removeHandler(handler)
    logger.setLevel(old_level)


def _faults(records: list[logging.LogRecord]) -> list[logging.LogRecord]:
    return [r for r in records if r.levelno >= logging.ERROR]


def test_every_category_is_covered():
    assert {category for _, category in CASES} == set(te.CATEGORIES)


@pytest.mark.parametrize("mask_error_details", [False, True])
@pytest.mark.parametrize(
    ("error", "category"), CASES, ids=[f"{c}-{type(e).__name__}" for e, c in CASES]
)
async def test_each_category_reaches_the_client(
    call_tool, fastmcp_records, error, category, mask_error_details
):
    result = await call_tool(
        "get_work_package",
        {"work_package_id": 42},
        _Failing(error),
        mask_error_details=mask_error_details,
    )
    assert result.is_error
    text = result.content[0].text
    assert text.startswith(f"{category}: Failed to get work package #42: "), text
    calls = [r for r in fastmcp_records if "Error calling tool" in r.getMessage()]
    expected = "ERROR" if category == te.INTERNAL_ERROR else "DEBUG"
    assert [r.levelname for r in calls] == [expected]
    assert all(not r.exc_info for r in calls)
    assert len(_faults(fastmcp_records)) == (category == te.INTERNAL_ERROR)


async def test_a_timeout_is_a_connection_failure(call_tool, fastmcp_records):
    """The category comes from the error the tool raised, not from the deepest
    cause: a TransportError raised from a TimeoutError is "Connection failed",
    not "Internal error", and not logged as a fault (#274)."""
    result = await call_tool(
        "get_work_package",
        {"work_package_id": 7},
        _Failing(_transport_error_from_timeout()),
    )
    assert result.is_error
    assert result.content[0].text.startswith("Connection failed: "), result.content
    assert _faults(fastmcp_records) == []


@pytest.mark.parametrize("mask_error_details", [False, True])
async def test_an_unknown_tool_is_an_error_result(
    call_tool, fastmcp_records, mask_error_details
):
    """Pinned as fastmcp answers it: an error result (``isError``), not a
    JSON-RPC error. The MCP specification lists an unknown tool among the
    protocol errors (JSON-RPC -32602), not the tool execution errors; the
    maintainers chose to keep fastmcp's answer (#276). Turning it into a
    protocol error would change what clients receive (docs/versioning.md)."""
    result = await call_tool("no_such_tool", mask_error_details=mask_error_details)
    assert result.is_error
    assert result.content[0].text == "Unknown tool: 'no_such_tool'"
    assert _faults(fastmcp_records) == []


@pytest.mark.parametrize("mask_error_details", [False, True])
async def test_arguments_the_schema_rejects_are_invalid_input(
    call_tool, fastmcp_records, mask_error_details
):
    result = await call_tool(
        "get_work_package",
        {"work_package_id": "x"},
        mask_error_details=mask_error_details,
    )
    assert result.is_error
    assert result.content[0].text.startswith("Invalid input: work_package_id: ")
    assert _faults(fastmcp_records) == []


class _Attachments:
    """An OpenProject client with an attachment to download; any other use
    (an upload) fails the call with an internal error."""

    async def aclose(self) -> None:
        pass

    async def download_attachment(self, attachment_id):
        return {"content": b"x", "file_name": "a.bin", "content_type": "x/y"}


@pytest.fixture
def no_files_dir(monkeypatch):
    """Local paths unrestricted, as over stdio without OP_MCP_FILES_DIR."""
    monkeypatch.delenv("OP_MCP_FILES_DIR", raising=False)


@pytest.mark.parametrize("mask_error_details", [False, True])
@pytest.mark.parametrize(
    ("name", "arguments", "expected"),
    [
        (
            "list_work_packages",
            {"percentage_done_min": 80, "percentage_done_max": 20},
            "Failed to list work packages: percentage_done_min cannot be greater "
            "than percentage_done_max",
        ),
        (
            "upload_attachment",
            {"work_package_id": 1, "file_path": "/tmp/a\x00b"},
            "Failed to upload attachment: '/tmp/a\\x00b': a path can't contain a "
            "NUL character; pass the path without it",
        ),
        (
            "download_attachment",
            {"attachment_id": 1, "save_path": "/tmp/a\x00b"},
            "Failed to download attachment: '/tmp/a\\x00b': a path can't contain "
            "a NUL character; pass the path without it",
        ),
        (
            # A lone surrogate passes the schema of an unconstrained str.
            "download_attachment",
            {"attachment_id": 1, "save_path": "/tmp/a\ud800b"},
            "Failed to download attachment: '/tmp/a\\ud800b': the path can't be "
            "encoded as a file name (surrogates not allowed); pass the path as "
            "valid Unicode",
        ),
        (
            "get_project",
            {"project_id": "1" * 5000},
            "Failed to get project: invalid project ID: 11111111111111111111... "
            "has 5000 digits; pass a project's ID or identifier (see list_projects)",
        ),
        (
            "get_project",
            {"project_id": "a\ud800b"},
            "Failed to get project: invalid project ID or identifier: "
            "'a\\ud800b'; pass a project's numeric ID or its identifier, such as "
            "'tasks' (see list_projects)",
        ),
    ],
    ids=[
        "percentage-range",
        "upload-nul-path",
        "download-nul-path",
        "download-surrogate-path",
        "project-id-too-many-digits",
        "project-id-surrogate",
    ],
)
async def test_values_op_mcp_checks_are_invalid_input(
    call_tool,
    fastmcp_records,
    no_files_dir,
    name,
    arguments,
    expected,
    mask_error_details,
):
    """Values the schema can't reject, checked before OpenProject is asked to
    do anything (the fake has no other method): the caller's mistake,
    "Invalid input", not logged as a fault (#275), after what the tool was
    doing, like every argument error a tool raises (#440)."""
    result = await call_tool(
        name, arguments, _Attachments(), mask_error_details=mask_error_details
    )
    assert result.is_error
    assert result.content[0].text == f"Invalid input: {expected}"
    assert _faults(fastmcp_records) == []


@pytest.mark.parametrize(
    ("file_name", "why"),
    [
        ("two\nlines.txt", "contains a control character"),
        ("nul\x00.txt", "contains a control character"),
        ("\ud800.txt", "is not valid Unicode"),
    ],
)
async def test_an_upload_file_name_aiohttp_refuses_is_invalid_input(
    call_tool, fastmcp_records, no_files_dir, tmp_path, file_name, why
):
    """aiohttp refuses control characters in the file name with a ValueError,
    which would read "Internal error"; the tool checks it first (#275)."""
    path = tmp_path / "report.txt"
    path.write_text("hello", encoding="utf-8")
    result = await call_tool(
        "upload_attachment",
        {"work_package_id": 1, "file_path": str(path), "file_name": file_name},
        _Attachments(),
    )
    assert result.is_error
    assert result.content[0].text == (
        f"Invalid input: Failed to upload attachment: file name {file_name!r} "
        f"{why}; pass another file_name"
    )
    assert _faults(fastmcp_records) == []


class _Projects:
    """An OpenProject client that has no project of any ID or identifier."""

    def __init__(self):
        self.asked: list[int | str] = []

    async def aclose(self) -> None:
        pass

    async def get_project(self, project_id):
        self.asked.append(project_id)
        raise OpenProjectAPIError(404, "The requested resource could not be found.")


@pytest.mark.parametrize("project_id", ["²", "①", "1²"])
async def test_a_project_id_of_non_ascii_digits_is_an_identifier(
    call_tool, fastmcp_records, project_id
):
    """str.isdigit() is true for '²', which int() refuses with a ValueError
    ("Internal error"): it is looked up as an identifier, as any other
    string is, and OpenProject has no such project (#275)."""
    fake = _Projects()
    result = await call_tool("get_project", {"project_id": project_id}, fake)
    assert result.is_error
    assert result.content[0].text.startswith("Not found: "), result
    assert fake.asked == [project_id]
    assert _faults(fastmcp_records) == []
