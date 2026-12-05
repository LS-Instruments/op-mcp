"""Check that text written for agents names only real tools (#183, #186).

The server instructions and the project-management skill name tools, their
parameters and some of their values (``sort_by="updated_at"``). A tool renamed
or removed in a later major would leave them pointing at nothing, so every
snake_case name in them must be a registered tool, a parameter, or an allowed
value of a parameter, and in ``tool(param=...)`` the parameter must be that
tool's. Full MCP tool names (``mcp__<server>__tool``) must use placeholders for
the client-specific prefix, and end in a registered tool.
"""

import re
from dataclasses import dataclass, field
from typing import Any

import openproject_mcp.server as server

# A snake_case name, optionally followed by "(arg, arg=value)".
_NAME = re.compile(r"\b([a-z]+(?:_[a-z]+)+)\b(?:\(([^)]*)\))?")
# A full MCP tool name, or a wildcard; its prefix is the client's
# (mcp__<server>__ in Claude).
_MCP_NAME = re.compile(r"\bmcp__[\w<>-]*__(\*|[a-z_]+)")
# A snake_case word, for the values in a call's arguments.
_WORD = re.compile(r"\b[a-z]+(?:_[a-z]+)+\b")
_PLACEHOLDER = re.compile(r"^mcp__(?:plugin_<plugin>_)?<server>__$")


@dataclass
class Tools:
    """Each tool's parameter names, and the string values parameters allow."""

    params: dict[str, set[str]]
    values: set[str] = field(default_factory=set)

    def is_known(self, name: str) -> bool:
        return (
            name in self.params
            or any(name in p for p in self.params.values())
            or name in self.values
        )


def _enum_values(schema: Any) -> set[str]:
    """Every string in an ``enum`` or ``const`` anywhere in a JSON schema."""
    found: set[str] = set()
    if isinstance(schema, dict):
        for key, value in schema.items():
            if key == "enum" and isinstance(value, list):
                found |= {v for v in value if isinstance(v, str)}
            elif key == "const" and isinstance(value, str):
                found.add(value)
            else:
                found |= _enum_values(value)
    elif isinstance(schema, list):
        for item in schema:
            found |= _enum_values(item)
    return found


async def registered_tools() -> Tools:
    tools = await server.mcp.get_tools()
    return Tools(
        params={
            name: set(tool.parameters.get("properties", {}))
            for name, tool in tools.items()
        },
        values=set().union(*(_enum_values(t.parameters) for t in tools.values())),
    )


def _problems(text: str, tools: Tools) -> list[tuple[int, str]]:
    """(offset, problem) for each stale name in ``text``."""
    found = []
    unknown = "not a tool, a parameter or a parameter's value"
    for match in _MCP_NAME.finditer(text):
        tool = match.group(1)
        prefix = match.group(0)[: -len(tool)]
        if not _PLACEHOLDER.match(prefix):
            found.append(
                (
                    match.start(),
                    f"{match.group(0)}: write the prefix as mcp__<server>__ "
                    "(or mcp__plugin_<plugin>_<server>__), not a client's",
                )
            )
        if tool != "*" and tool not in tools.params:
            found.append((match.start(), f"{match.group(0)}: no such tool"))

    # The MCP names are checked: blank them out, keeping the offsets, but keep
    # a registered tool's name, so its arguments are checked as for a short name.
    def _blank(m: re.Match[str]) -> str:
        keep = m.group(1) if m.group(1) in tools.params else ""
        return " " * (len(m.group(0)) - len(keep)) + keep

    text = _MCP_NAME.sub(_blank, text)
    for match in _NAME.finditer(text):
        name, args = match.group(1), match.group(2)
        if args is None:
            if not tools.is_known(name):
                found.append((match.start(), f"{name}: {unknown}"))
            continue
        if name not in tools.params:
            found.append((match.start(), f"{name}(...): no such tool"))
            continue
        offset = match.start(2)
        for part in args.split(","):
            arg, _, value = part.partition("=")
            if arg.strip() and arg.strip() not in tools.params[name]:
                at = offset + len(arg) - len(arg.lstrip())
                found.append((at, f"{name}({arg.strip()}): no such parameter"))
            for word in _WORD.finditer(value):
                if not tools.is_known(word.group(0)):
                    at = offset + len(arg) + 1 + word.start()
                    found.append((at, f"{word.group(0)}: {unknown}"))
            offset += len(part) + 1
    return sorted(found)


def stale_names(text: str, tools: Tools) -> list[str]:
    """What in ``text`` names a tool, parameter or value that doesn't exist."""
    return [problem for _, problem in _problems(text, tools)]


def stale_lines(text: str, tools: Tools, source: str) -> list[str]:
    """``stale_names`` as ``source:line: problem``."""
    return [
        f"{source}:{text.count(chr(10), 0, offset) + 1}: {problem}"
        for offset, problem in _problems(text, tools)
    ]
