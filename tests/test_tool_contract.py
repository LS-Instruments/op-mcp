"""What every tool publishes, beyond its name and parameters (issue #147).

The tools return markdown text: that text is their only output. FastMCP
infers an outputSchema ``{result: string}`` from a ``-> str`` return and then
duplicates the text into ``structuredContent``. Published that way, the
wrapper would be part of the frozen interface (#52), so every tool is
registered with ``output_schema=None``. A real schema can be added per tool
later, which is an additive change.
"""

from fastmcp import Client

from openproject_mcp.server import mcp
from openproject_mcp.utils.tool_docs import EXPERIMENTAL, render


async def test_no_tool_publishes_an_output_schema():
    tools = await mcp.get_tools()
    assert tools, "no tools registered"
    with_schema = sorted(name for name, tool in tools.items() if tool.output_schema)
    assert with_schema == [], (
        "register tools with @mcp.tool(output_schema=None): " + ", ".join(with_schema)
    )


async def test_clients_see_no_output_schema():
    async with Client(mcp) as client:
        listed = await client.list_tools()
    assert listed
    assert [t.name for t in listed if t.outputSchema is not None] == []


async def test_experimental_tools_say_so_where_clients_look():
    """Experimental tools are outside semantic versioning (ROADMAP §4a, #138):
    the tag marks them in docs/tools.md, the description tells the client."""
    tools = await mcp.get_tools()
    experimental = {n: t for n, t in tools.items() if EXPERIMENTAL in t.tags}
    assert experimental, "the weekly report tools are experimental"
    for name, tool in experimental.items():
        assert (tool.description or "").startswith("Experimental"), name
    rendered = render(tools)
    for name in experimental:
        assert f"### `{name}` *(experimental)*" in rendered
    stable = sorted(set(tools) - set(experimental))
    assert all(f"### `{name}`\n" in rendered for name in stable)
