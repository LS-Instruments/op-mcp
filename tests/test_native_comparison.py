"""What the texts say op-mcp has over OpenProject's own MCP server is true (#750).

docs/native-mcp.md sorts every op-mcp tool into one of two tables: "Only with
op-mcp", and "Tool by tool", the tools with a counterpart. These tests hold the
two to the registered tools (the tool snapshot), and the README and the site to
the first table. A new tool fails them until someone says which table it is in.

What OpenProject's server has can't be read here: its numbers carry the date
they were checked, and the six-monthly horizon check goes over them.
"""

import dataclasses
import html
import json
import re
from pathlib import Path

from tests.test_build_site import site

ROOT = Path(__file__).resolve().parent.parent
NATIVE = (ROOT / "docs" / "native-mcp.md").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
NATIVE_TOOLS = 25


def _snapshot() -> set[str]:
    path = ROOT / "tests" / "snapshots" / "tools_list.json"
    return {tool["name"] for tool in json.loads(path.read_text(encoding="utf-8"))}


def _rows(text: str) -> list[list[str]]:
    """The cells of a section's Markdown table, without its two head lines."""
    lines = [line for line in text.splitlines() if line.startswith("|")]
    return [[c.strip() for c in line.strip("|").split("|")] for line in lines[2:]]


def _section(title: str) -> str:
    return NATIVE.split(f"\n## {title}\n", 1)[1].split("\n## ", 1)[0]


def _names(cell: str) -> list[str]:
    return re.findall(r"`([a-z_]+)`", cell)


ONLY = _rows(_section("Only with op-mcp"))
ONLY_NAMES = [name for row in ONLY for name in _names(row[3])]
COUNTERPARTS = _rows(_section("Tool by tool"))


def test_every_tool_is_in_exactly_one_table():
    both = ONLY_NAMES + [name for row in COUNTERPARTS for name in _names(row[0])]
    assert sorted(both) == sorted(_snapshot())


def test_each_area_states_its_number_of_tools():
    for area, _, number, tools in ONLY:
        assert int(number) == len(_names(tools)), area


def test_op_mcp_covers_all_but_two_of_the_other_servers_tools():
    """All but the two that native-mcp.md names."""
    covered = {
        name
        for row in COUNTERPARTS
        for name in _names(re.sub(r"the `\w+` resource", "", row[1]))
    }
    missing = NATIVE.split("OpenProject's tools with no counterpart in op-mcp:", 1)[1]
    missing = set(_names(missing.split(".", 1)[0]))
    assert len(missing) == 2 and not missing & covered
    assert len(covered | missing) == NATIVE_TOOLS
    page = (ROOT / "landing" / "index.html").read_text(encoding="utf-8")
    for text in (NATIVE, README, page):
        said = f"has a counterpart for {len(covered)} of them"
        assert said in " ".join(text.split())


def test_the_texts_state_the_total():
    total = len(ONLY_NAMES)
    flat = " ".join(NATIVE.split())
    assert f"[{total} have no counterpart there]" in flat
    assert f"These {total} tools have no counterpart" in flat
    assert f"{total} of them [only with op-mcp]" in flat
    assert f"{len(_snapshot())} tools, {total} have no counterpart there" in README


def test_the_readmes_table_is_the_same():
    section = README.split("**Only with op-mcp:**", 1)[1].split("\n**Also only", 1)[0]
    *rows, total = _rows(section)
    assert rows == [row[:3] for row in ONLY]
    assert total == ["", "**Total**", f"**{len(ONLY_NAMES)}**"]


def test_the_sites_table_is_the_same(tmp_path):
    site.build(tmp_path / "site", site.read_facts(site.tree_reader()))
    page = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
    table = page.split('<table class="only-here">', 1)[1].split("</table>", 1)[0]
    rows = re.findall(
        r'<tr><th scope="row">(.*?)</th><td>(.*?)</td><td class="number">(\d+)</td>',
        html.unescape(table),
    )
    assert [[f"**{area}**", what, n] for area, what, n in rows] == [
        row[:3] for row in ONLY
    ]
    total = len(ONLY_NAMES)
    assert f'<td class="number">{total}</td></tr>' in table.split("<tfoot>", 1)[1]
    assert f"{total}</strong> of them not in OpenProject's own server" in page
    assert f"built-in MCP server, which has {NATIVE_TOOLS}." in " ".join(page.split())


def test_the_site_shows_only_what_the_release_has(tmp_path):
    """The deployed page takes its tools from the latest release."""
    facts = site.read_facts(site.tree_reader())
    older = dataclasses.replace(facts, tools=facts.tools - {"list_budgets"})
    values = site.values(older)
    assert values["only_budgets"] == "0"
    assert int(values["only_count"]) == len(ONLY_NAMES) - 1
    site.build(tmp_path / "site", older)
    page = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
    assert '<th scope="row">News</th>' in page
    assert '<th scope="row">Budgets</th>' not in page
