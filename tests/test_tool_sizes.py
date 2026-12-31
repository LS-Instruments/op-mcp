"""The tools/list size report, openproject_mcp/utils/tool_sizes.py (#322).

It measures and reports only: no budget, so nothing here fails on a size. The
budgets come with #292.
"""

import json
import subprocess
import sys

import pytest
from fastmcp import FastMCP
from pydantic import BaseModel
from system_env import SYSTEM_ENV

import openproject_mcp.server as server
from openproject_mcp.instructions import INSTRUCTIONS
from openproject_mcp.utils import tool_sizes

BOTH = pytest.mark.parametrize("era", tool_sizes.ERAS)


class _Result(BaseModel):
    id: int
    name: str


def _small_server() -> FastMCP:
    """Two tools: one with an output schema, one without."""
    app = FastMCP("sizes", instructions="Be brief.")

    @app.tool(output_schema=None)
    def plain(x: int) -> str:
        """Plain text."""
        return str(x)

    @app.tool
    def typed(x: int) -> _Result:
        """A typed result."""
        return _Result(id=x, name="n")

    return app


@BOTH
async def test_the_report_measures_every_tool_of_op_mcp(era):
    report = await tool_sizes.measure(era)
    names = {t.name for t in report.tools}
    assert names == {t.name for t in await server.mcp.list_tools()}
    assert report.era == era
    assert (
        report.protocol_version == {"auto": "2026-07-28", "legacy": "2025-11-25"}[era]
    )
    assert report.instructions == len(INSTRUCTIONS)
    for size in report.tools:
        assert size.entry > size.description + size.input_schema + size.output_schema
    entries = [t.entry for t in report.tools]
    assert entries == sorted(entries, reverse=True)


async def test_the_totals_are_the_sums():
    report = await tool_sizes.measure()
    totals = report.totals
    assert totals.name == "total"
    for field in ("entry", "description", "input_schema", "output_schema"):
        assert getattr(totals, field) == sum(getattr(t, field) for t in report.tools)


@BOTH
async def test_an_output_schema_is_measured_and_its_absence_is_zero(era):
    report = await tool_sizes.measure(era, _small_server())
    sizes = {t.name: t for t in report.tools}
    assert sizes["plain"].output_schema == 0
    assert sizes["typed"].output_schema > 0
    assert sizes["typed"].description == len("A typed result.")
    assert report.instructions == len("Be brief.")


async def test_both_eras_give_the_same_sizes():
    auto = await tool_sizes.measure("auto")
    legacy = await tool_sizes.measure("legacy")
    assert auto.tools == legacy.tools
    assert auto.totals == legacy.totals
    assert auto.instructions == legacy.instructions


def test_the_entry_is_compact_json_without_nulls():
    """An entry is measured as the mcp SDK sends it: by alias, no null fields."""

    class Tool(BaseModel):
        name: str = "t"
        description: str | None = None
        inputSchema: dict = {"type": "object"}  # the wire name
        outputSchema: dict | None = None

    size = tool_sizes.measure_tool(Tool())
    assert size.entry == len('{"inputSchema":{"type":"object"},"name":"t"}')
    assert (size.description, size.output_schema) == (0, 0)
    assert size.input_schema == len('{"type":"object"}')


def test_markdown_output(capsys):
    assert tool_sizes.main([]) == 0
    out = capsys.readouterr().out
    report_tools = out.count("\n| `")
    assert out.startswith("## tools/list size\n")
    assert "| Tool | Entry | Description | inputSchema | outputSchema |" in out
    assert f"**Total ({report_tools} tools)**" in out
    assert "#292" in out
    assert f"Server instructions: {len(INSTRUCTIONS):,} of the 4,096" in out


def test_it_runs_as_a_module(tmp_path):
    """As CI runs it, with no settings: no OpenProject variables, no .env."""
    done = subprocess.run(
        [sys.executable, "-m", "openproject_mcp.utils.tool_sizes"],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=tmp_path,
        env={**SYSTEM_ENV, "PATH": "", "FASTMCP_MCP_CAMELCASE_COMPAT": "false"},
        encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    assert "**Total (" in done.stdout


def test_json_output_parses(capsys):
    assert tool_sizes.main(["--era", "legacy", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["era"] == "legacy"
    assert data["protocol_version"] == "2025-11-25"
    assert data["instructions"] == {"chars": len(INSTRUCTIONS), "cutoff": 4096}
    assert data["totals"]["entry"] == sum(t["entry"] for t in data["tools"])
    assert set(data["tools"][0]) == {
        "name",
        "entry",
        "description",
        "input_schema",
        "output_schema",
    }


def test_instructions_over_the_cutoff_are_flagged():
    report = tool_sizes.Report("auto", "2026-07-28", [], 4100)
    assert "**4 over**" in tool_sizes.to_markdown(report)


@BOTH
async def test_the_report_never_uses_the_openproject_client(era, monkeypatch):
    """Any attribute of the stand-in client is recorded, even one whose
    RuntimeError the server would catch."""
    used: list[str] = []

    def record(self, name):
        used.append(name)
        raise RuntimeError(f"tool_sizes used the OpenProject client (.{name})")

    monkeypatch.setattr(tool_sizes._NoClient, "__getattr__", record)
    report = await tool_sizes.measure(era)
    assert report.tools
    assert used == []


async def test_the_stand_in_client_raises_if_used():
    await tool_sizes._NoClient().aclose()
    with pytest.raises(RuntimeError, match="OpenProject client"):
        tool_sizes._NoClient().get_project  # noqa: B018
