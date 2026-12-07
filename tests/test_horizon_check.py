"""The six-monthly horizon check (#263; ADR 0001, section 6 and decision 10).

The Horizon check workflow opens its issue when ENGINEERING.md and
CONTRIBUTING.md say it does, January and July; scripts/horizon_check.py writes
the issue's body: the checklist decision 10 names, what op-mcp uses today, the
upper caps and the decision records due. No network.
"""

import importlib.util
import re
import sys
from pathlib import Path

import pytest
import yaml
from test_dependencies import PYPROJECTS, _capped

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "horizon-check.yml"

_spec = importlib.util.spec_from_file_location(
    "horizon_check", ROOT / "scripts" / "horizon_check.py"
)
assert _spec and _spec.loader
horizon = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = horizon  # dataclasses look their module up
_spec.loader.exec_module(horizon)


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_the_workflow_opens_the_check_in_january_and_july():
    # PyYAML reads the "on:" key as True.
    crons = [s["cron"] for s in _workflow()[True]["schedule"]]
    assert len(crons) == 1
    minute, hour, day, month, weekday = crons[0].split()
    assert (day, month, weekday) == ("1", "1,7", "*")


def test_the_docs_name_the_same_months():
    for doc in ("ENGINEERING.md", "CONTRIBUTING.md"):
        assert "January and July" in (ROOT / doc).read_text(encoding="utf-8"), doc
    contributing = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "1 January and 1 July" in contributing


def test_the_workflow_writes_the_body_with_the_script():
    (step,) = [
        step for step in _workflow()["jobs"]["open-issue"]["steps"] if "run" in step
    ]
    assert 'title="Horizon check $month"' in step["run"]
    assert 'scripts/horizon_check.py body "$month"' in step["run"]


def test_the_checklist_covers_what_decision_10_names():
    """ADR 0001, section 6: end of life (Python, Debian, Node, fastmcp, mcp,
    OpenProject), capped majors, the MCP specification, the positioning, the
    support window, the records due; and the vulnerability deadlines."""
    body = horizon.body("2027-01")
    for item in (
        "**End of life:**",
        "**Capped majors:**",
        "**MCP specification:**",
        "**Positioning:**",
        "**Support window:**",
        "**Decision records due:**",
        "**Dismissed alerts:**",
        "**Vulnerability deadlines,** from 2.0.0 on",
    ):
        assert f"- [ ] {item}" in body, item
    for line in ("Python", "Debian", "Node", "fastmcp", "mcp", "OpenProject"):
        assert f"\n| {line}" in body, line


# Each checklist item, and words that name it in ENGINEERING.md, "Engineering
# practices" 10, and in CONTRIBUTING.md, "Horizon check".
CHECKLIST = {
    "End of life": ("end of life", "debian"),
    "Capped majors": ("capped major",),
    "MCP specification": ("mcp specification",),
    "Positioning": ("positioning", "native mcp server"),
    "Support window": ("support window",),
    "Decision records due": ("revisit month",),
    "Dismissed alerts": ("dismissed", ".github/mcpb/readme.md"),
    "Vulnerability deadlines": ("from 2.0.0 on", "security.md"),
}


def _section(doc: str, start: str, end: str) -> str:
    text = (ROOT / doc).read_text(encoding="utf-8")
    section = text[text.index(start) : text.index(end, text.index(start))]
    return " ".join(section.replace("-", " ").lower().split())


def test_the_docs_list_the_same_checklist():
    """Engineering practice 3: the checklist is written in three places, the
    script, ENGINEERING.md and CONTRIBUTING.md, and none may drop an item."""
    body = horizon.body("2027-01")
    checklist = body[body.index("## Checklist") : body.index("## What op-mcp")]
    assert checklist.count("- [ ] **") == len(CHECKLIST)
    for item in CHECKLIST:
        assert f"- [ ] **{item}" in checklist, item
    docs = {
        "ENGINEERING.md": _section(
            "ENGINEERING.md", "10. **Every six months", "## Quality bar"
        ),
        "CONTRIBUTING.md": _section(
            "CONTRIBUTING.md", "## Horizon check", "\n## Compatibility rules"
        ),
    }
    for doc, text in docs.items():
        for item, words in CHECKLIST.items():
            for word in words:
                assert word.replace("-", " ") in text, (doc, item, word)


def test_an_end_of_life_within_twelve_months_is_a_need():
    """Decided on #263: with a check every six months, a twelve-month horizon
    makes each end of life a need at one check at least, with six months or
    more left to act. The script and both docs give the same horizon."""
    body = horizon.body("2027-01")
    (line,) = [line for line in body.splitlines() if "**End of life:**" in line]
    texts = {
        "scripts/horizon_check.py": " ".join(line.lower().split()),
        "ENGINEERING.md": _section(
            "ENGINEERING.md", "10. **Every six months", "## Quality bar"
        ),
        "CONTRIBUTING.md": _section(
            "CONTRIBUTING.md", "## Horizon check", "\n## Compatibility rules"
        ),
    }
    for source, text in texts.items():
        assert "end of life within twelve months" in text, source
        assert "need" in text, source
        assert not re.search(r"within (six|6) months", text), source


def test_the_deadlines_are_read_in_security_md():
    """SECURITY.md, "Deadlines", is the one place that gives them: the
    checklist and CONTRIBUTING.md point to it rather than copy the figures."""
    body = horizon.body("2027-01")
    (line,) = [
        line for line in body.splitlines() if "**Vulnerability deadlines," in line
    ]
    contributing = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    start = contributing.index("**From 2.0.0 on, the vulnerability deadlines:**")
    item = contributing[start : contributing.index("\n2. ", start)]
    for text in (line, item):
        assert "SECURITY.md" in text, text
        assert not re.search(r"\d+\s+days", text), text


