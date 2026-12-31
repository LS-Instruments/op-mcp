"""Tools report failure as MCP errors with a category (issue #139)."""

import ast
from pathlib import Path

import pytest
from fastmcp.exceptions import ToolError
from pydantic import ValidationError as PydanticValidationError

from openproject_mcp import tool_errors as te
from openproject_mcp.api.errors import (
    FeatureUnavailable,
    OpenProjectAPIError,
    TransportError,
)
from openproject_mcp.arguments import InvalidArgument
from openproject_mcp.results import Ref
from openproject_mcp.server import mcp

TOOLS = Path(__file__).resolve().parent.parent / "openproject_mcp" / "tools"


def _pydantic_error() -> PydanticValidationError:
    """A pydantic ValidationError, as building a result model raises it."""
    try:
        Ref(id="seven", name=None)
    except PydanticValidationError as error:
        return error
    raise AssertionError("Ref accepted a non-integer ID")


@pytest.mark.parametrize(
    "exc, category",
    [
        (OpenProjectAPIError(400, "bad"), te.INVALID_INPUT),
        (OpenProjectAPIError(422, "bad"), te.INVALID_INPUT),
        (OpenProjectAPIError(401, "who"), te.ACCESS_DENIED),
        (OpenProjectAPIError(403, "no"), te.ACCESS_DENIED),
        (OpenProjectAPIError(404, "gone"), te.NOT_FOUND),
        (OpenProjectAPIError(409, "stale"), te.CONFLICT),
        (OpenProjectAPIError(500, "boom"), te.SERVER_ERROR),
        (OpenProjectAPIError(418, "teapot"), te.OPENPROJECT_ERROR),
        (FeatureUnavailable("too old"), te.UNAVAILABLE),
        (te.SetupUnavailable("OP_MCP_FILES_DIR is gone"), te.UNAVAILABLE),
        (TransportError("refused"), te.CONNECTION_FAILED),
        # Only the caller's own mistakes are Invalid input (#275): a value
        # op-mcp checked, or a request OpenProject refused (400/422 above).
        (InvalidArgument("sort_by must be one of ..."), te.INVALID_INPUT),
        (ValueError("Unexpected API link"), te.INTERNAL_ERROR),
        (UnicodeEncodeError("utf-8", "\ud800", 0, 1, "surrogates"), te.INTERNAL_ERROR),
        (_pydantic_error(), te.INTERNAL_ERROR),
        (FileNotFoundError("no such dir"), te.NOT_FOUND),
        (PermissionError("locked"), te.ACCESS_DENIED),
        (IsADirectoryError("a folder"), te.INVALID_INPUT),
        (NotADirectoryError("a file"), te.INVALID_INPUT),
        (ConnectionResetError("reset"), te.INTERNAL_ERROR),
        (KeyError("bug"), te.INTERNAL_ERROR),
    ],
)
def test_each_failure_has_its_category(exc, category):
    error = te.tool_error(exc, "Failed to do it: details")
    assert str(error) == f"{category}: Failed to do it: details"
    assert category in te.CATEGORIES


def test_a_tool_error_passes_through_unchanged():
    original = te.failure(te.NOT_FOUND, "Failed to get it: gone")
    assert te.tool_error(original, "Failed to list: whatever") is original


def test_without_a_message_the_exception_text_is_used():
    assert str(te.tool_error(OpenProjectAPIError(404, "gone"))) == "Not found: gone"
    assert str(te.tool_error(RuntimeError())) == "Internal error: RuntimeError"


async def test_clients_receive_an_error_result_with_the_category(mcp_session):
    """Over MCP, a failing tool is an error result (isError), not text."""

    class _Failing:
        async def get_work_package(self, work_package_id):
            raise OpenProjectAPIError(404, "The work package does not exist.")

    async with mcp_session(_Failing()) as client:
        result = await client.call_tool(
            "get_work_package", {"work_package_id": 7}, raise_on_error=False
        )
    assert result.is_error
    text = result.content[0].text
    assert text.startswith("Not found: ")
    assert "The work package does not exist." in text


