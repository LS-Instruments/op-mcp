"""The MCP server instructions (#183): sent to clients, and naming only real tools.

The instructions name tools and parameters: tests/tool_names.py checks that
each one exists. tests/test_skill.py runs the same check on the skill (#186).
"""

import pytest
from fastmcp import Client
from tool_names import Tools, registered_tools, stale_lines

import openproject_mcp.server as server
from openproject_mcp.instructions import INSTRUCTIONS
from openproject_mcp.tool_errors import CATEGORIES
from openproject_mcp.tools import AREAS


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
    # Inside a call: each argument against that tool, on its own line, and
    # the values too; the same for a full MCP name. Wildcards are prefixes.
    text = (
        "list_projects(\n  active_only,\n  nope)\n"
        'list_work_packages(sort_by="-modified_at", status_ids=<closed>)\n'
        "mcp__<server>__list_projects(identifier=x)\n"
        "mcp__openproject__*, mcp__<server>__*, "
        'list_work_packages(sort_by="-updated_at")'
    )
    assert stale_lines(text, registered, "t") == [
        "t:3: list_projects(nope): no such parameter",
        "t:4: modified_at: not a tool, a parameter or a parameter's value",
        "t:5: list_projects(identifier): no such parameter",
        "t:6: mcp__openproject__*: write the prefix as mcp__<server>__ "
        "(or mcp__plugin_<plugin>_<server>__), not a client's",
    ]


# Each tool area (openproject_mcp.tools.AREAS) and the words the opening names
# it with, or None for one left out on purpose.
AREA_WORDS = {
    "attachments": "attachments",
    "budgets": "budgets",
    "connection": None,  # tests op-mcp's own connection, not a thing in OpenProject
    "file_links": "linked files",
    "hierarchy": "hierarchy",
    "meetings": "meetings",
    "memberships": "members",
    "news": "news",
    "notifications": "notifications",
    "projects": "projects",
    "queries": "saved queries",
    "relations": "relations",
    "sprints": "sprints and backlogs",
    "time_entries": "time tracking",
    "users": "users",
    "versions": "versions",
    "watchers": "watchers",
    "work_packages": "work packages",
}


def test_the_instructions_open_with_every_tool_area():
    """A client that loads tools on demand shows the model little else (#704).
    A new area: name it in the opening, or list it here as left out."""
    assert {area.name for area in AREAS} == set(AREA_WORDS)
    opening = INSTRUCTIONS.split("\n\n")[0]
    missing = [w for w in AREA_WORDS.values() if w and w not in opening]
    assert missing == []


def test_instructions_list_every_failure_category():
    for category in CATEGORIES:
        assert category in INSTRUCTIONS, category


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_clients_receive_the_instructions(monkeypatch, mode):
    class _Unused:
        async def aclose(self) -> None:
            pass

    # An injected client, so the lifespan doesn't read settings.
    monkeypatch.setattr(server, "_client", _Unused())
    async with Client(server.mcp, mode=mode) as client:
        instructions = client.instructions
    assert instructions == INSTRUCTIONS


def test_the_instructions_fit_claude_codes_cutoff():
    """Claude Code keeps only the first 4,096 characters of the instructions
    (#567): past that, the last lines never reach the model. 2.0.0 shipped at
    4,275, cutting the error categories and the check_permissions hint."""
    from openproject_mcp.utils.tool_sizes import INSTRUCTIONS_CUTOFF

    assert len(INSTRUCTIONS) <= INSTRUCTIONS_CUTOFF, (
        f"{len(INSTRUCTIONS):,} characters: Claude Code drops everything past "
        f"{INSTRUCTIONS_CUTOFF:,}. Shorten them."
    )
    assert INSTRUCTIONS.rstrip().endswith("whether it is an admin.")
