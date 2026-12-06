"""The import rules of the output layers (ADR 0002, part 2). Network-free.

- ``results`` is the contract: it imports nothing else from op-mcp, so a diff
  there is a schema diff, unless it touches only hidden fields (ADR 0004).
- ``presentation`` renders results: it imports only ``results``.
- ``mapping`` builds results from HAL: it imports only ``results``,
  ``api.types`` and ``compat``.

Each package may import its own modules.
"""

import ast
from pathlib import Path

import pytest

import openproject_mcp

PACKAGE = Path(openproject_mcp.__file__).parent

ALLOWED = {
    "results": ("openproject_mcp.results",),
    "presentation": ("openproject_mcp.presentation", "openproject_mcp.results"),
    "mapping": (
        "openproject_mcp.mapping",
        "openproject_mcp.results",
        "openproject_mcp.api.types",
        "openproject_mcp.compat",
    ),
}


def imported(source: str, module: str) -> set[str]:
    """What ``source``, the module ``module``, imports from op-mcp: the
    dotted name of every module or name it imports, relative imports
    resolved."""
    names = set()
    package = module.rsplit(".", 1)[0]
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parent = (
                    package.rsplit(".", node.level - 1)[0]
                    if node.level > 1
                    else package
                )
                base = f"{parent}.{base}" if base else parent
            names.update(f"{base}.{alias.name}" for alias in node.names)
    return {name for name in names if name.split(".")[0] == "openproject_mcp"}


def _allowed(name: str, prefixes: tuple[str, ...]) -> bool:
    return any(name == p or name.startswith(p + ".") for p in prefixes)


def test_imports_are_resolved():
    source = "\n".join(
        [
            "import json",
            "import openproject_mcp.client",
            "from openproject_mcp import compat",
            "from openproject_mcp.api.types import Link",
            "from . import base",
            "from .base import Ref",
            "from ..tools import news",
        ]
    )
    assert imported(source, "openproject_mcp.mapping.news") == {
        "openproject_mcp.client",
        "openproject_mcp.compat",
        "openproject_mcp.api.types.Link",
        "openproject_mcp.mapping.base",
        "openproject_mcp.mapping.base.Ref",
        "openproject_mcp.tools.news",
    }


@pytest.mark.parametrize("layer", sorted(ALLOWED))
def test_a_layer_imports_only_what_it_may(layer):
    files = sorted((PACKAGE / layer).rglob("*.py"))
    assert files, f"openproject_mcp/{layer}/ is missing"
    wrong = []
    for path in files:
        parts = path.relative_to(PACKAGE.parent).with_suffix("").parts
        module = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        if parts[-1] == "__init__":
            module += ".__init__"  # relative imports resolve against the package
        for name in sorted(imported(path.read_text(), module)):
            if not _allowed(name, ALLOWED[layer]):
                wrong.append(f"{path.relative_to(PACKAGE)}: {name}")
    assert wrong == []