def test_no_tool_returns_failure_text():
    """Failures are raised (tool_errors), never returned as "❌ ..." strings."""
    offenders = []
    for path in sorted(TOOLS.glob("*.py")):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Return) and node.value is not None:
                segment = ast.get_source_segment(source, node.value) or ""
                if "❌" in segment or "format_error(" in segment:
                    offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == []


@pytest.mark.parametrize(
    "arguments, expected",
    [
        (
            {"work_package_id": 0},
            "Invalid input: work_package_id: pass a work package ID: a number "
            "such as 42, or a project-based ID such as 'PROJ-42' (OpenProject "
            "17.4+) (got 0)",
        ),
        (
            {"work_package_id": "x"},
            "Invalid input: work_package_id: pass a work package ID: a number "
            "such as 42, or a project-based ID such as 'PROJ-42' (OpenProject "
            "17.4+) (got 'x')",
        ),
        ({"work_package_id": 7, "bogus": 1}, "Invalid input: bogus: unknown parameter"),
        ({}, "Invalid input: work_package_id: Missing required argument"),
    ],
)
async def test_arguments_the_schema_rejects_are_invalid_input(
    mcp_session, arguments, expected
):
    """Rejected before the tool runs, and reported with the category (#148)."""
    async with mcp_session() as client:
        result = await client.call_tool(
            "get_work_package", arguments, raise_on_error=False
        )
    assert result.is_error
    assert result.content[0].text.startswith(expected), result.content[0].text


def _raised_from(error: BaseException, cause: BaseException) -> BaseException:
    """``error``, raised from ``cause`` (as ``raise error from cause`` sets it)."""
    try:
        raise error from cause
    except BaseException as raised:
        return raised


@pytest.mark.parametrize(
    ("category", "level"),
    [(category, "DEBUG") for category in te.CATEGORIES if category != te.INTERNAL_ERROR]
    + [(te.INTERNAL_ERROR, "ERROR")],
)
def test_an_op_error_carries_its_category_and_log_level(category, level):
    """fastmcp logs a failed call at the error's level: only an internal error
    is a fault of the server (#262)."""
    import logging

    error = te.failure(category, "Failed to do it: details")
    assert isinstance(error, te.OpError)
    assert isinstance(error, ToolError)
    assert str(error) == f"{category}: Failed to do it: details"
    assert error.category == category
    assert logging.getLevelName(error.log_level) == level


def test_an_internal_error_the_call_caused_is_not_logged_as_a_server_fault():
    """A ``CallersFault`` keeps its category, but its OpError is logged at
    DEBUG (#472), whether the registration or a tool words it."""
    import logging

    class Loop(RuntimeError, te.CallersFault):
        pass

    for error in (
        te.to_tool_error(Loop("'a': loop"), "Failed to do it"),
        te.tool_error(Loop("'a': loop")),
    ):
        assert error.category == te.INTERNAL_ERROR
        assert logging.getLevelName(error.log_level) == "DEBUG"
    plain = te.to_tool_error(RuntimeError("a bug"), "Failed to do it")
    assert logging.getLevelName(plain.log_level) == "ERROR"


def test_after_a_write_the_error_says_it_happened():
    """A write OpenProject applied, whose answer op-mcp couldn't read: still
    "Internal error" (#275), but the message tells the caller to check
    before retrying (#277, Q6)."""
    import logging

    error = te.after_write(
        _pydantic_error(), "created news entry #12", "Check it with get_news"
    )
    assert isinstance(error, te.OpError)
    assert error.category == te.INTERNAL_ERROR
    assert logging.getLevelName(error.log_level) == "ERROR"
    assert str(error) == (
        "Internal error: OpenProject created news entry #12, but op-mcp "
        "couldn't read its answer (id: Input should be a valid integer, unable "
        "to parse string as an integer). Check it with get_news before retrying."
    )


