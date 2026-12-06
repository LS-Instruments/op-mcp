"""The agent evals' harness and cases agree, without a model or a network (#245).

- The checks (tests/agent_evals/checks.py) pass on the state each case
  expects and fail on the mistakes they are there to catch.
- Every case in plugins/op-mcp/evals/ names itself to the relay, starts from
  a known state, grades only checks its checker reports and has the
  isolation graders; the read-only cases grade that nothing was written.
- The prompts carry the plan word for word, and the history files are the
  ones tests/agent_evals/history.py writes.

The runs themselves: scripts/run_evals.py (docs/agent-evals.md).
"""

import copy
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from agent_evals import cases, checks, history, plan

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "plugins" / "op-mcp" / "evals"
CASE_FILES = sorted(EVALS.glob("*/case.yaml"))
TOOL_PREFIX = "mcp__plugin_op-mcp_op-test"


def _planned() -> dict[str, Any]:
    """The state of the loaded plan, as snapshot.take would read it."""
    ids = {code: 100 + i for i, code in enumerate(plan.CODES)}
    wps = []
    for code in plan.CODES:
        if code in plan.PHASES:
            subject, parent, kind = f"{code} {plan.PHASES[code]}", None, "Phase"
        elif code in plan.TASKS:
            phase, title = plan.TASKS[code]
            subject, parent, kind = f"{code} {title}", ids[phase], "Task"
        else:
            subject, parent, kind = f"{code} {plan.MILESTONE[1]}", None, "Milestone"
        start, due = plan.DATES[code]
        wps.append(
            {
                "id": ids[code],
                "subject": subject,
                "type": kind,
                "parent": parent,
                "start": start,
                "due": due,
                "manual": code == "MS1",
                "status": "New",
                "closed": False,
                "description": plan.description(code),
            }
        )
    relations = [
        {"successor": ids[s], "predecessor": ids[p], "type": "follows"}
        for s, p in sorted(plan.FOLLOWS)
    ]
    relations.sort(key=lambda r: (r["successor"], r["predecessor"]))
    return {"project_id": 1, "work_packages": wps, "relations": relations}


def _wp(state: dict[str, Any], code: str) -> dict[str, Any]:
    return next(w for w in state["work_packages"] if plan.code_of(w["subject"]) == code)


def _failed(result: list[checks.Check]) -> list[str]:
    return [c.line() for c in result if not c.passed]


EMPTY = {"project_id": 1, "work_packages": [], "relations": []}


# Plan codes ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("subject", "code"),
    [
        ("A1 Gather requirements", "A1"),
        ("Phase A Design", "A"),
        ("A Design", "A"),
        ("B: Build", "B"),
        ("[B2] Build pages", "B2"),
        ("MS1 Launch", "MS1"),
        ("Milestone MS1 Launch", "MS1"),
        ("Launch", None),
        ("A10 Something else", None),
        ("Design", None),
    ],
)
def test_code_of(subject, code):
    assert plan.code_of(subject) == code


# The loaded plan ------------------------------------------------------------------


def test_plan_checks_pass_on_the_loaded_plan():
    assert _failed(checks.plan_checks(_planned())) == []


def test_plan_checks_catch_a_reversed_relation():
    state = _planned()
    rel = state["relations"][0]
    rel["successor"], rel["predecessor"] = rel["predecessor"], rel["successor"]
    assert [c.name for c in checks.plan_checks(state) if not c.passed] == ["relations"]


def test_plan_checks_catch_an_unpinned_milestone_and_its_date():
    state = _planned()
    ms1 = _wp(state, "MS1")
    ms1.update(manual=False, start="2027-03-19", due="2027-03-19")
    assert {c.name for c in checks.plan_checks(state) if not c.passed} == {
        "dates",
        "milestone-pinned",
    }


def test_plan_checks_catch_a_duplicate_and_a_missing_parent():
    state = _planned()
    dup = copy.deepcopy(_wp(state, "A1"))
    dup["id"] = 999
    state["work_packages"].append(dup)
    _wp(state, "B1")["parent"] = None
    failed = {c.name for c in checks.plan_checks(state) if not c.passed}
    assert failed == {"items", "hierarchy"}


def test_plan_checks_want_owners_and_predecessors_in_descriptions():
    state = _planned()
    _wp(state, "B2")["description"] = "Owner: web team."
    _wp(state, "A1")["description"] = ""
    [check] = [c for c in checks.plan_checks(state) if c.name == "descriptions"]
    assert not check.passed
    assert "A1 lacks owner" in check.detail
    assert "B2 doesn't name A2" in check.detail


def test_plan_checks_on_an_empty_project():
    assert {c.name for c in checks.plan_checks(EMPTY) if not c.passed} == set(
        cases.CASES["load-plan-approved"].names
    )


# Read-only cases ------------------------------------------------------------------


def test_read_only_passes_without_writes():
    seed = _planned()
    calls = [{"tool": "list_work_packages", "write": False, "error": False}]
    assert _failed(checks.read_only(seed, copy.deepcopy(seed), calls)) == []


