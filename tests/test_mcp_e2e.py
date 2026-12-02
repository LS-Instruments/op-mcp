"""End-to-end through the MCP protocol (issue #47).

An in-memory MCP client talks to the real FastMCP server; behind it, the
OpenProject client is a fake that serves recorded OpenProject 17 responses
(tests/contract/fixtures/17). This covers argument parsing, the tool, the
client methods it calls, formatting and the MCP result, together.
"""

import json
from pathlib import Path

import pytest
from fastmcp import Client

import openproject_mcp.server as server
from openproject_mcp.client import OpenProjectAPIError, normalize_collection

FIXTURES = Path(__file__).resolve().parent / "contract" / "fixtures" / "17"


def _body(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())["body"]


class _RecordedOpenProject:
    """Answers the client calls the tested tools make, from recorded responses."""

    def __init__(self):
        self.wp = _body("work_package")
        self.calls = []

    async def aclose(self):
        pass

    async def get_work_package(self, work_package_id):
        self.calls.append(("get_work_package", work_package_id))
        if work_package_id != self.wp["id"]:
            error = _body("error_404_not_found")
            raise OpenProjectAPIError(
                404, f"API Error 404: {error['message']} [NotFound]"
            )
        return self.wp

    async def get_all_projects(self, filters=None):
        self.calls.append(("get_all_projects", filters))
        collection = normalize_collection(_body("projects_collection"))
        return {**collection, "count": len(collection["_embedded"]["elements"])}

    async def get_statuses(self):
        return normalize_collection(_body("statuses_collection"))


@pytest.fixture
def recorded(monkeypatch):
    fake = _RecordedOpenProject()
    monkeypatch.setattr(server, "_client", fake)
    # Tools look the client up through their module's get_client binding.
    for module in ("work_packages", "projects"):
        monkeypatch.setattr(f"openproject_mcp.tools.{module}.get_client", lambda: fake)
    return fake


async def _call(name, arguments):
    async with Client(server.mcp) as client:
        result = await client.call_tool(name, arguments)
    return result.content[0].text


async def test_tool_list_matches_the_reference():
    async with Client(server.mcp) as client:
        tools = await client.list_tools()
    reference = (
        Path(__file__).resolve().parent.parent / "docs" / "tools.md"
    ).read_text()
    assert f"**{len(tools)} tools**" in reference
    assert all(f"### `{t.name}`" in reference for t in tools)


async def test_get_work_package_over_mcp(recorded):
    wp = recorded.wp
    text = await _call("get_work_package", {"work_package_id": wp["id"]})
    assert f"Work Package #{wp['id']}" in text
    assert wp["subject"] in text
    assert "**Assignee**: Unassigned" in text
    assert recorded.calls == [("get_work_package", wp["id"])]


async def test_missing_work_package_is_a_readable_error_over_mcp(recorded):
    async with Client(server.mcp) as client:
        result = await client.call_tool(
            "get_work_package", {"work_package_id": 99999999}, raise_on_error=False
        )
    assert result.is_error
    text = result.content[0].text
    assert text.startswith("Not found: ")
    assert "Failed to get work package #99999999" in text
    assert "cannot be found" in text


async def test_list_projects_over_mcp(recorded):
    text = await _call("list_projects", {"active_only": False})
    for project in _body("projects_collection")["_embedded"]["elements"]:
        assert f"identifier: {project['identifier']}" in text


async def test_list_statuses_over_mcp(recorded):
    text = await _call("list_statuses", {})
    for status in _body("statuses_collection")["_embedded"]["elements"]:
        assert status["name"] in text


async def test_tools_are_listed_in_module_order():
    """Clients see the tools grouped by area, in server.TOOL_MODULES order (#46)."""
    module_of = {
        name: tool.fn.__module__.rsplit(".", 1)[-1]
        for name, tool in (await server.mcp.get_tools()).items()
    }
    async with Client(server.mcp) as client:
        listed = [t.name for t in await client.list_tools()]
    order = [module_of[listed[0]]]
    for name in listed[1:]:
        if module_of[name] != order[-1]:
            order.append(module_of[name])
    assert order == list(server.TOOL_MODULES)
    assert listed[0] == "test_connection"