@pytest.mark.parametrize(
    "exc, reason",
    [
        (KeyError("title"), "KeyError: 'title'"),
        (
            ValueError("Invalid isoformat string: 'soon'"),
            "ValueError: Invalid isoformat string: 'soon'",
        ),
        (RuntimeError(), "RuntimeError"),
    ],
)
def test_after_a_write_the_reason_is_on_one_line(exc, reason):
    error = te.after_write(exc, "deleted attachment #3", "Check list_attachments")
    assert str(error) == (
        "Internal error: OpenProject deleted attachment #3, but op-mcp couldn't "
        f"read its answer ({reason}). Check list_attachments before retrying."
    )
    # Whatever the exception: an op-mcp fault, never the caller's.
    invalid = te.after_write(
        InvalidArgument("x"), "updated news entry #1", "Check it with get_news"
    )
    assert invalid.category == te.INTERNAL_ERROR


def test_to_tool_error_categorises_the_exception_the_tool_raised():
    error = te.to_tool_error(OpenProjectAPIError(404, "gone"), "Failed to get it")
    assert str(error) == "Not found: Failed to get it: gone"
    assert str(te.to_tool_error(KeyError("x"))) == "Internal error: 'x'"
    assert str(te.to_tool_error(RuntimeError())) == "Internal error: RuntimeError"


def test_to_tool_error_passes_an_op_error_unchanged():
    original = te.failure(te.NOT_FOUND, "Failed to get it: gone")
    assert te.to_tool_error(original, "Failed to list") is original


def test_to_tool_error_uses_the_raised_error_not_its_deepest_cause():
    """transport.py raises TransportError from the TimeoutError or aiohttp
    error underneath: that is a connection failure, not an internal error."""
    raised = _raised_from(TransportError("Network error: TimeoutError"), TimeoutError())
    error = te.to_tool_error(raised, "Failed to get work package")
    assert str(error) == (
        "Connection failed: Failed to get work package: Network error: TimeoutError"
    )


def test_to_tool_error_looks_under_fastmcps_wrappers_only():
    """fastmcp wraps what a tool raises in a plain ToolError ("Error calling
    tool ...") or, for a pydantic error from its body, a _ToolBodyError; the
    category is the wrapped exception's, and an OpError inside survives."""
    from fastmcp.tools.function_tool import _ToolBodyError

    timeout = _raised_from(TransportError("timed out"), TimeoutError())
    wrapped = _raised_from(ToolError("Error calling tool 'x': timed out"), timeout)
    assert str(te.to_tool_error(wrapped)) == "Connection failed: timed out"

    original = te.failure(te.CONFLICT, "stale")
    assert (
        te.to_tool_error(_raised_from(ToolError("Error calling tool"), original))
        is original
    )

    # A pydantic error from a tool's body is op-mcp's, not the caller's (#275).
    body = _raised_from(_ToolBodyError("bad"), _pydantic_error())
    error = te.to_tool_error(body)
    assert error.category == te.INTERNAL_ERROR
    assert str(error).startswith("Internal error: 1 validation error for Ref")
    # A ToolError without a cause is the tool's own: not unwrapped.
    assert te.to_tool_error(ToolError("plain")).category == te.INTERNAL_ERROR


async def _middleware_raises(error: BaseException) -> BaseException:
    async def call_next(context):
        raise error

    with pytest.raises(BaseException) as caught:
        await te.ErrorCategories().on_call_tool(None, call_next)
    return caught.value


async def test_error_categories_pass_op_errors_unknown_tools_and_mcp_errors():
    from fastmcp.exceptions import NotFoundError
    from mcp.shared.exceptions import MCPError

    for error in (
        te.failure(te.NOT_FOUND, "gone"),
        NotFoundError("Unknown tool: 'nope'"),
        MCPError(code=-32021, message="missing capability"),
    ):
        assert await _middleware_raises(error) is error


