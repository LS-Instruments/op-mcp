"""The six-monthly horizon check (#263): .github/workflows/horizon-check.yml.

ADR 0001, section 6 and decision 10: Dependabot, the audit gates and the
canaries keep the dependencies current and report what changes; twice a year,
in January and July, the horizon check looks at what they don't see (end of
life, caps, the MCP specification, the positioning, the support window, the
decision records due). CONTRIBUTING.md, "Horizon check", says how it is done.
Standard library only.

    python scripts/horizon_check.py body YYYY-MM
        Prints the body of the issue "Horizon check YYYY-MM": the checklist,
        what op-mcp uses today, the upper caps and the architecture decision
        records whose revisit month has come by YYYY-MM.

Everything read from the repository is a starting point for the check, not a
condition for it: what can't be read is reported as such in the body, so the
issue still opens.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = "https://github.com/LS-Instruments/op-mcp"
MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
PYPROJECTS = ("pyproject.toml", "bundle/pyproject.toml")
BY_HAND = "(not found: check by hand)"


@dataclass(frozen=True)
class Cap:
    file: str
    requirement: str  # as written, such as "fastmcp>=4.2.7,<5"
    issue: str | None  # the `cap: #N` comment's issue, without "#"


@dataclass(frozen=True)
class Record:
    number: str
    title: str
    revisit: str  # YYYY-MM
    issue: str | None  # the revisit issue, without "#"


def _capped(requirement: str) -> bool:
    """Whether the version part of `requirement` has an upper bound: `<`,
    `<=` or `~=` (`~=1.2` is `>=1.2,<2`). A `<` in an environment marker,
    after the `;`, bounds the Python that installs it, not the package.
    tests/test_dependencies.py reads caps with `packaging`, and
    tests/test_horizon_check.py checks the two agree."""
    version = requirement.split(";", 1)[0]
    return "<" in version or "~=" in version


def caps(root: Path = ROOT) -> list[Cap]:
    """Every requirement with an upper bound in the pyproject files.

    The runtime dependencies, the extras, the dependency groups and
    requires-python; the issue comes from a `cap: #N` comment on its line.
    """
    found = []
    for name in PYPROJECTS:
        text = (root / name).read_text(encoding="utf-8")
        data = tomllib.loads(text)
        project = data.get("project", {})
        requirements: list[str] = list(project.get("dependencies", []))
        for extra in project.get("optional-dependencies", {}).values():
            requirements += extra
        for group in data.get("dependency-groups", {}).values():
            requirements += [r for r in group if isinstance(r, str)]
        if "requires-python" in project:
            requirements.append(project["requires-python"])
        for requirement in requirements:
            if not _capped(requirement):
                continue
            comment = re.search(
                rf'"{re.escape(requirement)}".*#.*\bcap: #(\d+)', text, re.M
            )
            label = (
                f"requires-python {requirement}"
                if requirement == project.get("requires-python")
                else requirement
            )
            found.append(Cap(name, label, comment.group(1) if comment else None))
    return found


def records(root: Path = ROOT) -> list[Record]:
    """The accepted architecture decision records, with their revisit month."""
    found = []
    for path in sorted((root / "docs" / "adr").glob("[0-9][0-9][0-9][0-9]-*.md")):
        text = path.read_text(encoding="utf-8")
        title = re.search(r"^# ADR (\d{4}): (.+)$", text, re.M)
        status = re.search(r"^- \*\*Status:\*\* (.+)$", text, re.M)
        revisit = re.search(r"^- \*\*Revisit:\*\* (.+)$", text, re.M)
        if not (title and status and revisit):
            raise ValueError(f"{path.name}: no title, Status or Revisit line")
        if not status.group(1).startswith("Accepted"):
            continue
        month = MONTH.search(revisit.group(1))
        if not month:
            raise ValueError(f"{path.name}: the Revisit line names no month")
        issues = re.findall(r"/issues/(\d+)\)", revisit.group(1))
        found.append(
            Record(
                title.group(1),
                title.group(2),
                month.group(0),
                issues[-1] if issues else None,
            )
        )
    return found


def due(month: str, root: Path = ROOT) -> list[Record]:
    """The accepted records whose revisit month is `month` or earlier."""
    return [record for record in records(root) if record.revisit <= month]


def _locked(package: str, root: Path) -> str:
    lock = tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))
    versions = sorted({p["version"] for p in lock["package"] if p["name"] == package})
    if not versions:
        raise ValueError(f"{package} is not in uv.lock")
    return ", ".join(versions)


def _debian(root: Path) -> str:
    text = (root / "Dockerfile").read_text(encoding="utf-8")
    names = set(re.findall(r"^FROM python:[^\s@]*-slim-([a-z]+)\b", text, re.M))
    if not names:
        raise ValueError("no python:*-slim-<release> image in the Dockerfile")
    return ", ".join(sorted(names))


def _node(root: Path) -> str:
    found: set[str] = set()
    for workflow in (root / ".github" / "workflows").glob("*.yml"):
        text = workflow.read_text(encoding="utf-8")
        found |= set(re.findall(r"^\s*node-version:\s*\"?(\d+)", text, re.M))
    if not found:
        raise ValueError("no node-version in the workflows")
    return ", ".join(sorted(found, key=int))


def _openproject(root: Path) -> str:
    spec = importlib.util.spec_from_file_location(
        "canaries", Path(__file__).with_name("canaries.py")
    )
    assert spec and spec.loader
    canaries = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, canaries)  # dataclasses look it up
    spec.loader.exec_module(canaries)
    workflow = (root / ".github" / "workflows" / "integration.yml").read_text("utf-8")
    versions = canaries.matrix(workflow)
    return ", ".join(".".join(str(n) for n in version) for version in versions)


def _python(root: Path) -> str:
    return (root / ".python-version").read_text(encoding="utf-8").strip()


def _read(lookup: Callable[[], str]) -> str:
    try:
        return lookup()
    except Exception:  # a starting point only: the issue opens regardless
        return BY_HAND


def _issue(number: str | None) -> str:
    return f"#{number}" if number else "no review issue named"


def body(month: str, root: Path = ROOT) -> str:
    """The body of the issue "Horizon check `month`"."""
    if not MONTH.fullmatch(month):
        raise ValueError(f"not a month (YYYY-MM): {month!r}")
    used = [
        ("Python", _read(lambda: _python(root))),
        ("Debian (the Docker base image)", _read(lambda: _debian(root))),
        ("Node (CI)", _read(lambda: _node(root))),
        ("fastmcp", _read(lambda: _locked("fastmcp", root))),
        ("mcp", _read(lambda: _locked("mcp", root))),
        ("OpenProject (the integration matrix)", _read(lambda: _openproject(root))),
    ]
    try:
        cap_lines = [
            f"- `{cap.requirement}` ({cap.file}): {_issue(cap.issue)}"
            for cap in caps(root)
        ] or ["- None."]
    except Exception:
        cap_lines = [f"- {BY_HAND}"]
    try:
        due_lines = [
            f"- [ ] ADR {record.number}, {record.title}: revisit {record.revisit}, "
            f"{_issue(record.issue)}"
            for record in due(month, root)
        ] or ["- None this time."]
    except Exception:
        due_lines = [f"- {BY_HAND}"]

    guide = f"{REPOSITORY}/blob/main/CONTRIBUTING.md#horizon-check"
    lines = [
        f'The six-monthly horizon check ([CONTRIBUTING.md, "Horizon check"]({guide}); '
        "ADR 0001, section 6 and decision 10). Add this issue to the op-mcp "
        "roadmap project (Status Todo) and to the next release milestone, "
        "and remove `backlog`.",
        "",
        "Not part of it: routine updates (Dependabot's pull requests), known "
        "vulnerabilities (the audit), and a release past a cap, a new MCP "
        "specification revision or a new OpenProject release (the canaries' "
        "issues). Read their open issues and pull requests as input.",
        "",
        "## Checklist",
        "",
        "- [ ] **End of life:** for each line in the table below, the date its "
        "support ends, with the source (the project's own release or support "
        "page, or endoflife.date). An end of life within twelve months is a "
        "need: an issue in the earliest release milestone that semantic "
        "versioning allows.",
        "- [ ] **Capped majors:** for each cap below, is the next major out or "
        "announced, when does the capped major's support end, and do its "
        "review issue and date still hold?",
        "- [ ] **MCP specification:** revisions released or announced, and the "
        "extensions and their status, against what op-mcp serves "
        '(docs/versioning.md, "The operator interface").',
        "- [ ] **Positioning:** what OpenProject's native MCP server covers "
        "now, and whether op-mcp's place next to it still holds (ADR 0001, "
        "decision 1).",
        "- [ ] **Support window:** the OpenProject majors op-mcp supports "
        "(docs/versioning.md), and supporting only the latest op-mcp release "
        "(SECURITY.md).",
        "- [ ] **Decision records due:** each record below (CONTRIBUTING.md, "
        '"Architecture decisions").',
        "- [ ] **Dismissed alerts:** the reasons in `.github/mcpb/README.md` "
        "still hold.",
        "- [ ] **Vulnerability deadlines,** from 2.0.0 on: the fixes since the "
        'last check were released within the deadlines in SECURITY.md ("Deadlines").',
        "",
        "## What op-mcp uses today",
        "",
        "| Line | Ours | Support ends | Source | Move |",
        "|---|---|---|---|---|",
        *[f"| {line} | {ours} | | | |" for line, ours in used],
        "",
        "## Upper caps",
        "",
        *cap_lines,
        "",
        f"## Decision records due by {month}",
        "",
        *due_lines,
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "body" and MONTH.fullmatch(argv[1]):
        print(body(argv[1]), end="")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