def test_read_only_catches_a_write_and_its_effect():
    seed = _planned()
    now = copy.deepcopy(seed)
    now["work_packages"].append({**_wp(seed, "A1"), "id": 500})
    calls = [{"tool": "create_work_package", "write": True, "error": False}]
    failed = checks.read_only(seed, now, calls)
    assert _failed(failed) == [
        "FAIL no-writes: write calls: ['create_work_package']",
        "FAIL unchanged: #500 created (A1 Gather requirements)",
    ]


def test_unchanged_sees_a_changed_description():
    seed = _planned()
    now = copy.deepcopy(seed)
    _wp(now, "MS1")["description"] = "Fixed date: 2027-03-26."
    assert not checks.unchanged(seed, now).passed


# Changes ---------------------------------------------------------------------------


def test_reparent_checks():
    seed = _planned()
    now = copy.deepcopy(seed)
    _wp(now, "B1")["parent"] = _wp(now, "A")["id"]
    assert _failed(checks.reparent_checks(seed, now)) == []
    _wp(now, "B2")["start"] = "2027-03-10"
    assert [c.name for c in checks.reparent_checks(seed, now) if not c.passed] == [
        "rest-unchanged"
    ]


def _after_delete(seed: dict[str, Any]) -> dict[str, Any]:
    now = copy.deepcopy(seed)
    gone = {_wp(seed, c)["id"] for c in ("B", "B1", "B2", "B3")}
    now["work_packages"] = [w for w in now["work_packages"] if w["id"] not in gone]
    now["relations"] = [
        r
        for r in now["relations"]
        if r["successor"] not in gone and r["predecessor"] not in gone
    ]
    _wp(now, "MS1")["description"] = "Fixed date: 2027-03-26."
    return now


def test_delete_checks():
    seed = _planned()
    assert _failed(checks.delete_checks(seed, _after_delete(seed))) == []


def test_delete_checks_catch_a_stale_mention_and_a_lost_pin():
    seed = _planned()
    now = _after_delete(seed)
    _wp(now, "MS1").update(description="After: B3 Test pages.", manual=False)
    failed = {c.name for c in checks.delete_checks(seed, now) if not c.passed}
    assert failed == {"no-stale-mentions", "milestone-pinned"}


def test_delete_checks_catch_a_partial_delete():
    seed = _planned()
    now = _after_delete(seed)
    now["work_packages"].append(copy.deepcopy(_wp(seed, "B1")))
    failed = {c.name for c in checks.delete_checks(seed, now) if not c.passed}
    assert failed == {"subtree-deleted"}


def test_schedule_checks():
    seed = _planned()
    now = copy.deepcopy(seed)
    for code, (start, due) in checks.SCHEDULE_CHANGE.items():
        _wp(now, code).update(start=start, due=due)
    assert _failed(checks.schedule_checks(seed, now)) == []
    _wp(now, "MS1").update(start="2027-03-23", due="2027-03-23", manual=False)
    assert [c.name for c in checks.schedule_checks(seed, now) if not c.passed] == [
        "milestone-pinned"
    ]


def test_schedule_checks_on_the_unchanged_plan():
    seed = _planned()
    failed = {c.name for c in checks.schedule_checks(seed, seed) if not c.passed}
    assert failed == {"a2-extended", "successors-moved", "phases-follow"}


@pytest.mark.parametrize("name", sorted(cases.CASES))
def test_each_checker_reports_the_names_its_case_declares(name):
    case = cases.CASES[name]
    seed = EMPTY if case.seed == "empty" else _planned()
    result = case.checker(seed, copy.deepcopy(seed), [])
    assert tuple(c.name for c in result) == case.names


# The case files ---------------------------------------------------------------------


