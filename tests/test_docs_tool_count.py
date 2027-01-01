"""Every hand-written count of op-mcp's tools matches the registered tools (#628).

The README and the docs once said 55 tools when the server registered 62.
The source of truth is the tool snapshot, tests/snapshots/tools_list.json,
the same one the site counts from (tests/test_build_site.py). This test finds
every "N tools" in the user-facing docs and fails when a number is not the
snapshot's, so a new tool fails CI until the text is updated.

Counts that are not op-mcp's, such as OpenProject's own MCP server's 25
tools, are listed in OTHER_COUNTS by the words around them; an entry that no
longer matches anything fails too, so the list can't hide a stale number.
The decision records (docs/adr/) and the changelog are dated records of
their time and are not checked.
"""

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL_COUNT = len(
    json.loads(
        (ROOT / "tests" / "snapshots" / "tools_list.json").read_text(encoding="utf-8")
    )
)

# The files a reader sees: the README, the docs, the site, the plugin, the
# extension and the candidate guide's templates.
SCANNED = sorted(
    {
        ROOT / "README.md",
        *(ROOT / "docs").glob("*.md"),
        *(ROOT / "landing").rglob("*.html"),
        *(ROOT / "plugins").rglob("*.md"),
        *(ROOT / "plugins").rglob("*.json"),
        ROOT / "bundle" / "manifest.json",
        *(ROOT / "scripts" / "release_candidate_guide").glob("*.md"),
    }
)

# "N tools", "**N tools**", "N MCP tools", across a line break too; not a
# step number such as the candidate guide's "2.11 tools listed once".
COUNT = re.compile(r"(?<![\w.])(\d+)\**\s+(?:MCP\s+)?tools\b", re.IGNORECASE)

# Counts that are not op-mcp's: (file, a pattern that matches the count in
# its words). Each must match at least once.
OTHER_COUNTS = [
    # OpenProject's own MCP server.
    ("README.md", r"has (25) tools"),
    ("landing/index.html", r"has (25) tools"),
    ("docs/native-mcp.md", r"server has (25) tools"),
    ("docs/native-mcp.md", r"\*\*Tools\.\*\* (25) tools and 11 resources"),
    ("docs/native-mcp.md", r"no prompts: (21) tools in the core"),
    # op-mcp's tools with no counterpart there; tests/test_native_comparison.py
    # holds this number to the table.
    ("docs/native-mcp.md", r"These (\d+) tools have no counterpart"),
]


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _exempt(path: Path) -> set[int]:
    """The offsets of the counts in a file that are not op-mcp's."""
    text = _text(path)
    return {
        match.start(1)
        for name, pattern in OTHER_COUNTS
        if name == _rel(path)
        for match in re.finditer(pattern, text)
    }


def test_the_snapshot_has_tools():
    assert TOOL_COUNT > 0


@pytest.mark.parametrize("path", SCANNED, ids=_rel)
def test_every_hand_written_tool_count_is_the_real_one(path):
    text = _text(path)
    exempt = _exempt(path)
    wrong = [
        f"{_rel(path)}:{text.count(chr(10), 0, match.start()) + 1}: "
        f"{' '.join(match[0].split())!r}"
        for match in COUNT.finditer(text)
        if match.start(1) not in exempt and int(match[1]) != TOOL_COUNT
    ]
    assert wrong == [], (
        f"op-mcp registers {TOOL_COUNT} tools (tests/snapshots/tools_list.json); "
        "update these counts, or add a count that is not op-mcp's to OTHER_COUNTS"
    )


@pytest.mark.parametrize(("name", "pattern"), OTHER_COUNTS)
def test_every_other_count_is_still_there(name, pattern):
    """A stale entry would let a wrong op-mcp count through unnoticed."""
    assert re.search(pattern, _text(ROOT / name)), (
        f"{name} no longer says {pattern!r}: update OTHER_COUNTS"
    )


def test_the_scan_finds_the_known_counts():
    """The pattern still sees the README's two counts and native-mcp.md's."""
    found = {
        (_rel(path), int(match[1]))
        for path in SCANNED
        for match in COUNT.finditer(_text(path))
    }
    assert ("README.md", TOOL_COUNT) in found
    assert ("README.md", 25) in found
    assert ("docs/native-mcp.md", TOOL_COUNT) in found


def test_the_candidate_guide_reads_the_count_from_the_readme():
    """scripts/release_candidate_guide.py takes the count for its step 2.11
    from the README's "gives Claude N tools"; the phrase must stay."""
    spec = importlib.util.spec_from_file_location(
        "_test_tool_count_release_candidate_guide",
        ROOT / "scripts" / "release_candidate_guide.py",
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    assert module.tool_count(_text(ROOT / "README.md")) == str(TOOL_COUNT)
