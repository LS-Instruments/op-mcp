"""Every tool is registered the one way: through its module's AREA (#274).

Area.tool is what keeps the descriptions whole, the titles pinned and the
errors categorised before fastmcp logs them; a tool registered any other way
would skip all of that. AREAS decides what clients list, in which order.
"""

import ast
import importlib
import inspect
from pathlib import Path

import openproject_mcp.server as server
from openproject_mcp.registry import Area
from openproject_mcp.tools import AREAS

TOOLS = Path(__file__).resolve().parent.parent / "openproject_mcp" / "tools"
MODULES = sorted(p.stem for p in TOOLS.glob("*.py") if p.stem != "__init__")


def _module(name: str):
    return importlib.import_module(f"openproject_mcp.tools.{name}")


def test_every_tools_module_is_an_area_in_areas():
    for name in MODULES:
        area = getattr(_module(name), "AREA", None)
        assert isinstance(area, Area), f"tools/{name}.py defines no AREA"
        assert area.name == name
        assert any(a is area for a in AREAS), f"add {name}.AREA to AREAS"
    assert sorted(area.name for area in AREAS) == MODULES  # each once


def test_each_area_holds_its_own_modules_tools():
    for area in AREAS:
        assert area.tools, f"{area.name} has no tools"
        for fn in area.tools:
            assert fn.__module__ == f"openproject_mcp.tools.{area.name}", fn


def test_tool_names_are_unique_across_areas():
    """fastmcp only warns when two providers list the same name."""
    names = [fn.__name__ for area in AREAS for fn in area.tools]
    assert len(names) == len(set(names)), sorted(
        n for n in set(names) if names.count(n) > 1
    )


async def test_every_listed_tool_was_built_by_the_helper():
    built = [fn for area in AREAS for fn in area.tools]
    listed = await server.mcp.list_tools()
    assert [tool.name for tool in listed] == [fn.__name__ for fn in built]
    for tool, fn in zip(listed, built, strict=True):
        assert tool.fn is fn, tool.name
        assert tool.description == inspect.getdoc(fn), tool.name


def test_tools_are_decorated_with_their_areas_tool_only():
    """No @mcp.tool, @provider.tool or second registration: every function
    decorated with a ``.tool`` decorator uses ``AREA.tool(...)``."""
    offenders = []
    for name in MODULES:
        tree = ast.parse((TOOLS / f"{name}.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for decorator in node.decorator_list:
                target = (
                    decorator.func if isinstance(decorator, ast.Call) else decorator
                )
                if not (isinstance(target, ast.Attribute) and target.attr == "tool"):
                    continue
                if not (
                    isinstance(decorator, ast.Call)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "AREA"
                ):
                    offenders.append(f"{name}.py:{node.lineno} {node.name}")
    assert offenders == []
