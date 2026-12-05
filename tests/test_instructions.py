"""The MCP server instructions (#183): sent to clients, and naming only real tools.

The instructions name tools and parameters: tests/tool_names.py checks that
each one exists. tests/test_skill.py runs the same check on the skill (#186).
"""

import pytest
from fastmcp import Client
from tool_names import Tools, registered_tools, stale_lines, stale_names

import openproject_mcp.server as server
from openproject_mcp.instructions import INSTRUCTIONS
from openproject_mcp.tool_errors import CATEGORIES


@pytest.fixture
async def registered() -> Tools:
    return await registered_tools()


async def test_instructions_name_only_registered_tools_and_parameters(registered):
    assert stale_lines(INSTRUCTIONS, registered, "instructions") == []


async def test_the_check_catches_stale_names(registered):
    text = (
        "Call generate_weekly_report, or list_projects(name_contains), "
        "list_projects(identifier=x) and missing_tool(a=1); set active_only.\n"
        'Sort with sort_by="updated_at", not "modified_at"; call\n'
        "mcp__openproject__list_projects, mcp__<server>__list_projects,\n"
        "mcp__plugin_<plugin>_<server>__get_project or mcp__<server>__get_report."
    )
    assert stale_lines(text, registered, "t") == [
        "t:1: generate_weekly_report: not a tool, a parameter or a parameter's value",
        "t:1: list_projects(identifier): no such parameter",
        "t:1: missing_tool(...): no such tool",
        "t:2: modified_at: not a tool, a parameter or a parameter's value",
        "t:3: mcp__openproject__list_projects: write the prefix as mcp__<server>__ "
        "(or mcp__plugin_<plugin>_<server>__), not a client's",
        "t:4: mcp__<server>__get_report: no such tool",
    ]
    assert stale_names("list_projects(\n  active_only, nope)", registered) == [
        "list_projects(nope): no such parameter"
    ]


def test_instructions_list_every_failure_category():
    for category in CATEGORIES:
        assert category in INSTRUCTIONS, category


async def test_clients_receive_the_instructions(monkeypatch):
    class _Unused:
        async def aclose(self) -> None:
            pass

    # An injected client, so the lifespan doesn't read settings.
    monkeypatch.setattr(server, "_client", _Unused())
    async with Client(server.mcp) as client:
        result = client.initialize_result
    assert result.instructions == INSTRUCTIONS