def test_every_lookup_reads_this_repository():
    """What op-mcp uses today, the caps and the records come from the files
    they live in: if one moves, this fails rather than the issue saying
    "check by hand"."""
    assert horizon.BY_HAND not in horizon.body("2027-07")


def test_every_cap_is_listed_with_its_review_issue():
    """The runtime caps, the dev and audit tools' (decided on #263) and the
    bundle's Python: none is listed as "no review issue named"."""
    import tomllib

    runtime = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    listed = {cap.requirement: cap for cap in horizon.caps()}
    for requirement in runtime["project"]["dependencies"]:
        assert requirement in listed, requirement
    assert "requires-python >=3.14,<3.15" in listed
    for tool in ("ruff", "pip-audit", "zizmor"):
        (cap,) = [c for c in listed.values() if c.requirement.startswith(f"{tool}>=")]
        assert cap.issue == "263", cap
    assert [cap for cap in listed.values() if not cap.issue] == []
    assert "no review issue named" not in horizon.body("2027-01")


def _listed_and_capped(root: Path) -> tuple[set, set]:
    """The caps the script lists, and those tests/test_dependencies.py
    requires a `cap: #N` comment on, as (file, requirement) pairs."""
    listed = {
        (cap.file, cap.requirement.removeprefix("requires-python "))
        for cap in horizon.caps(root)
    }
    capped = {
        (name, requirement)
        for name in PYPROJECTS
        for requirement in _capped((root / name).read_text(encoding="utf-8"))
    }
    return listed, capped


def test_the_script_lists_the_caps_the_dependency_test_checks():
    """The script reads caps with the standard library, the test with
    `packaging`: they name the same requirements."""
    assert PYPROJECTS == horizon.PYPROJECTS
    listed, capped = _listed_and_capped(ROOT)
    assert listed == capped


def test_a_cap_is_in_the_version_not_the_marker(tmp_path: Path):
    """`~=` caps the major; a `<` in an environment marker caps nothing."""
    (tmp_path / "bundle").mkdir()
    (tmp_path / "pyproject.toml").write_text(
        "[project]\n"
        "dependencies = [\n"
        '    "alpha>=1,<2",  # cap: #1\n'
        '    "beta<=3",  # cap: #2\n'
        '    "gamma~=1.2",  # cap: #3\n'
        "    \"delta>=1; python_version < '3.15'\",\n"
        '    "epsilon>=1",\n'
        "]\n"
        "[dependency-groups]\n"
        'dev = ["zeta~=0.4.1"]\n',
        encoding="utf-8",
    )
    (tmp_path / "bundle" / "pyproject.toml").write_text(
        '[project]\nrequires-python = "~=3.14.0"  # cap: #4\n', encoding="utf-8"
    )
    listed, capped = _listed_and_capped(tmp_path)
    assert (
        listed
        == capped
        == {
            ("pyproject.toml", "alpha>=1,<2"),
            ("pyproject.toml", "beta<=3"),
            ("pyproject.toml", "gamma~=1.2"),
            ("pyproject.toml", "zeta~=0.4.1"),
            ("bundle/pyproject.toml", "~=3.14.0"),
        }
    )
    issues = {cap.requirement: cap.issue for cap in horizon.caps(tmp_path)}
    assert issues["gamma~=1.2"] == "3"
    assert issues["requires-python ~=3.14.0"] == "4"
    assert issues["zeta~=0.4.1"] is None


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    adr = tmp_path / "docs" / "adr"
    adr.mkdir(parents=True)

    def record(number: str, status: str, revisit: str) -> None:
        (adr / f"{number}-x.md").write_text(
            f"# ADR {number}: Record {number}\n\n"
            f"- **Status:** {status}\n"
            f"- **Issue:** [#1](https://example.test/issues/1)\n"
            f"- **Revisit:** {revisit}\n",
            encoding="utf-8",
        )

    record(
        "0001",
        "Accepted, 2026-01-01.",
        "2027-01: [#10](https://example.test/issues/10).",
    )
    record(
        "0002",
        "Accepted, 2026-01-01.",
        "2027-07, with ADR 0001 (#263): [#11](https://example.test/issues/11).",
    )
    record("0003", "Proposed", "2026-06")
    record(
        "0004",
        "Superseded by ADR 0002",
        "2026-06: [#12](https://example.test/issues/12).",
    )
    return tmp_path


def test_a_record_is_due_from_its_revisit_month(repository: Path):
    assert [r.number for r in horizon.due("2026-12", repository)] == []
    assert [r.number for r in horizon.due("2027-01", repository)] == ["0001"]
    due = horizon.due("2027-07", repository)
    assert [(r.number, r.revisit, r.issue) for r in due] == [
        ("0001", "2027-01", "10"),
        ("0002", "2027-07", "11"),
    ]


def test_what_cannot_be_read_is_said_and_the_body_still_comes(repository: Path):
    """The issue must open even if a file moved: each lookup that fails says
    so in the body."""
    body = horizon.body("2027-01", repository)
    assert "| Python | (not found: check by hand) |" in body
    assert "## Upper caps\n\n- (not found: check by hand)" in body
    assert "- [ ] ADR 0001, Record 0001: revisit 2027-01, #10" in body


def test_the_month_must_be_a_month():
    with pytest.raises(ValueError):
        horizon.body("2027-13")
    assert horizon.main(["body", "2027-1"]) == 2