async def test_error_categories_map_what_fails_around_a_tool():
    """A dependency that can't be resolved, or any error that reaches the
    middleware unmapped, gets the category of the exception the tool raised."""
    from fastmcp.exceptions import ValidationError

    unresolved = _raised_from(
        ToolError("Error calling tool 'x'"),
        RuntimeError("Failed to resolve dependency 'client' for x"),
    )
    error = await _middleware_raises(unresolved)
    assert isinstance(error, te.OpError)
    assert str(error) == "Internal error: Failed to resolve dependency 'client' for x"

    timeout = _raised_from(TransportError("timed out"), TimeoutError())
    error = await _middleware_raises(_raised_from(ToolError("Error calling"), timeout))
    assert str(error) == "Connection failed: timed out"

    # Only fastmcp's wrapper around pydantic's argument errors is "Invalid
    # input"; another ValidationError is not about the arguments (#262).
    error = await _middleware_raises(ValidationError("not about the arguments"))
    assert str(error) == "Internal error: not about the arguments"
    # fastmcp raises its ValidationError from pydantic's for the arguments
    # only: that one is the caller's.
    arguments = _raised_from(ValidationError("bad arguments"), _pydantic_error())
    error = await _middleware_raises(arguments)
    assert str(error).startswith("Invalid input: id: Input should be a valid integer")

    # A pydantic error from a tool's body comes tagged as a _ToolBodyError:
    # op-mcp's fault, not the arguments' (#275).
    from fastmcp.tools.function_tool import _ToolBodyError

    body = _raised_from(_ToolBodyError("1 validation error for Ref"), _pydantic_error())
    error = await _middleware_raises(body)
    assert isinstance(error, te.OpError)
    assert error.category == te.INTERNAL_ERROR


async def test_descriptions_keep_the_sections_of_the_docstring():
    """fastmcp 4 ends a description at the first docstring section; op-mcp
    publishes the whole docstring, examples included (server.py, #262)."""
    import inspect

    from openproject_mcp.tools import versions

    tool = await mcp.get_tool("create_version")
    assert "Example:" in inspect.getdoc(versions.create_version)
    assert tool.description == inspect.getdoc(versions.create_version)
    for listed in await mcp.list_tools():
        assert listed.description == inspect.getdoc(listed.fn), listed.name


@pytest.mark.parametrize(
    ("error", "level"),
    [
        (OpenProjectAPIError(404, "gone"), "DEBUG"),
        (RuntimeError("a bug"), "ERROR"),
    ],
)
async def test_only_internal_errors_are_logged_as_errors(mcp_session, error, level):
    """fastmcp 4 logs each failed call; an expected failure such as Not found
    must not read as a server fault in the operator's log (#262)."""
    import logging

    class _Failing:
        async def get_work_package(self, *args, **kwargs):
            raise error

    records: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = records.append
    fastmcp_logger = logging.getLogger("fastmcp")
    fastmcp_logger.addHandler(handler)
    old_level = fastmcp_logger.level
    fastmcp_logger.setLevel(logging.DEBUG)
    try:
        async with mcp_session(_Failing()) as client:
            result = await client.call_tool(
                "get_work_package", {"work_package_id": 1}, raise_on_error=False
            )
    finally:
        fastmcp_logger.removeHandler(handler)
        fastmcp_logger.setLevel(old_level)
    assert result.is_error
    calls = [r for r in records if "Error calling tool" in r.getMessage()]
    assert [r.levelname for r in calls] == [level]


@pytest.mark.parametrize("mask_error_details", [False, True])
async def test_a_pydantic_error_is_the_callers_only_from_the_arguments(
    mcp_era, mask_error_details
):
    """Over MCP, through fastmcp and ErrorCategories alone (a tool registered
    without Area.tool): pydantic rejecting the arguments is "Invalid input";
    the same error raised by the body is "Internal error" (#275)."""
    from fastmcp import Client, FastMCP

    server = FastMCP(
        "pydantic",
        middleware=[te.ErrorCategories()],
        mask_error_details=mask_error_details,
    )

    @server.tool
    async def build(ref_id: int) -> str:
        """Builds a Ref from what it was given."""
        Ref(id=str(ref_id) + "x", name=None)  # type: ignore[arg-type]
        return "built"

    async with Client(server, mode=mcp_era) as client:
        arguments = await client.call_tool(
            "build", {"ref_id": "seven"}, raise_on_error=False
        )
        body = await client.call_tool("build", {"ref_id": 7}, raise_on_error=False)
    assert arguments.is_error
    assert arguments.content[0].text.startswith("Invalid input: ref_id: ")
    assert body.is_error
    assert body.content[0].text.startswith("Internal error: 1 validation error for Ref")
