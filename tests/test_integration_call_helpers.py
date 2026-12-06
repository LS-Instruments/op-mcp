"""op_tool against a real OpenProject (#274): a tool called over MCP gets the
target's client, and the server leaves that client open for the next call.

    OPENPROJECT_DOCKER=1 uv run pytest -m integration tests/test_integration_call_helpers.py
"""

import pytest
from fastmcp.exceptions import ToolError

pytestmark = pytest.mark.integration


async def test_op_tool_calls_the_target_and_leaves_its_client_open(
    op_tool, openproject_target
):
    project_id = openproject_target.project_id
    text = await op_tool("get_project", project_id=project_id)
    assert str(project_id) in text, text

    session = openproject_target.client._session
    assert session is not None and not session.closed  # the server didn't close it
    await op_tool("list_versions", project_id=project_id)
    assert openproject_target.client._session is session  # the same pooled session


async def test_op_tool_raises_what_openproject_refused(op_tool):
    with pytest.raises(ToolError, match=r"^Not found: "):
        await op_tool("get_work_package", work_package_id=999_999_999)
