"""docs/tools.md is generated from the registered tools and must stay current (issue #4)."""

import asyncio

import src.server as server
from src.utils import tool_docs


def test_committed_tool_reference_is_current():
    expected = tool_docs.render()
    actual = tool_docs.OUTPUT.read_text()
    assert actual == expected, (
        "docs/tools.md is out of date: run `uv run python -m src.utils.tool_docs` "
        "and commit the result"
    )


def test_every_tool_is_documented_once():
    tools = asyncio.run(server.mcp.get_tools())
    text = tool_docs.OUTPUT.read_text()
    for name in tools:
        assert text.count(f"### `{name}`") == 1, name
    assert f"**{len(tools)} tools**" in text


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
