"""The fixtures tests call tools with: tool_text and op_tool (#274).

Both call a tool through an in-memory MCP session on a new server that has
the given OpenProject client, in the run's protocol era, and return the text
a client sees; an error result raises a ToolError with the text a direct call
of the tool raised.
"""

import conftest
import pytest
from conftest import OpenProjectTarget, text_of
from fastmcp.client.client import CallToolResult
from fastmcp.exceptions import ToolError
from mcp.types import ImageContent, TextContent

from openproject_mcp.api.errors import (
    FeatureUnavailable,
    OpenProjectAPIError,
    TransportError,
)
from openproject_mcp.tools import work_packages as wp

# /users/me as OpenProject answers it to a non-admin key: no "admin" (it is
# sent to admins only), and always the login and the status.
ME = {
    "id": 5,
    "name": "Ada Lovelace",
    "login": "ada",
    "email": "ada@example.test",
    "status": "active",
}


class _Client:
    """An OpenProject client that answers check_permissions with ``me`` and
    get_work_package with ``error``."""

    def __init__(self, me=ME, error: BaseException | None = None):
        self.me = me
        self.error = error
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True

    async def check_permissions(self):
        return self.me

    async def get_work_package(self, *args, **kwargs):
        assert self.error is not None
        raise self.error


# --- tool_text ---------------------------------------------------------------------


async def test_returns_the_text_the_client_sees(tool_text, call_tool):
    fake = _Client()
    text = await tool_text("check_permissions", fake)
    result = await call_tool("check_permissions", {}, fake)
    assert not result.is_error
    assert text == result.content[0].text
    assert "Ada Lovelace" in text


async def test_the_tools_get_the_client_passed(tool_text):
    first, second = _Client(), _Client(me={**ME, "name": "Grace Hopper"})
    assert "Ada Lovelace" in await tool_text("check_permissions", first)
    assert "Grace Hopper" in await tool_text("check_permissions", second)
    assert not first.closed and not second.closed  # their owner closes them


async def test_without_a_client_the_tools_get_the_guard(tool_text):
    with pytest.raises(ToolError, match="used the real OpenProject client"):
        await tool_text("check_permissions")


async def test_keyword_arguments_are_the_tools_arguments(tool_text):
    """They go through the input schema, as a client's do; a tool argument
    may share a name with the fixture's own parameters."""
    with pytest.raises(ToolError, match=r"^Invalid input: work_package_id: "):
        await tool_text("get_work_package", work_package_id="x")
    with pytest.raises(ToolError, match=r"^Invalid input: name: unknown parameter"):
        await tool_text("check_permissions", name="x")


@pytest.mark.parametrize(
    "error",
    [
        OpenProjectAPIError(404, "The requested resource could not be found."),
        OpenProjectAPIError(422, "Subject can't be blank."),
        FeatureUnavailable("sprints need OpenProject 17.3 or later"),
        TransportError("Network error: connection refused"),
        KeyError("a bug"),
    ],
    ids=lambda error: type(error).__name__,
)
async def test_an_error_raises_what_a_direct_call_raised(tool_text, error):
    """The same message, category first, so the tests' ``pytest.raises(
    ToolError, match=...)`` keep working when they move from direct calls."""
    fake = _Client(error=error)
    with pytest.raises(ToolError) as direct:
        await wp.get_work_package(work_package_id=42, client=fake)

    with pytest.raises(ToolError) as over_mcp:
        await tool_text("get_work_package", fake, work_package_id=42)
    assert str(over_mcp.value) == str(direct.value)
    assert str(over_mcp.value).startswith(
        f"{direct.value.category}: Failed to get work package #42: "
    )


@pytest.mark.parametrize("mcp_era", ["auto", "legacy"])
async def test_the_session_is_in_the_runs_era(tool_text, monkeypatch, mcp_era):
    checked = []

    def assert_era(client, era):
        checked.append((client.protocol_version, era))
        real_assert_era(client, era)

    real_assert_era = conftest.assert_era
    monkeypatch.setattr(conftest, "assert_era", assert_era)
    await tool_text("check_permissions", _Client())
    assert checked == [(conftest.ERAS[mcp_era], mcp_era)]


# --- text_of -----------------------------------------------------------------------


def _result(*content, is_error=False) -> CallToolResult:
    return CallToolResult(
        content=list(content), structured_content=None, meta=None, is_error=is_error
    )


def test_text_of_joins_the_text_blocks_only():
    image = ImageContent(type="image", data="AA==", mime_type="image/png")
    result = _result(
        TextContent(type="text", text="one"),
        image,
        TextContent(type="text", text="two"),
    )
    assert text_of(result) == "one\ntwo"


def test_text_of_an_error_result_raises_its_text():
    with pytest.raises(ToolError) as raised:
        text_of(
            _result(TextContent(type="text", text="Conflict: stale"), is_error=True)
        )
    assert str(raised.value) == "Conflict: stale"


# --- op_tool -----------------------------------------------------------------------


@pytest.fixture
def target_client():
    return _Client()


@pytest.fixture
def openproject_target(target_client):
    """Stands in for conftest's fixture: a target whose client is a fake."""
    return OpenProjectTarget(1, 1, "docker", target_client)


async def test_op_tool_uses_the_targets_client(op_tool, target_client):
    assert "Ada Lovelace" in await op_tool("check_permissions")
    assert not target_client.closed  # openproject_target closes it


async def test_op_tool_uses_a_client_given(op_tool, target_client):
    other = _Client(me={**ME, "name": "Grace Hopper"})
    assert "Grace Hopper" in await op_tool("check_permissions", other)
    assert not other.closed and not target_client.closed


async def test_op_tool_raises_an_error_result(op_tool, target_client):
    target_client.error = OpenProjectAPIError(403, "You are not authorized.")
    with pytest.raises(ToolError, match=r"^Access denied: Failed to get work package"):
        await op_tool("get_work_package", work_package_id=42)
