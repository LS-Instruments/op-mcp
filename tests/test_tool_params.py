"""Every tool takes flat parameters (issue #36).

Wrapped Pydantic ``input`` models produced an opaque object parameter that
some MCP clients sent as a JSON string (#1); the CoercibleModel workaround is
gone with them. These tests go through FastMCP itself, as an MCP client sees
the server.
"""

import inspect

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from pydantic import BaseModel

import openproject_mcp.server as server
from openproject_mcp.tools import news as news_module
from openproject_mcp.tools import time_entries as te


async def _tools():
    return {t.name: t for t in await server.mcp.list_tools()}


async def test_no_tool_takes_a_pydantic_model():
    tools = await _tools()
    assert len(tools) >= 50  # every module loaded (55 after #224)
    for name, tool in tools.items():
        for param in inspect.signature(tool.fn).parameters.values():
            annotation = getattr(param.annotation, "__origin__", param.annotation)
            assert not (
                inspect.isclass(annotation) and issubclass(annotation, BaseModel)
            ), (name, param.name)
            assert param.name != "input", name


async def test_no_nested_object_parameters_except_plain_dicts():
    for name, tool in (await _tools()).items():
        for pname, schema in tool.parameters.get("properties", {}).items():
            assert "$ref" not in schema, (name, pname)
            options = schema.get("anyOf", [schema])
            for option in options:
                if option.get("type") == "object":
                    # Only free-form dicts such as custom_fields remain objects.
                    assert "properties" not in option, (name, pname)


async def test_flattened_schema_lists_the_fields():
    schema = (await _tools())["create_time_entry"].parameters
    assert set(schema["required"]) == {
        "work_package_id",
        "hours",
        "spent_on",
        "activity_id",
    }
    assert schema["properties"]["hours"]["exclusiveMinimum"] == 0
    assert "user_id" in schema["properties"]


async def test_invalid_arguments_are_rejected_over_mcp():
    async with Client(server.mcp) as client:
        with pytest.raises(ToolError) as exc:
            await client.call_tool(
                "create_news",
                {"project_id": 0, "title": "t", "summary": "s", "description": "d"},
            )
    assert "project_id" in str(exc.value)


async def test_flat_arguments_work_over_mcp(monkeypatch):
    class _Client:
        async def create_time_entry(self, data):
            return {"id": 7, "hours": "PT1H", "_embedded": {}}

        async def create_news(self, data):
            return {"id": 9, "title": data["title"]}

    fake = _Client()
    monkeypatch.setattr(te, "get_client", lambda: fake)
    monkeypatch.setattr(news_module, "get_client", lambda: fake)
    async with Client(server.mcp) as client:
        entry = await client.call_tool(
            "create_time_entry",
            {
                "work_package_id": 5,
                "hours": 1,
                "spent_on": "2026-12-01",
                "activity_id": 3,
            },
        )
        news = await client.call_tool(
            "create_news",
            {"project_id": 1, "title": "T", "summary": "S", "description": "D"},
        )
    assert "created successfully" in entry.content[0].text.lower()
    assert "**ID**: 9" in news.content[0].text
