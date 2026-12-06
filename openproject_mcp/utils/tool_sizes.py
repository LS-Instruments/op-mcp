"""Report how big tools/list is, tool by tool, as MCP clients receive it (#322).

Every tool the server lists goes into a model's context, so the size of
``tools/list`` is a cost each session pays (ADR 0001 gap 3.15; ADR 0002,
"Size"). This report measures it; it sets no budget. The budgets for
``tools/list`` and for tool results come with #292.

The tools are listed through an in-memory MCP client on a new server, in the
protocol era asked for, and each is measured as it goes on the wire: the JSON
of its entry by alias, without the fields that are null (the mcp SDK sends
results that way), compact. For each tool the report gives the characters of

- the whole entry (name, title, description, schemas, annotations, ``_meta``);
- the description, as text;
- the input schema and the output schema, as compact JSON (0 without one);

and their totals, plus the length of the server instructions against the
4,096 characters Claude Code keeps of them.

Characters are a proxy for tokens: how many tokens a model counts depends on
its tokenizer, and JSON punctuation tokenizes differently from prose. Use the
numbers to compare tools and to follow the trend, not as token counts.

Listing tools makes no OpenProject call, so no OpenProject, network or
settings are needed.

    uv run python -m openproject_mcp.utils.tool_sizes                # Markdown table
    uv run python -m openproject_mcp.utils.tool_sizes --era legacy   # 2025-11-25 era
    uv run python -m openproject_mcp.utils.tool_sizes --json         # JSON
"""

import argparse
import asyncio
import json
import sys
from dataclasses import asdict, dataclass
from typing import Any, Literal, cast

from fastmcp import Client, FastMCP

from openproject_mcp.client import OpenProjectClient

Era = Literal["auto", "legacy"]
ERAS: tuple[Era, ...] = ("auto", "legacy")

# Claude Code keeps this many characters of a server's instructions (ADR 0001
# gap 3.15).
INSTRUCTIONS_CUTOFF = 4096


@dataclass(frozen=True)
class ToolSize:
    """One tool's characters on the wire; ``name`` is "total" for the totals."""

    name: str
    entry: int
    description: int
    input_schema: int
    output_schema: int


@dataclass(frozen=True)
class Report:
    era: str
    protocol_version: str
    tools: list[ToolSize]  # largest entry first
    instructions: int

    @property
    def totals(self) -> ToolSize:
        return ToolSize(
            name="total",
            entry=sum(t.entry for t in self.tools),
            description=sum(t.description for t in self.tools),
            input_schema=sum(t.input_schema for t in self.tools),
            output_schema=sum(t.output_schema for t in self.tools),
        )


class _NoClient:
    """The server's OpenProject client here: listing tools never uses it."""

    async def aclose(self) -> None:
        pass

    def __getattr__(self, name: str) -> Any:
        raise RuntimeError(f"tool_sizes used the OpenProject client (.{name})")


def _chars(value: Any) -> int:
    """Characters of ``value`` as compact JSON."""
    return len(
        json.dumps(value, separators=(",", ":"), ensure_ascii=False, sort_keys=True)
    )


def measure_tool(tool: Any) -> ToolSize:
    """``tool`` (an mcp ``Tool`` from ``tools/list``) measured as sent."""
    entry: dict[str, Any] = tool.model_dump(
        mode="json", by_alias=True, exclude_none=True
    )
    output = entry.get("outputSchema")
    return ToolSize(
        name=entry["name"],
        entry=_chars(entry),
        description=len(entry.get("description") or ""),
        input_schema=_chars(entry["inputSchema"]),
        output_schema=0 if output is None else _chars(output),
    )


async def measure(era: Era = "auto", server: FastMCP | None = None) -> Report:
    """List ``server``'s tools (default: a new op-mcp server) in ``era`` and
    measure them."""
    if server is None:
        from openproject_mcp.server import create_server

        server = create_server(client=cast(OpenProjectClient, _NoClient()))
    async with Client(server, mode=era) as client:
        tools = await client.list_tools()
        protocol_version = str(client.protocol_version)
        instructions = client.instructions or ""
    sizes = sorted(
        (measure_tool(tool) for tool in tools), key=lambda t: (-t.entry, t.name)
    )
    return Report(era, protocol_version, sizes, len(instructions))


def to_json(report: Report) -> str:
    return json.dumps(
        {
            "era": report.era,
            "protocol_version": report.protocol_version,
            "tools": [asdict(t) for t in report.tools],
            "totals": asdict(report.totals),
            "instructions": {
                "chars": report.instructions,
                "cutoff": INSTRUCTIONS_CUTOFF,
            },
        },
        indent=2,
    )


def to_markdown(report: Report) -> str:
    def row(size: ToolSize, name: str) -> str:
        numbers = (
            size.entry,
            size.description,
            size.input_schema,
            size.output_schema,
        )
        return f"| {name} | " + " | ".join(f"{n:,}" for n in numbers) + " |"

    totals = report.totals
    left = INSTRUCTIONS_CUTOFF - report.instructions
    room = f"{left:,} left" if left >= 0 else f"**{-left:,} over**"
    lines = [
        "## tools/list size",
        "",
        f"{len(report.tools)} tools in the {report.era} era "
        f"({report.protocol_version}), as clients receive them: compact JSON "
        "without null fields. Characters are a proxy for tokens. No budget yet: "
        "the budgets come with #292.",
        "",
        "| Tool | Entry | Description | inputSchema | outputSchema |",
        "|---|---:|---:|---:|---:|",
        *(row(t, f"`{t.name}`") for t in report.tools),
        row(totals, f"**Total ({len(report.tools)} tools)**"),
        "",
        f"Server instructions: {report.instructions:,} of the "
        f"{INSTRUCTIONS_CUTOFF:,} characters Claude Code keeps ({room}).",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m openproject_mcp.utils.tool_sizes",
        description="Report the size of tools/list, tool by tool (#322).",
    )
    parser.add_argument(
        "--era",
        choices=ERAS,
        default="auto",
        help="the protocol era of the in-memory client: auto (2026-07-28, "
        "the default) or legacy (2025-11-25)",
    )
    parser.add_argument(
        "--json", action="store_true", help="print JSON instead of Markdown"
    )
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    report = asyncio.run(measure(args.era))
    sys.stdout.write(to_json(report) + "\n" if args.json else to_markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
