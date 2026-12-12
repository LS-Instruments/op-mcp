"""The docs and site tests on their own (#542).

A pytest plugin, loaded by tests/conftest.py. With ``--docs-only``, a run
keeps only the test modules whose code names a documentation, site or
Markdown path (``reads_docs``), and deselects the rest:

    uv run pytest --docs-only

CI runs only these when a pull request changes nothing but such files
(ci.yml, "Unit tests (current era)"; the paths are DOCS_ONLY_PATTERNS). A
change to docs and the site can't break the server, but it can break a test
that reads those files: the site build, the links, the generated docs checked
against the code, the skill's and the records' checks.

The group is found, not listed, so a new test that reads docs joins it on
its own. A test module is in it when a string in its code, not in a
docstring, names such a path: "docs" or "landing" (a path built with
``/``), a path under ``docs/`` or ``landing/``, or a Markdown file
(``.md``); or when a local module it imports directly does (a test helper
such as tests/parity.py, a script, or a module of the package such as
openproject_mcp/utils/compat_docs.py, which rewrites docs/compatibility.md).
Only direct imports count: following them further would pull in the whole
suite through the server, whose attachment tools name ``.md`` as a text
type. A temporary file with such a name pulls a module in too; that only
makes the group larger. tests/test_docs_only.py checks that the known docs
tests are found.
"""

import ast
import functools
import re
from pathlib import Path

import pytest

# A pull request whose every changed path matches one of these runs only the
# docs and site tests (ci.yml's unit-changes job passes the same list to
# changes.yml; tests/test_docs_only.py checks they agree). The two test
# files are the group's core: a change to them alone needs no other test.
DOCS_ONLY_PATTERNS = (
    r"^docs/",
    r"^landing/",
    r"\.md$",
    r"^tests/test_(build_site|docs_links)\.py$",
)

_DOCS_STRING = re.compile(r"^(docs|landing)(/|$)|\.md\b")
TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent


def _docstrings(tree: ast.AST) -> set[int]:
    """The ids of the docstring nodes of a module and its classes and functions."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(
            node,
            (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
        ):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                found.add(id(body[0].value))
    return found


def names_docs(source: str) -> bool:
    """Whether a module's code, not its docstrings, names a docs or site path."""
    tree = ast.parse(source)
    docstrings = _docstrings(tree)
    return any(
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
        and _DOCS_STRING.search(node.value.strip())
        for node in ast.walk(tree)
    )


def _local_module(dotted: str) -> Path | None:
    """The repository file a dotted import names: a test helper, a script or
    a module of the package; None for anything else."""
    parts = dotted.split(".")
    for base in (TESTS, ROOT / "scripts", ROOT):
        path = base.joinpath(*parts)
        for candidate in (path.with_suffix(".py"), path / "__init__.py"):
            if candidate.is_file():
                return candidate
    return None


def _imports(tree: ast.AST) -> set[Path]:
    """The local modules a module imports directly."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            # "from a.b import c" may import the module a.b.c, or a name of a.b.
            names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        else:
            continue
        found.update(p for name in names if (p := _local_module(name)) is not None)
    return found


@functools.cache
def _module_names_docs(path: Path) -> bool:
    return names_docs(path.read_text(encoding="utf-8"))


def reads_docs(path: Path) -> bool:
    """Whether a test module is in the docs group: it, or a local module it
    imports directly, names a docs or site path."""
    source = path.read_text(encoding="utf-8")
    if names_docs(source):
        return True
    return any(_module_names_docs(module) for module in _imports(ast.parse(source)))


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--docs-only",
        action="store_true",
        help="run only the tests that read docs, the site or Markdown files "
        "(tests/docs_only.py, #542)",
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    if not config.getoption("--docs-only"):
        return
    group: dict[Path, bool] = {}
    keep, drop = [], []
    for item in items:
        path = item.path
        if path not in group:
            group[path] = reads_docs(path)
        (keep if group[path] else drop).append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = keep
