"""The checks every published output schema passes (ADR 0002, parts 5 and 6),
shared by tests/test_tool_contract.py (op-mcp's tools),
tests/test_result_tools.py (the test area) and tests/test_result_samples.py.
"""

import copy
import json
import re
from collections.abc import Iterator
from typing import Any

from fastmcp import Client, FastMCP

# fastmcp's Client modes and the protocol version each negotiates: the
# 2026-07-28 era, and the legacy handshake (initialize), which offers
# 2025-11-25.
ERAS = {"auto": "2026-07-28", "legacy": "2025-11-25"}

SNAKE_CASE = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")


def _schemas(schema: dict[str, Any], path: str = "$") -> Iterator[tuple[str, Any]]:
    """Every subschema of ``schema``, with where it is (``$.items[].owner``)."""
    yield path, schema
    for name, sub in (schema.get("properties") or {}).items():
        yield from _schemas(sub, f"{path}.{name}")
    if isinstance(schema.get("items"), dict):
        yield from _schemas(schema["items"], f"{path}[]")
    if isinstance(schema.get("additionalProperties"), dict):
        yield from _schemas(schema["additionalProperties"], f"{path}{{}}")
    for key in ("anyOf", "oneOf", "allOf", "prefixItems"):
        for sub in schema.get(key) or []:
            yield from _schemas(sub, path)
    for name, sub in (schema.get("$defs") or {}).items():
        yield from _schemas(sub, f"$defs.{name}")


def closed(schema: dict[str, Any]) -> dict[str, Any]:
    """A copy of ``schema`` with every object closed
    (``additionalProperties: false``), so a payload validates against it only
    if it has no key the schema doesn't publish, at any depth (ADR 0004, G2).
    The published schemas stay open (ADR 0002, part 5); only tests close them.
    """
    copied = copy.deepcopy(schema)
    for _, node in _schemas(copied):
        if isinstance(node, dict) and (
            node.get("type") == "object" or "properties" in node
        ):
            node["additionalProperties"] = False
    return copied


def schema_violations(schema: dict[str, Any] | None) -> list[str]:
    """What is wrong with a listed output schema, or [] (ADR 0002, part 6):

    - the root is an object (never wrapped by fastmcp as {"result": ...});
    - nowhere ``x-fastmcp-wrap-result``, ``additionalProperties: false``,
      ``$ref``/``$defs`` or ``title``;
    - every property is required, described and snake_case.
    """
    if not schema:
        return ["no output schema"]
    found = []
    if schema.get("type") != "object":
        found.append(f"$: the root is {schema.get('type')!r}, not an object")
    for path, node in _schemas(schema):
        if not isinstance(node, dict):
            found.append(f"{path}: not a schema")
            continue
        for key in node:
            if key.startswith("x-fastmcp"):
                found.append(f"{path}: {key}")
        if node.get("additionalProperties") is False:
            found.append(f"{path}: additionalProperties: false")
        for key in ("$ref", "$defs", "title"):
            if key in node:
                found.append(f"{path}: {key}")
        properties = node.get("properties") or {}
        missing = sorted(set(properties) - set(node.get("required") or []))
        if missing:
            found.append(f"{path}: not required: {', '.join(missing)}")
        for name, sub in properties.items():
            if not SNAKE_CASE.match(name):
                found.append(f"{path}.{name}: not snake_case")
            if not (isinstance(sub, dict) and sub.get("description")):
                found.append(f"{path}.{name}: no description")
    return found


def listing(tools: list[Any]) -> str:
    """A tools/list as comparable JSON (key order differs between eras)."""
    return json.dumps(
        [tool.model_dump(mode="json", by_alias=True) for tool in tools],
        sort_keys=True,
        indent=1,
    )


async def schema_of(returns: Any) -> dict[str, Any] | None:
    """The output schema a client lists for a tool whose function returns
    ``returns``: fastmcp's inference, as for op-mcp's tools."""
    app = FastMCP("schema")

    async def tool() -> None:
        """A tool."""

    tool.__annotations__["return"] = returns
    app.tool(tool)
    async with Client(app) as client:
        return (await client.list_tools())[0].output_schema
