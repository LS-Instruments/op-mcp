"""The MCP server instructions (#183): sent to clients, and naming only real tools.

The instructions name tools and parameters. A tool renamed or removed in a
later major would leave them pointing at nothing, so every snake_case name in
them must be a registered tool or one of its parameters, and in
``tool(param=...)`` the parameter must be that tool's. #186 extends the check
to the skill.
"""

import re

import pytest
from fastmcp import Client

import openproject_mcp.server as server
from openproject_mcp.instructions import INSTRUCTIONS
from openproject_mcp.tool_errors import CATEGORIES

# A snake_case name, optionally followed by "(arg, arg=value)".
_NAME = re.compile(r"\b([a-z]+(?:_[a-z]+)+)\b(?:\(([^)]*)\))?")


def stale_names(text: str, tools: dict[str, set[str]]) -> list[str]:
    """The names in ``text`` that aren't a tool or a parameter of the tools.

    ``tools`` maps each tool name to its parameter names.
    """
    every_param = set().union(*tools.values())
    stale = []
    for match in _NAME.finditer(text):
        name, args = match.group(1), match.group(2)
        if args is not None:
            if name not in tools:
                stale.append(f"{name}(...): no such tool")
                continue
            for part in args.split(","):
                arg = part.split("=", 1)[0].strip()
                if arg and arg not in tools[name]:
                    stale.append(f"{name}({arg}): no such parameter")
        elif name not in tools and name not in every_param:
            stale.append(f"{name}: neither a tool nor a parameter")
    return stale


@pytest.fixture
async def registered() -> dict[str, set[str]]:
    tools = await server.mcp.get_tools()
    return {
        name: set(tool.parameters.get("properties", {})) for name, tool in tools.items()
    }


async def test_instructions_name_only_registered_tools_and_parameters(registered):
    assert stale_names(INSTRUCTIONS, registered) == []


async def test_the_check_catches_stale_names(registered):
    text = (
        "Call generate_weekly_report, or list_projects(name_contains), "
        "list_projects(identifier=x) and missing_tool(a=1); set active_only."
    )
    assert stale_names(text, registered) == [
        "generate_weekly_report: neither a tool nor a parameter",
        "list_projects(identifier): no such parameter",
        "missing_tool(...): no such tool",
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
