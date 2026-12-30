"""pyproject.toml declares what op-mcp imports, and only that (issue #289).

Each runtime dependency is a package that ``openproject_mcp`` imports, with a
floor and an upper cap, and each cap names the issue it is reviewed in
(ADR 0001, section 2 and decision 7), as does every other upper cap: the
extras', the dependency groups' and the bundle's. The exceptions, declared
only for their cap, are in CAPPED_ONLY (ADR 0009). A package that is imported
but only arrives through another dependency breaks when that dependency drops
it; one that is declared but never imported is weight and attack surface for
nothing.
"""

import ast
import re
import sys
import tomllib
from importlib.metadata import distribution, packages_distributions
from pathlib import Path

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
# Distributions whose modules op-mcp imports, released together with a
# declared dependency that pins them to one exact version: a range of
# op-mcp's own could only conflict with that pin. (The `fastmcp` module is
# installed by fastmcp-slim; the fastmcp package pins fastmcp-slim[client,server].)
PINNED_BY = {"pydantic-core": "pydantic", "fastmcp-slim": "fastmcp"}
# Declared only to cap them, though op-mcp doesn't import them. Each needs an
# accepted decision record (the value) that names it.
CAPPED_ONLY = {"caio": "0009"}


def _imported_modules() -> set[str]:
    modules: set[str] = set()
    for path in (ROOT / "openproject_mcp").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                modules |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                modules.add(node.module.split(".")[0])
    return {
        m
        for m in modules
        if m not in sys.stdlib_module_names and m != "openproject_mcp"
    }


def _declared() -> dict[str, Requirement]:
    project = tomllib.loads(PYPROJECT)["project"]
    requirements = (Requirement(line) for line in project["dependencies"])
    return {canonicalize_name(r.name): r for r in requirements}


def _distribution(module: str) -> str:
    """The distribution that installs ``module``."""
    names = {canonicalize_name(d) for d in packages_distributions().get(module, [])}
    assert len(names) == 1, f"{module} comes from {names or 'nothing installed'}"
    return names.pop()


def test_the_exact_pins_relied_on_are_exact():
    for pinned, owner in PINNED_BY.items():
        pins = [
            Requirement(r)
            for r in distribution(owner).requires or []
            if canonicalize_name(Requirement(r).name) == pinned
            and Requirement(r).marker is None
        ]
        assert pins, f"{owner} no longer requires {pinned}: declare it"
        assert all(
            {spec.operator for spec in pin.specifier} == {"=="} for pin in pins
        ), f"{owner} no longer pins {pinned} exactly: declare it"


def test_every_import_is_declared_and_every_declaration_imported():
    declared = set(_declared())
    imported = set()
    for module in _imported_modules():
        name = _distribution(module)
        imported.add(PINNED_BY.get(name, name))
    assert sorted(imported - declared) == [], "imported but not declared"
    assert sorted(declared - imported - set(CAPPED_ONLY)) == [], (
        "declared but never imported"
    )


def test_a_package_declared_only_for_its_cap_has_an_accepted_record():
    imported = {_distribution(module) for module in _imported_modules()}
    for name, number in CAPPED_ONLY.items():
        assert name in _declared(), f"{name} is no longer declared: drop it here"
        assert name not in imported, f"{name} is imported now: drop it here"
        (record,) = (ROOT / "docs" / "adr").glob(f"{number}-*.md")
        text = record.read_text(encoding="utf-8")
        assert re.search(r"^- \*\*Status:\*\* Accepted\b", text, re.M), record.name
        assert name in text.splitlines()[0], record.name


def test_every_dependency_has_a_floor_and_a_cap():
    for name, requirement in _declared().items():
        operators = {spec.operator for spec in requirement.specifier}
        assert ">=" in operators, f"{name} has no floor"
        assert "<" in operators, f"{name} has no upper cap"


def test_every_cap_names_its_review_issue():
    block = re.search(r"^dependencies = \[\n(.*?)^\]", PYPROJECT, re.M | re.S)
    assert block
    lines = [
        line for line in block.group(1).splitlines() if line.strip().startswith('"')
    ]
    assert len(lines) == len(_declared())
    for line in lines:
        assert re.search(r"#.*\bcap: #\d+", line), line


# The files whose upper caps the horizon check lists (scripts/horizon_check.py).
PYPROJECTS = ("pyproject.toml", "bundle/pyproject.toml")


def _capped(text: str) -> list[str]:
    """Each requirement with an upper bound, as written: the dependencies,
    the extras, the dependency groups and requires-python."""
    data = tomllib.loads(text)
    project = data.get("project", {})
    requirements = list(project.get("dependencies", []))
    for extra in project.get("optional-dependencies", {}).values():
        requirements += extra
    for group in data.get("dependency-groups", {}).values():
        requirements += [r for r in group if isinstance(r, str)]
    capped = [r for r in requirements if _upper(Requirement(r).specifier)]
    if _upper(SpecifierSet(project.get("requires-python", ""))):
        capped.append(project["requires-python"])
    return capped


def _upper(specifier: SpecifierSet) -> bool:
    """An upper bound: `<`, `<=` or `~=` (`~=1.2` is `>=1.2,<2`)."""
    return bool({s.operator for s in specifier} & {"<", "<=", "~="})


def test_every_upper_cap_names_its_review_issue():
    """ADR 0001, decision 7: every upper cap carries its review issue, in a
    `cap: #N` comment on its line, where the horizon check reads it."""
    found = 0
    for name in PYPROJECTS:
        text = (ROOT / name).read_text(encoding="utf-8")
        for requirement in _capped(text):
            found += 1
            line = re.search(rf'^.*"{re.escape(requirement)}".*$', text, re.M)
            assert line, (name, requirement)
            assert re.search(r"#.*\bcap: #\d+", line.group(0)), (name, line.group(0))
    assert found >= 11  # the 7 runtime caps, ruff, pip-audit, zizmor, the bundle