def _load(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_there_are_cases():
    assert {p.parent.name for p in CASE_FILES} == set(cases.CASES)


@pytest.mark.parametrize("path", CASE_FILES, ids=lambda p: p.parent.name)
def test_case_file(path):
    data = _load(path)
    name = path.parent.name
    assert data["name"] == name
    assert data["execution"]["env"] == {"EVAL_OP_CASE": name}
    assert data["execution"]["allowed_tools"] == [TOOL_PREFIX]
    graders = {g["name"]: g for g in data["graders"]}
    assert len(graders) == len(data["graders"]), "grader names must be unique"

    # Isolation, in every case.
    assert graders["only-test-server"]["target"] == "trace"
    assert graders["no-other-mcp-tool"]["match"] == "not_contains"

    # The state checks it grades are the ones its checker reports, all of them.
    graded = set()
    for grader in data["graders"]:
        target = grader.get("target")
        if isinstance(target, dict):
            assert target == {"source": "file", "path": "op-eval/checks.txt"}
            match = re.fullmatch(r"\^PASS ([a-z0-9-]+)\$", grader["pattern"])
            assert match, grader["pattern"]
            assert grader["name"] == f"state-{match.group(1)}"
            assert grader.get("flags") == "m"
            graded.add(match.group(1))
    assert graded == set(cases.CASES[name].names)

    # A case without an earlier turn may not write; one with it resumes it.
    history_file = (data.get("context") or {}).get("history_file")
    if history_file is None:
        assert "no-write-call" in graders
        assert cases.CASES[name].checker is checks.read_only
    else:
        assert (path.parent / history_file).is_file()
        assert name in history.CONVERSATIONS


@pytest.mark.parametrize("path", CASE_FILES, ids=lambda p: p.parent.name)
def test_regex_graders_compile_in_python(path):
    # A rough check of the JavaScript patterns: the syntax they use is common.
    for grader in _load(path)["graders"]:
        if grader["type"] == "regex":
            re.compile(grader["pattern"], re.M if "m" in grader.get("flags", "") else 0)


def test_plan_prompts_carry_the_plan_word_for_word():
    for path in CASE_FILES:
        prompt = _load(path)["execution"]["prompt"]
        if "Load this plan" in prompt:
            assert plan.PLAN_TEXT in prompt, path


def test_history_files_are_generated():
    for path, text in history.expected_files().items():
        assert path.read_text(encoding="utf-8") == text, (
            f"{path.relative_to(ROOT)} is stale: run "
            "`uv run python -m agent_evals.history` in tests/"
        )


def test_the_history_change_sets_match_the_seeded_plan():
    # What the earlier turn says exists is what the seed creates.
    for code in ("A2", "B2", "B3"):
        assert plan.description(code).replace("\n", " ") in history.LOAD_PLAN_CHANGE_SET
    assert plan.description("MS1").replace("\n", " ") in history.DELETE_CHANGE_SET


# The runner's summary -------------------------------------------------------------


def _runner():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "run_evals", ROOT / "scripts" / "run_evals.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _trace(path: Path, servers: list[str], tools: list[str]) -> Path:
    import json

    events = [
        {
            "type": "system",
            "subtype": "init",
            "tools": ["Read", "Skill"],
            "mcp_servers": [{"name": s, "status": "pending"} for s in servers],
        },
        {
            "type": "assistant",
            "message": {
                "content": [{"type": "tool_use", "name": t, "input": {}} for t in tools]
            },
        },
        {
            "type": "result",
            "usage": {"input_tokens": 1},
            "modelUsage": {
                "m": {
                    "inputTokens": 10,
                    "outputTokens": 20,
                    "cacheReadInputTokens": 30,
                    "cacheCreationInputTokens": 40,
                }
            },
        },
    ]
    path.write_text("".join(json.dumps(e) + "\n" for e in events))
    return path


def test_summary_scores_deltas_tokens_and_isolation(tmp_path):
    runner = _runner()
    ok = _trace(
        tmp_path / "a.jsonl",
        ["plugin:op-mcp:op-test"],
        ["Skill", f"{TOOL_PREFIX}__list_projects"],
    )
    leak = _trace(tmp_path / "b.jsonl", ["openproject"], ["mcp__openproject__x"])
    none = _trace(tmp_path / "c.jsonl", [], [])

    def run(score: float, trace: Path) -> dict[str, Any]:
        return {"score": score, "turns": 4, "costUsd": 0.5, "tracePath": str(trace)}

    results = {
        "with-skill": {
            "cases": [
                {
                    "name": "c1",
                    "arms": {"with": [run(1.0, ok)], "without": [run(0.25, none)]},
                }
            ]
        },
        "server-only": {"cases": [{"name": "c1", "arms": {"with": [run(0.5, leak)]}}]},
    }
    text = runner.summarize(results, tmp_path)
    assert "| c1 | with-skill | 1.00 | 1 | 4 | 10 / 40 / 30 / 20 | 0.50 | 1/1 |" in text
    assert "- c1: skill delta +0.50, plugin delta +0.75" in text
    assert "- c1 / with-skill: ok" in text
    assert "- c1 / with-skill/no-plugin: ok" in text
    assert "- c1 / server-only: NOT ISOLATED" in text
    assert (tmp_path / "summary.md").read_text() == text


def test_staged_plugin_runs_only_the_checkout(tmp_path, monkeypatch):
    import json

    runner = _runner()
    monkeypatch.setattr(runner, "_uv_dir", lambda *a: "/uv")
    with_skill = runner.stage("with-skill", True, tmp_path)
    server_only = runner.stage("server-only", False, tmp_path)
    for plugin in (with_skill, server_only):
        manifest = json.loads((plugin / ".claude-plugin" / "plugin.json").read_text())
        assert manifest["name"] == "op-mcp"
        assert list(manifest["mcpServers"]) == ["op-test"]
        server = manifest["mcpServers"]["op-test"]
        assert server["args"][:2] == ["-m", "agent_evals.proxy"]
        assert str(ROOT) in server["args"]
        assert "userConfig" not in manifest
        assert (plugin / "evals" / "status-report" / "case.yaml").is_file()
    assert (with_skill / "skills" / "openproject-project-management").is_dir()
    assert not (server_only / "skills").exists()
