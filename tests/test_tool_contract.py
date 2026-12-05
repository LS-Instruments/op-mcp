"""What every tool publishes, beyond its name and parameters (issue #147).

The tools return markdown text: that text is their only output. FastMCP
infers an outputSchema ``{result: string}`` from a ``-> str`` return and then
duplicates the text into ``structuredContent``. Published that way, the
wrapper would be part of the frozen interface (#52), so every tool is
registered without one (``Area.tool`` sets ``output_schema=None`` for a
``-> str`` tool). A real schema can be added per tool
later, which is an additive change.
"""

from fastmcp import Client

from openproject_mcp.server import mcp
from openproject_mcp.utils.tool_docs import EXPERIMENTAL, render


async def test_no_tool_publishes_an_output_schema():
    tools = {t.name: t for t in await mcp.list_tools()}
    assert tools, "no tools registered"
    with_schema = sorted(name for name, tool in tools.items() if tool.output_schema)
    assert with_schema == [], (
        "tools returning str publish no output schema (registry.Area.tool): "
        + ", ".join(with_schema)
    )


async def test_clients_see_no_output_schema():
    async with Client(mcp) as client:
        listed = await client.list_tools()
    assert listed
    assert [t.name for t in listed if t.output_schema is not None] == []


async def test_experimental_tools_say_so_where_clients_look():
    """Experimental tools are outside semantic versioning (docs/versioning.md, #138):
    the tag marks them in docs/tools.md, the description tells the client."""
    tools = {t.name: t for t in await mcp.list_tools()}
    experimental = {n: t for n, t in tools.items() if EXPERIMENTAL in t.tags}
    for name, tool in experimental.items():
        assert (tool.description or "").startswith("Experimental"), name
    rendered = render(tools)
    for name in experimental:
        assert f"### `{name}` *(experimental)*" in rendered
    stable = sorted(set(tools) - set(experimental))
    assert all(f"### `{name}`\n" in rendered for name in stable)


async def test_the_reference_marks_a_tool_tagged_experimental():
    """No tool is experimental since the weekly report went (#224); the marker
    in docs/tools.md must still work for the next one."""
    tools = {t.name: t for t in await mcp.list_tools()}
    tagged = tools["test_connection"].model_copy(update={"tags": {EXPERIMENTAL}})
    rendered = render({**tools, "test_connection": tagged})
    assert "### `test_connection` *(experimental)*" in rendered
    assert "### `list_projects`\n" in rendered


async def test_every_parameter_has_a_description():
    """Descriptions are what an agent reads to call a tool right (#148)."""
    tools = {t.name: t for t in await mcp.list_tools()}
    missing = sorted(
        f"{name}.{param}"
        for name, tool in tools.items()
        for param, schema in (tool.parameters.get("properties") or {}).items()
        if not schema.get("description")
    )
    assert missing == []


def _expected_hints(name: str) -> dict:
    if name.startswith(("get_", "list_", "search_")) or name in (
        "test_connection",
        "check_permissions",
    ):
        return {"readOnlyHint": True}
    if name.startswith("delete_"):
        return {"readOnlyHint": False, "destructiveHint": True}
    if name.startswith(("create_", "add_", "upload_")):
        return {"readOnlyHint": False, "destructiveHint": False}
    return {}  # update_*, download_* (may write a local file): no claim


async def test_tools_say_whether_they_change_anything():
    """readOnlyHint / destructiveHint by kind of tool (#148)."""
    tools = {t.name: t for t in await mcp.list_tools()}
    wrong = {}
    for name, tool in tools.items():
        hints = (
            tool.annotations.model_dump(by_alias=True, exclude_none=True)
            if tool.annotations
            else {}
        )
        hints = {
            k: v for k, v in hints.items() if k in ("readOnlyHint", "destructiveHint")
        }
        if hints != _expected_hints(name):
            wrong[name] = hints
    assert wrong == {}
