"""ID sets are integer arrays in the tool schema (issue #145).

The comma-separated string earlier versions documented ("3,4") is still
accepted, through the same validation, so existing prompts keep working.
"""

import json

import pytest
from fastmcp import Client

from openproject_mcp.server import mcp
from openproject_mcp.services.filters import any_of
from openproject_mcp.tools import work_packages as wp


class _Client:
    def __init__(self):
        self.filters = []

    async def get_work_packages(self, **kwargs):
        self.filters.append(json.loads(kwargs.get("filters") or "[]"))
        return {"_embedded": {"elements": []}, "total": 0}


@pytest.fixture
def client(monkeypatch):
    fake = _Client()
    monkeypatch.setattr(wp, "get_client", lambda: fake)
    return fake


def _values(filters, field):
    return [f[field]["values"] for f in filters if field in f]


async def test_the_schema_shows_integer_arrays():
    tools = await mcp.get_tools()
    for tool, name in [
        ("list_work_packages", "status_ids"),
        ("list_work_packages", "priority_ids"),
        ("list_work_packages", "type_ids"),
        ("list_work_packages", "version_ids"),
        ("list_backlog_work_packages", "type_ids"),
    ]:
        schema = tools[tool].parameters["properties"][name]
        array = next(s for s in schema["anyOf"] if s.get("type") == "array")
        assert array["items"] == {"type": "integer", "exclusiveMinimum": 0}, tool
        assert schema["description"], f"{tool}.{name} has no description"
    fields = tools["get_work_package_allowed_values"].parameters["properties"]["fields"]
    assert any(s.get("type") == "array" for s in fields["anyOf"])


@pytest.mark.parametrize(
    "value",
    [[3, 4], "3,4", " 3 , 4 ", [3, "4"]],
    ids=["list", "string", "spaces", "mixed"],
)
async def test_lists_and_the_legacy_string_over_mcp(client, value):
    async with Client(mcp) as mcp_client:
        result = await mcp_client.call_tool(
            "list_work_packages", {"priority_ids": value}, raise_on_error=False
        )
    assert not result.is_error, result.content[0].text
    assert _values(client.filters[0], "priority") == [["3", "4"]]


@pytest.mark.parametrize("value", [[0], [-1], ["x"], "3,abc"])
async def test_invalid_ids_are_rejected_before_any_request(client, value):
    async with Client(mcp) as mcp_client:
        result = await mcp_client.call_tool(
            "list_work_packages", {"type_ids": value}, raise_on_error=False
        )
    assert result.is_error
    assert client.filters == []


@pytest.mark.parametrize("ids", [None, [], ""])
def test_no_ids_means_no_filter(ids):
    assert any_of("type", ids) is None
