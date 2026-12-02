"""Tools report failure as MCP errors with a category (issue #139)."""

import ast
from pathlib import Path

import pytest
from fastmcp import Client

from openproject_mcp import tool_errors as te
from openproject_mcp.api.errors import (
    FeatureUnavailable,
    OpenProjectAPIError,
    TransportError,
)
from openproject_mcp.server import mcp
from openproject_mcp.tools import work_packages as wp

TOOLS = Path(__file__).resolve().parent.parent / "openproject_mcp" / "tools"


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
        (TransportError("refused"), te.CONNECTION_FAILED),
        (ValueError("bad date"), te.INVALID_INPUT),
        (FileNotFoundError("no such dir"), te.NOT_FOUND),
        (PermissionError("locked"), te.ACCESS_DENIED),
        (IsADirectoryError("a folder"), te.INVALID_INPUT),
        (ConnectionResetError("reset"), te.INTERNAL_ERROR),
        (KeyError("bug"), te.INTERNAL_ERROR),
    ],
)
def test_each_failure_has_its_category(exc, category):
    error = te.tool_error(exc, "Failed to do it: details")
    assert str(error) == f"{category}: Failed to do it: details"
    assert category in te.CATEGORIES


def test_a_tool_error_passes_through_unchanged():
    original = te.invalid_input("page_size must be between 1 and 100")
    assert te.tool_error(original, "Failed to list: whatever") is original


def test_without_a_message_the_exception_text_is_used():
    assert str(te.tool_error(OpenProjectAPIError(404, "gone"))) == "Not found: gone"
    assert str(te.tool_error(RuntimeError())) == "Internal error: RuntimeError"


async def test_clients_receive_an_error_result_with_the_category(monkeypatch):
    """Over MCP, a failing tool is an error result (isError), not text."""

    class _Failing:
        async def get_work_package(self, work_package_id):
            raise OpenProjectAPIError(404, "The work package does not exist.")

    monkeypatch.setattr(wp, "get_client", lambda: _Failing())
    async with Client(mcp) as client:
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
        source = path.read_text()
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
            "Invalid input: work_package_id: Input should be greater than 0",
        ),
        (
            {"work_package_id": "x"},
            "Invalid input: work_package_id: Input should be a valid integer",
        ),
        ({"work_package_id": 7, "bogus": 1}, "Invalid input: bogus: unknown parameter"),
        ({}, "Invalid input: work_package_id: Missing required argument"),
    ],
)
async def test_arguments_the_schema_rejects_are_invalid_input(arguments, expected):
    """Rejected before the tool runs, and reported with the category (#148)."""
    async with Client(mcp) as client:
        result = await client.call_tool(
            "get_work_package", arguments, raise_on_error=False
        )
    assert result.is_error
    assert result.content[0].text.startswith(expected), result.content[0].text
