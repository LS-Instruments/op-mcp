"""docs/tools.md is generated from the registered tools and must stay current (issue #4)."""

import asyncio

import result_area as ra
from output_contract import schema_of

import openproject_mcp.server as server
from openproject_mcp.utils import tool_docs


def test_committed_tool_reference_is_current():
    expected = tool_docs.render()
    actual = tool_docs.OUTPUT.read_text(encoding="utf-8")
    assert actual == expected, (
        "docs/tools.md is out of date: run `uv run python -m openproject_mcp.utils.tool_docs` "
        "and commit the result"
    )


def test_every_tool_is_documented_once():
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    text = tool_docs.OUTPUT.read_text(encoding="utf-8")
    for name in tools:
        assert text.count(f"### `{name}`") == 1, name
    assert f"**{len(tools)} tools**" in text


def test_optional_parameters_keep_type_and_description_at_the_top():
    """`Annotated[Optional[X], Field(...)] = None` must not end up in a nested
    anyOf, which hides the type and description from clients (#86)."""
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    nested = [
        f"{tool.name}.{name}"
        for tool in tools.values()
        for name, prop in (tool.parameters.get("properties") or {}).items()
        if any("anyOf" in option for option in prop.get("anyOf") or [])
    ]
    assert not nested, f"parameters with a nested anyOf: {nested}"
    parent_id = tools["create_project"].parameters["properties"]["parent_id"]
    assert parent_id["description"].startswith(
        "Create it as a subproject of this (active) project"
    )
    assert {"type": "integer", "exclusiveMinimum": 0} in parent_id["anyOf"]


def test_python_only_docstring_sections_are_left_out():
    text = tool_docs.OUTPUT.read_text(encoding="utf-8")
    for header in ("\nArgs:\n", "\nReturns:\n", "\nExample:\n", "\ninput: "):
        assert header not in text, header


def test_description_extraction():
    doc = """Do the thing.

    Args:
        x: the x

    Note:
        Keep this.

    Returns:
        Text
    """
    assert tool_docs._description(doc) == "Do the thing.\n\nNote:\nKeep this."


def test_array_rules_are_shown():
    """Array limits and per-item constraints reach the reference (#148)."""
    schema = {
        "anyOf": [
            {
                "type": "array",
                "minItems": 1,
                "items": {"type": "integer", "exclusiveMinimum": 0},
            },
            {"type": "null"},
        ]
    }
    assert tool_docs._rules(schema) == "at least 1 item(s), each > 0"
    enum_items = {"type": "array", "items": {"enum": ["parent", "assignee"]}}
    assert tool_docs._rules(enum_items) == "each one of `parent`, `assignee`"


def _with_output(name: str, schema: dict):
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    tools[name] = tools[name].model_copy(update={"output_schema": schema})
    return tool_docs.render(tools)


def test_a_tool_with_an_output_schema_gets_an_output_table():
    """The table, from a schema with a field of every kind (the test area's)."""
    schema = asyncio.run(schema_of(ra.SampleList))
    text = _with_output("list_news", schema)
    before, rest = text.split("### `list_news`", 1)
    section, after = rest.split("\n### ", 1)
    assert "**Output** (`structuredContent`; every field is always present):" in section
    for row in (
        "| `items` | array of object | The samples on this page. |",
        "| `items[].id` | integer | Sample ID. |",
        "| `items[].owner` | object or null | Who owns it; null for nobody. |",
        "| `items[].owner.id` | integer or null | The resource's ID; null when the "
        "API key can't see the resource. |",
        "| `items[].tags` | array of string | Its tags; [] for none. |",
        "| `items[].due_date` | string (date) or null | When it is due; null when "
        "not set. |",
        "| `items[].updated_at` | string (date-time) or null | When it last changed. |",
        "| `page` | object | Where this page sits in the whole list. |",
        "| `page.next_offset` | integer or null | The offset to pass for the next "
        "page; null when there is no next page. |",
        "| `notices[].code` | string | What the notice is about, as a stable "
        "snake_case code. New codes may be added. |",
    ):
        assert row in section, row
    # Only that tool's section changes.
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    today = tool_docs.render(tools)
    assert today.startswith(before)
    assert today.endswith("\n### " + after)


def test_closed_sets_and_tools_without_a_schema():
    assert tool_docs._output(None) == ""
    assert tool_docs._output_type(
        {"type": "string", "enum": ["created", "updated"]}
    ) == ("string (one of `created`, `updated`)")
    assert tool_docs._output_type({"const": "x", "type": "string"}) == "string (`x`)"
    assert tool_docs._output_type({}) == "any"


def test_only_the_tools_with_an_output_schema_get_an_output_table():
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    docs = tool_docs.OUTPUT.read_text(encoding="utf-8")
    wrong = []
    for name, tool in tools.items():
        section = docs.split(f"### `{name}`", 1)[1].split("\n#", 1)[0]
        if ("**Output** (" in section) != bool(tool.output_schema):
            wrong.append(name)
    assert wrong == []
    assert any(tool.output_schema for tool in tools.values())
