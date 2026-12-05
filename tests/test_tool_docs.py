"""docs/tools.md is generated from the registered tools and must stay current (issue #4)."""

import asyncio

import openproject_mcp.server as server
from openproject_mcp.utils import tool_docs


def test_committed_tool_reference_is_current():
    expected = tool_docs.render()
    actual = tool_docs.OUTPUT.read_text()
    assert actual == expected, (
        "docs/tools.md is out of date: run `uv run python -m openproject_mcp.utils.tool_docs` "
        "and commit the result"
    )


def test_every_tool_is_documented_once():
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    text = tool_docs.OUTPUT.read_text()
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
    text = tool_docs.OUTPUT.read_text()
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
