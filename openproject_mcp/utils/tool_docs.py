"""Generate the tool reference (docs/tools.md) from the registered tools (issue #4).

The catalog is built from what an MCP client actually sees: each tool's
description (its docstring) and its JSON schema (names, types, limits,
defaults, descriptions). A test compares the committed file with a fresh
rendering, so the catalog can't drift from the code again.

    uv run python -m openproject_mcp.utils.tool_docs           # rewrite docs/tools.md
    uv run python -m openproject_mcp.utils.tool_docs --check   # exit 1 if it is out of date
"""

import asyncio
import inspect
import re
import sys
from pathlib import Path
from typing import Any

from openproject_mcp.instructions import INSTRUCTIONS

OUTPUT = Path(__file__).resolve().parent.parent.parent / "docs" / "tools.md"

# Module -> section title, in display order.
SECTIONS = {
    "connection": "Connection and permissions",
    "projects": "Projects",
    "work_packages": "Work packages",
    "hierarchy": "Work package hierarchy",
    "relations": "Relations",
    "time_entries": "Time tracking",
    "users": "Users and roles",
    "memberships": "Memberships",
    "versions": "Versions",
    "news": "News",
    "attachments": "Attachments",
    "sprints": "Sprints and backlog (OpenProject 17.3+)",
}

# FastMCP tag marking a tool outside semantic versioning (docs/versioning.md, #138).
EXPERIMENTAL = "experimental"

# Docstring sections that describe the Python function rather than the tool.
_DEV_SECTIONS = re.compile(
    r"^\s*(Args|Arguments|Returns|Raises|Examples?|Yields)\s*:\s*$"
)


def _description(text: str) -> str:
    """The docstring minus Args/Returns/Example sections, dedented."""
    out: list[str] = []
    skipping = False
    for line in inspect.cleandoc(text or "").splitlines():
        if _DEV_SECTIONS.match(line):
            skipping = True
            continue
        if skipping:
            # a section runs while lines are blank or indented
            if not line.strip() or line.startswith((" ", "\t")):
                continue
            skipping = False
        out.append(line.strip())
    text = "\n".join(out).strip()
    return re.sub(r"\n{3,}", "\n\n", text)


def _type(schema: dict[str, Any]) -> str:
    options = schema.get("anyOf") or [schema]
    names = []
    for option in options:
        kind = option.get("type")
        if kind == "null":
            continue
        if kind == "array":
            item = option.get("items", {}).get("type", "any")
            names.append(f"array of {item}")
        else:
            names.append(kind or "any")
    return " or ".join(names) or "any"


def _rules(schema: dict[str, Any]) -> str:
    merged: dict[str, Any] = {}
    for option in schema.get("anyOf") or [schema]:
        merged.update({k: v for k, v in option.items() if k != "type"})
    rules = []
    for key, text in (
        ("exclusiveMinimum", "> {}"),
        ("minimum", "≥ {}"),
        ("exclusiveMaximum", "< {}"),
        ("maximum", "≤ {}"),
        ("minLength", "min length {}"),
        ("maxLength", "max length {}"),
        ("minItems", "at least {} item(s)"),
        ("maxItems", "at most {} item(s)"),
    ):
        if key in merged:
            rules.append(text.format(merged[key]))
    if "enum" in merged:
        rules.append("one of " + ", ".join(f"`{v}`" for v in merged["enum"]))
    if isinstance(merged.get("items"), dict):  # constraints on each array item
        item_rules = _rules(merged["items"])
        if item_rules:
            rules.append(f"each {item_rules}")
    return ", ".join(rules)


def _cell(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ").strip()


def _parameters(schema: dict[str, Any]) -> str:
    properties = schema.get("properties") or {}
    if not properties:
        return "_No parameters._\n"
    required = set(schema.get("required") or [])
    rows = [
        "| Parameter | Type | Required | Default | Rules | Description |",
        "|---|---|---|---|---|---|",
    ]
    for name, prop in properties.items():
        default = (
            ""
            if name in required or "default" not in prop
            else f"`{prop['default']!r}`"
        )
        rows.append(
            f"| `{name}` | {_type(prop)} | {'yes' if name in required else 'no'} | "
            f"{_cell(default)} | {_cell(_rules(prop))} | {_cell(prop.get('description', ''))} |"
        )
    return "\n".join(rows) + "\n"


async def _tools() -> dict[str, Any]:
    import openproject_mcp.server as server  # imports every tool module

    return {t.name: t for t in await server.mcp.list_tools()}


def render(tools: dict[str, Any] | None = None) -> str:
    """The full docs/tools.md text."""
    tools = tools if tools is not None else asyncio.run(_tools())
    grouped: dict[str, list[Any]] = {}
    for tool in tools.values():
        module = tool.fn.__module__.rsplit(".", 1)[-1]
        grouped.setdefault(module, []).append(tool)
    unknown = sorted(set(grouped) - set(SECTIONS))
    if unknown:
        raise ValueError(
            f"add a section title for tool module(s): {', '.join(unknown)}"
        )

    lines = [
        "# Tool reference",
        "",
        "<!-- Generated by `uv run python -m openproject_mcp.utils.tool_docs` from the registered",
        "     tools. Do not edit by hand: change the tool's docstring or parameters. -->",
        "",
        f"The server offers **{len(tools)} tools**. Parameters are passed directly "
        "(flat), as listed in each table.",
        "",
        "Tool names, parameters and how failures are reported follow semantic "
        "versioning ([docs/versioning.md](versioning.md)). "
        "The tools return markdown text meant to be read, not parsed: its wording "
        "and layout may change in any release. A tool that fails raises an MCP "
        "error whose message starts with a category: `Invalid input:`, `Not found:`, "
        "`Access denied:`, `Conflict:`, `Unavailable:`, `Connection failed:`, "
        "`OpenProject server error:`, `OpenProject error:` or `Internal error:`. "
        "Tools marked *experimental* may change or go away in a minor release.",
        "",
        "- [Server instructions](#server-instructions)",
    ]
    for module, title in SECTIONS.items():
        if module in grouped:
            anchor = re.sub(r"[^a-z0-9 -]", "", title.lower()).replace(" ", "-")
            lines.append(f"- [{title}](#{anchor}) ({len(grouped[module])})")
    lines += [
        "",
        "## Server instructions",
        "",
        "The server sends these instructions to every MCP client when it "
        "connects, so the model knows OpenProject's behaviour across tools. "
        "Like the descriptions, they are not part of the semantic-versioning "
        "contract.",
        "",
        "```text",
        INSTRUCTIONS.rstrip(),
        "```",
        "",
    ]
    for module, title in SECTIONS.items():
        if module not in grouped:
            continue
        lines += [f"## {title}", ""]
        for tool in sorted(grouped[module], key=lambda t: t.name):
            marker = " *(experimental)*" if EXPERIMENTAL in tool.tags else ""
            lines += [
                f"### `{tool.name}`{marker}",
                "",
                _description(tool.description),
                "",
                _parameters(tool.parameters),
            ]
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    text = render()
    if "--check" in argv:
        if not OUTPUT.exists() or OUTPUT.read_text() != text:
            print(
                f"{OUTPUT} is out of date; run: uv run python -m openproject_mcp.utils.tool_docs"
            )
            return 1
        print(f"{OUTPUT} is up to date")
        return 0
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(text)
    print(f"wrote {OUTPUT} ({text.count('### `')} tools)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
