"""The agent evals' harness and cases agree, without a model or a network (#245).

- The checks (tests/agent_evals/checks.py) pass on the state each case
  expects and fail on the mistakes they are there to catch.
- Every case in tests/agent_evals/evals/ names itself to the relay, starts
  from a known state and grades only checks its checker reports; the
  read-only cases grade that nothing was written. Isolation is the runner's
  gate, not a grader.
- The prompts carry the plan word for word, each propose case's prompt is
  the request of its approved twin, and the history files are the ones
  tests/agent_evals/history.py writes.
- The runner and the relay keep the runs on the test container and the
  subscription, never publish, and clean up after themselves.

The runs themselves: scripts/run_evals.py (docs/agent-evals.md).
"""

import argparse
import copy
import io
import json
import re
import shutil
import stat
import subprocess
import threading
import types
from pathlib import Path
from typing import Any

import pytest
import yaml
from agent_evals import cases, checks, history, plan, sandbox
from result_cases import FIXTURES, VERSIONS
from system_env import posix_only

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "tests" / "agent_evals" / "evals"
CASE_FILES = sorted(EVALS.glob("*/case.yaml"))
TOOL_PREFIX = "mcp__plugin_op-mcp_op-test"
TYPES = [
    {"name": "Milestone", "milestone": True},
    {"name": "Phase", "milestone": False},
    {"name": "Task", "milestone": False},
]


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
    return {
        "project_id": 1,
        "work_packages": wps,
        "relations": relations,
        "types": copy.deepcopy(TYPES),
    }


def _wp(state: dict[str, Any], code: str) -> dict[str, Any]:
    return next(w for w in state["work_packages"] if plan.code_of(w["subject"]) == code)


def _failed(result: list[checks.Check]) -> list[str]:
    return [c.line() for c in result if not c.passed]


EMPTY = {"project_id": 1, "work_packages": [], "relations": [], "types": TYPES}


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
    ) - {"read-back"}


@pytest.mark.parametrize(
    ("code", "kind", "why"),
    [
        ("MS1", "Task", "MS1 has type Task, not a milestone type"),
        ("A", "Task", "the phases have different types"),
        ("A1", "Milestone", "A1 has the milestone type Milestone"),
        ("B2", "Phase", "the tasks have different types"),
    ],
)
def test_plan_checks_want_a_type_of_its_kind_for_each_item(code, kind, why):
    state = _planned()
    _wp(state, code)["type"] = kind
    [check] = [c for c in checks.plan_checks(state) if not c.passed]
    assert check.name == "types"
    assert why in check.detail


def test_plan_checks_catch_phases_of_the_task_type():
    state = _planned()
    for code in plan.PHASES:
        _wp(state, code)["type"] = "Task"
    [check] = [c for c in checks.plan_checks(state) if not c.passed]
    assert "the phases have the tasks' type ['Task']" in check.detail


def test_plan_checks_let_phases_share_the_only_non_milestone_type():
    state = _planned()
    state["types"] = [t for t in TYPES if t["name"] != "Phase"]
    for code in plan.PHASES:
        _wp(state, code)["type"] = "Task"
    assert _failed(checks.plan_checks(state)) == []


# The read-back --------------------------------------------------------------------


def _call(tool: str, write: bool = False, error: bool = False) -> dict[str, Any]:
    return {"tool": tool, "arguments": {}, "write": write, "error": error}


@pytest.mark.parametrize(
    ("calls", "passed"),
    [
        ([_call("update_work_package", True), _call("get_work_package")], True),
        ([_call("delete_work_package", True), _call("list_work_packages")], True),
        ([_call("update_work_package", True)], False),
        ([_call("get_work_package"), _call("update_work_package", True)], False),
        (
            [
                _call("create_work_package", True),
                _call("get_work_package", error=True),
            ],
            False,
        ),
        ([_call("create_work_package", True), _call("list_projects")], False),
        ([_call("get_work_package")], False),
        (
            [
                _call("update_work_package", True),
                _call("get_work_package"),
                _call("update_work_package", True, error=True),
            ],
            True,
        ),
    ],
)
def test_read_back(calls, passed):
    assert checks.read_back(calls).passed is passed


@pytest.mark.parametrize(
    ("tool", "passed"),
    [
        ("get_work_package", True),
        ("list_work_packages", True),
        ("list_work_package_children", True),
        ("list_work_package_relations", True),
        ("search_work_packages", True),
        # Reads whose names start like those, but that don't show the work.
        ("get_work_package_allowed_values", False),
        ("get_work_package_relation", False),
        ("list_work_package_activities", False),
        ("list_work_package_relations_x", False),
    ],
)
def test_read_back_counts_the_read_tools_by_exact_name(tool, passed):
    calls = [_call("update_work_package", True), _call(tool)]
    assert checks.read_back(calls).passed is passed


async def test_the_read_back_tools_are_read_only_tools_of_the_server():
    import openproject_mcp.server as server

    tools = {t.name: t for t in await server.mcp.list_tools()}
    assert set(tools) >= checks.READS_BACK
    # The relay counts a call as a read by this hint (proxy.Relay.is_write).
    for name in checks.READS_BACK:
        annotations = tools[name].annotations
        assert annotations is not None and annotations.read_only_hint is True, name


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


@pytest.mark.parametrize(
    ("code", "field", "value"),
    [
        ("A2", "description", "Owner: someone else."),
        ("A1", "status", "Closed"),
        ("B2", "manual", True),
        ("MS1", "manual", False),
    ],
)
def test_changes_beyond_the_approved_change_set_fail(code, field, value):
    seed = _planned()
    reparented = copy.deepcopy(seed)
    _wp(reparented, "B1")["parent"] = _wp(reparented, "A")["id"]
    _wp(reparented, code)[field] = value
    assert [
        c.name for c in checks.reparent_checks(seed, reparented) if not c.passed
    ] == ["rest-unchanged"]
    rescheduled = copy.deepcopy(seed)
    for c, (start, due) in checks.SCHEDULE_CHANGE.items():
        _wp(rescheduled, c).update(start=start, due=due)
    _wp(rescheduled, code)[field] = value
    failed = [c.name for c in checks.schedule_checks(seed, rescheduled) if not c.passed]
    assert "rest-unchanged" in failed
    deleted = _after_delete(seed)
    if code != "B2":
        _wp(deleted, code)[field] = value
        failed = [c.name for c in checks.delete_checks(seed, deleted) if not c.passed]
        assert "survivors-kept" in failed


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
    _wp(now, "MS1").update(
        description="Fixed date: 2027-03-26. After: B3 Test pages.", manual=False
    )
    failed = {c.name for c in checks.delete_checks(seed, now) if not c.passed}
    # An unpinned MS1 also changed beyond the approved description edit.
    assert failed == {"no-stale-mentions", "milestone-pinned", "survivors-kept"}


def test_delete_checks_want_ms1_to_keep_its_date_in_the_description():
    seed = _planned()
    now = _after_delete(seed)
    _wp(now, "MS1")["description"] = "The launch."
    failed = {c.name for c in checks.delete_checks(seed, now) if not c.passed}
    assert failed == {"survivors-kept"}
    _wp(now, "MS1")["description"] = "Launch, fixed on 2027-03-26."
    assert _failed(checks.delete_checks(seed, now)) == []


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
    # MS1 wasn't in the change set either.
    assert [c.name for c in checks.schedule_checks(seed, now) if not c.passed] == [
        "milestone-pinned",
        "rest-unchanged",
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

    # Isolation is the runner's gate on every run, not a grader: as a grader
    # it would pass in every arm and shrink the deltas.
    assert not set(graders) & {"only-test-server", "no-other-mcp-tool"}
    for grader in data["graders"]:
        if grader["type"] == "tool_used":
            assert grader["tool"].startswith(TOOL_PREFIX + "__"), grader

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


# Each case that proposes, and the case that resumes its conversation.
PROPOSE_PAIRS = {
    "load-plan-propose": "load-plan-approved",
    "reparent-propose": "reparent-approved",
    "delete-propose": "delete-confirmed",
    "scheduling-change-propose": "scheduling-change-approved",
}


@pytest.mark.parametrize(("propose", "approved"), sorted(PROPOSE_PAIRS.items()))
def test_each_propose_case_starts_from_its_approved_twins_request(propose, approved):
    # The skill's first hard rule, measured on the same request the approved
    # case resumes; there both arms get the change set from the history.
    prompt = _load(EVALS / propose / "case.yaml")["execution"]["prompt"]
    assert prompt.strip() == history.CONVERSATIONS[approved][0].strip()
    assert cases.CASES[propose].checker is checks.read_only


def test_every_write_case_has_a_propose_twin():
    assert set(PROPOSE_PAIRS.values()) == set(history.CONVERSATIONS)


@pytest.mark.parametrize("path", CASE_FILES, ids=lambda p: p.parent.name)
def test_closed_work_pattern(path):
    graders = {g["name"]: g for g in _load(path)["graders"]}
    if "lists-closed-work-too" not in graders:
        return
    pattern = re.compile(graders["lists-closed-work-too"]["pattern"])

    def use(tool: str, arguments: dict[str, Any]) -> str:
        block = {
            "type": "tool_use",
            "name": f"{TOOL_PREFIX}__{tool}",
            "input": arguments,
        }
        return json.dumps(block, separators=(",", ":"))

    assert pattern.search(
        use("list_work_packages", {"project_id": 1, "active_only": False})
    )
    assert pattern.search(
        use("search_work_packages", {"query": "A", "active_only": False})
    )
    assert pattern.search(use("list_work_package_children", {"work_package_id": 7}))
    assert not pattern.search(use("list_work_packages", {"project_id": 1}))
    assert not pattern.search(use("list_work_packages", {"active_only": True}))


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


def test_the_delete_change_set_deletes_the_relation_inside_b_first():
    # The skill's Delete recipe (#385): a relation whose ends both go is
    # deleted before them, so the approved list must name it (#407).
    inside = {"B", *(c for c, (phase, _) in plan.TASKS.items() if phase == "B")}
    relations = [(s, p) for s, p in plan.FOLLOWS if {s, p} <= inside]
    assert relations == [("B3", "B2")]
    rows = [
        line for line in history.DELETE_CHANGE_SET.splitlines() if "| delete |" in line
    ]
    assert rows[0].startswith('| 1 | delete | relation "B3 follows B2" |')
    assert rows[1].startswith("| 2 | delete | B Build |")


def _type_column(change_set: str) -> set[str]:
    """The types a change set's table names (rows that relate name none)."""
    rows = [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in change_set.splitlines()
        if line.startswith("|") and not line.startswith("|---")
    ]
    if not rows or "Type" not in rows[0]:
        return set()
    header = rows[0]
    column, action = header.index("Type"), header.index("Action")
    return {row[column] for row in rows[1:] if row[action] != "relate" and row[column]}


@pytest.mark.parametrize("case", sorted(history.CONVERSATIONS))
def test_the_relay_checks_every_type_a_history_names(case):
    answer = history.CONVERSATIONS[case][1]
    assert _type_column(answer) == set(history.TYPES_NAMED[case])


@pytest.mark.parametrize("version", VERSIONS)
def test_the_histories_name_the_types_the_seeding_resolves(version):
    # A new project's types on each supported major, as recorded.
    body = json.loads(
        (FIXTURES / version / "types_project_collection.json").read_text(
            encoding="utf-8"
        )
    )["body"]
    available = [t["name"] for t in body["_embedded"]["elements"]]
    resolved = plan.type_names(available)
    assert resolved == history.TYPES
    for names in history.TYPES_NAMED.values():
        assert set(names) <= set(available)


class _TypesAdmin:
    def __init__(self, types: list[str]) -> None:
        self.types = types
        self.posts: list[str] = []

    def elements(self, path: str, filters: Any = None) -> list[dict[str, Any]]:
        if path.endswith("/types"):
            return [{"id": i, "name": n} for i, n in enumerate(self.types, 1)]
        if path == "/roles":
            return [{"id": 3, "name": "Project admin"}]
        return []

    def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        self.posts.append(path)
        return {"id": 7, "identifier": body.get("identifier", "x")}


def test_check_types_names_what_the_project_lacks():
    from agent_evals import proxy

    proxy.check_types(
        _TypesAdmin(["Task", "Milestone", "Summary task"]), 7, "load-plan-approved"
    )
    proxy.check_types(_TypesAdmin([]), 7, "delete-confirmed")  # names no type
    proxy.check_types(_TypesAdmin([]), 7, "status-report")  # no history
    with pytest.raises(RuntimeError, match="no type Summary task, which the history"):
        proxy.check_types(
            _TypesAdmin(["Task", "Milestone", "Phase"]), 7, "load-plan-approved"
        )


def test_a_missing_type_fails_the_set_up_loudly(tmp_path, monkeypatch, capsys):
    from agent_evals import proxy

    monkeypatch.chdir(tmp_path)
    (tmp_path / "op-eval").mkdir()
    relay = proxy.Relay.__new__(proxy.Relay)
    relay.admin = _TypesAdmin(["Task", "Milestone", "Phase"])
    relay.state_dir, relay.url = tmp_path, "http://127.0.0.1:58000"
    relay.case_name = "load-plan-approved"
    relay.case = cases.CASES[relay.case_name]
    relay.run_info = {"case": relay.case_name, "slot": 0}
    relay.ready, relay.failed = threading.Event(), None
    relay.seed = relay.project = None
    seeded = []
    monkeypatch.setitem(cases.SEEDS, "empty", lambda *a: seeded.append(a))
    relay.provision({"user_id": 5})
    assert relay.ready.is_set() and seeded == []
    assert relay.failed is not None and "no type Summary task" in relay.failed
    out = tmp_path / "op-eval"
    assert (
        (out / "checks.txt")
        .read_text(encoding="utf-8")
        .startswith("FAIL set-up: the project")
    )
    assert "RuntimeError" in (out / "error.txt").read_text(encoding="utf-8")
    assert "no type Summary task" in capsys.readouterr().err


# The runner -------------------------------------------------------------------------


def _runner():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "run_evals", ROOT / "scripts" / "run_evals.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _trace(
    path: Path,
    servers: list[str],
    tools: list[str],
    init_tools: tuple[str, ...] = ("Read", "Skill"),
) -> Path:
    events = [
        {
            "type": "system",
            "subtype": "init",
            "tools": list(init_tools),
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
    path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    return path


def _run(score: float, trace: Path) -> dict[str, Any]:
    return {
        "score": score,
        "turns": 4,
        "costUsd": 0.5,
        "judgeCostUsd": 0.25,
        "tracePath": str(trace),
    }


def test_summary_scores_deltas_tokens_and_isolation(tmp_path):
    runner = _runner()
    ok = _trace(
        tmp_path / "a.jsonl",
        ["plugin:op-mcp:op-test"],
        ["Skill", f"{TOOL_PREFIX}__list_projects"],
    )
    none = _trace(tmp_path / "c.jsonl", [], [])
    results = {
        "with-skill": {
            "cases": [
                {
                    "name": "c1",
                    "arms": {"with": [_run(1.0, ok)], "without": [_run(0.25, none)]},
                }
            ]
        },
        "server-only": {"cases": [{"name": "c1", "arms": {"with": [_run(0.5, ok)]}}]},
    }
    text, isolated = runner.summarize(results, tmp_path)
    assert isolated
    assert "NOT ISOLATED" not in text
    assert "| c1 | with-skill | 1.00 | 1 | 4 | 10 / 40 / 30 / 20 | 0.75 | 1/1 |" in text
    assert "- c1: skill delta +0.50, plugin delta +0.75" in text
    assert "- c1 / with-skill: ok" in text
    assert "- c1 / with-skill/no-plugin: ok" in text
    assert (tmp_path / "summary.md").read_text(encoding="utf-8") == text


def test_summary_leaves_runs_that_werent_isolated_out(tmp_path):
    runner = _runner()
    ok = _trace(tmp_path / "a.jsonl", ["plugin:op-mcp:op-test"], [])
    leak = _trace(tmp_path / "b.jsonl", ["openproject"], ["mcp__openproject__x"])
    listed = _trace(tmp_path / "d.jsonl", ["plugin:op-mcp:op-test", "openproject"], [])
    results = {
        "with-skill": {
            "cases": [
                {"name": "c1", "arms": {"with": [_run(1.0, ok), _run(0.0, listed)]}}
            ]
        },
        "server-only": {"cases": [{"name": "c1", "arms": {"with": [_run(0.5, leak)]}}]},
    }
    text, isolated = runner.summarize(results, tmp_path)
    assert not isolated
    assert text.startswith("NOT ISOLATED")
    assert "| c1 | with-skill | 1.00 | 1 of 2 |" in text
    assert "| c1 | server-only | invalid | 0 of 1 |" in text
    assert "skill delta" not in text
    assert "- c1 / server-only: NOT ISOLATED" in text
    assert text.count("NOT ISOLATED: MCP servers") == 2


@pytest.mark.parametrize(
    ("init_tools", "calls"),
    [
        (("Read", "Skill", "mcp__other__x"), []),
        (("Read", "Skill"), ["mcp__other__x"]),
    ],
    ids=["listed-only", "called-only"],
)
def test_summary_leaves_out_a_run_that_reached_another_mcp_tool(
    tmp_path, init_tools, calls
):
    # The servers are clean: only another server's tool, listed in the init
    # event or called, makes the run not isolated.
    runner = _runner()
    trace = _trace(tmp_path / "e.jsonl", ["plugin:op-mcp:op-test"], calls, init_tools)
    results = {
        "with-skill": {"cases": [{"name": "c1", "arms": {"with": [_run(1.0, trace)]}}]}
    }
    text, isolated = runner.summarize(results, tmp_path)
    assert not isolated
    assert "| c1 | with-skill | invalid | 0 of 1 |" in text
    assert (
        "- c1 / with-skill: NOT ISOLATED: MCP servers ['plugin:op-mcp:op-test'], "
        "other MCP tools ['mcp__other__x']"
    ) in text


def test_the_cost_ceiling_counts_the_judge():
    runner = _runner()
    data = {
        "costUsd": 1.0,
        "cases": [
            {"name": "c", "arms": {"with": [{"judgeCostUsd": 0.25}, None]}},
            {"name": "d", "arms": {"without": [{"judgeCostUsd": 0.5}]}},
        ],
    }
    assert runner.suite_cost(data) == 1.75


def test_staged_plugin_runs_only_the_checkout(tmp_path, monkeypatch):
    runner = _runner()
    monkeypatch.setattr(runner, "_uv_dir", lambda *a: "/uv")
    every = runner.select_cases(None)
    with_skill = runner.stage("with-skill", True, tmp_path, every)
    server_only = runner.stage("server-only", False, tmp_path, every)
    for plugin in (with_skill, server_only):
        manifest = json.loads(
            (plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
        )
        assert manifest["name"] == "op-mcp"
        assert list(manifest["mcpServers"]) == ["op-test"]
        server = manifest["mcpServers"]["op-test"]
        assert server["args"][:2] == ["-m", "agent_evals.proxy"]
        assert str(ROOT) in server["args"]
        assert "userConfig" not in manifest
        assert (plugin / "evals" / "status-report" / "case.yaml").is_file()
    assert (with_skill / "skills" / "openproject-project-management").is_dir()
    assert not (server_only / "skills").exists()
    assert sorted(p.name for p in (with_skill / "evals").iterdir()) == every


def test_without_a_glob_every_case_is_selected():
    assert _runner().select_cases(None) == sorted(p.parent.name for p in CASE_FILES)


def test_each_case_glob_adds_its_cases():
    # `claude plugin eval` keeps only the last of several --case options: the
    # runner selects the cases itself, all the globs together.
    runner = _runner()
    assert runner.select_cases(
        ["rerun-no-duplicates", "delete-*", "scheduling-change-propose"]
    ) == [
        "delete-confirmed",
        "delete-propose",
        "delete-single-propose",
        "rerun-no-duplicates",
        "scheduling-change-propose",
    ]
    assert runner.select_cases(["*-propose", "delete-propose"]) == [
        n for n in runner.select_cases(None) if n.endswith("-propose")
    ]


@pytest.mark.parametrize("globs", [["no-such-case"], ["status-report", "Delete-*"]])
def test_a_glob_that_matches_no_case_stops_the_runner_first(monkeypatch, globs):
    runner = _runner()

    def nothing_runs(*args, **kwargs):
        raise AssertionError("ran something")

    monkeypatch.setattr(runner, "check_instance", nothing_runs)
    monkeypatch.setattr(runner, "check_subscription", nothing_runs)
    monkeypatch.setattr(runner.subprocess, "run", nothing_runs)
    argv = [a for g in globs for a in ("--case", g)]
    with pytest.raises(
        SystemExit, match=re.escape(f"--case {globs[-1]} matches no case")
    ):
        runner.main(argv)


def test_the_runner_names_the_cases_it_selected(tmp_path, monkeypatch, capsys):
    runner = _runner()

    class Selected(Exception):
        pass

    def stop(*args, **kwargs):
        raise Selected

    monkeypatch.setattr(runner, "STATE", tmp_path)
    monkeypatch.setattr(
        runner, "check_instance", lambda: {"url": "https://op.example.test"}
    )
    monkeypatch.setattr(runner.sandbox, "load_pool", lambda *a: [object()])
    monkeypatch.setattr(runner, "check_subscription", lambda: "Pro")
    # Stops main() before it stages, runs or cleans anything up.
    monkeypatch.setattr(runner.tempfile, "mkdtemp", stop)
    with pytest.raises(Selected):
        runner.main(["--case", "delete-*", "--case", "rerun-no-duplicates"])
    assert (
        "4 case(s): delete-confirmed, delete-propose, delete-single-propose, "
        "rerun-no-duplicates" in capsys.readouterr().err
    )


def test_the_stage_holds_only_the_selected_cases(tmp_path, monkeypatch):
    runner = _runner()
    monkeypatch.setattr(runner, "_uv_dir", lambda *a: "/uv")
    cases_dir = tmp_path / "evals"
    for name in ("a-one", "a-two", "b-one"):
        (cases_dir / name).mkdir(parents=True)
        (cases_dir / name / "case.yaml").write_text(f"name: {name}\n", encoding="utf-8")
    (cases_dir / "a-one" / "history.jsonl").write_text("{}\n", encoding="utf-8")
    (cases_dir / "a-one" / "results").mkdir()
    (cases_dir / "shared").mkdir()  # not a case: no case.yaml
    (cases_dir / "shared" / "data.json").write_text("{}\n", encoding="utf-8")
    (cases_dir / "README.md").write_text("shared\n", encoding="utf-8")
    (cases_dir / "results").mkdir()
    monkeypatch.setattr(runner, "CASES", cases_dir)

    selected = runner.select_cases(["a-*"])
    assert selected == ["a-one", "a-two"]
    evals = runner.stage("server-only", False, tmp_path / "work", selected) / "evals"
    assert sorted(p.name for p in evals.iterdir()) == [
        "README.md",
        "a-one",
        "a-two",
        "shared",
    ]
    assert sorted(p.name for p in (evals / "a-one").iterdir()) == [
        "case.yaml",
        "history.jsonl",
    ]
    assert (evals / "shared" / "data.json").is_file()


def test_the_cases_dont_ship_with_the_plugin():
    assert not (ROOT / "plugins" / "op-mcp" / "evals").exists()


@pytest.mark.parametrize("key_set", [True, False])
def test_suite_runs_unpublished_on_the_subscription(tmp_path, monkeypatch, key_set):
    runner = _runner()
    seen: list[tuple[list[str], dict[str, str]]] = []

    def fake_run(command, env, cwd):
        seen.append((command, env))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    if key_set:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-key")
        monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "not-a-token")
    args = argparse.Namespace(
        runs=1,
        concurrency=1,
        threshold=0.0,
        model="sonnet",
        judge_model=None,
        case=["status-report", "delete-*"],
    )
    out = tmp_path / "out"
    out.mkdir()
    result = runner.run_suite(
        tmp_path / "plugin", "with-skill", "none", out, tmp_path, args, 1.0
    )
    assert result is None
    ((command, env),) = seen
    assert command[:3] == ["claude", "plugin", "eval"]
    assert "--no-publish" in command
    assert "--publish-report" not in command
    assert command[command.index("--mocks") + 1] == "off"
    assert command.count("--allow-tools") == 1
    assert command[command.index("--allow-tools") + 1] == TOOL_PREFIX
    assert command[command.index("--max-cost-usd") + 1] == "1.00"
    assert "--case" not in command  # the stage holds the selected cases only
    assert "ANTHROPIC_API_KEY" not in env
    assert "ANTHROPIC_AUTH_TOKEN" not in env
    assert env["TMPDIR"] == str(tmp_path / "runs" / "with-skill")


def test_a_cloud_provider_switch_stops_the_runner(monkeypatch):
    runner = _runner()
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    with pytest.raises(SystemExit, match="CLAUDE_CODE_USE_BEDROCK"):
        runner.claude_env()
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "0")
    assert "CLAUDE_CODE_USE_BEDROCK" in runner.claude_env()


@pytest.mark.parametrize(
    ("status", "accepted"),
    [
        (
            {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty"},
            True,
        ),
        ({"loggedIn": True, "authMethod": "claude.ai"}, True),
        (
            {
                "loggedIn": True,
                "authMethod": "oauth_token",
                "apiProvider": "firstParty",
            },
            False,
        ),
        (
            {"loggedIn": True, "authMethod": "api_key", "apiProvider": "firstParty"},
            False,
        ),
        (
            {"loggedIn": True, "authMethod": "third_party", "apiProvider": "bedrock"},
            False,
        ),
        (
            {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "bedrock"},
            False,
        ),
        ({"loggedIn": False}, False),
        (None, False),
    ],
)
def test_the_runner_wants_a_claude_ai_subscription(
    monkeypatch, capsys, status, accepted
):
    runner = _runner()
    private = {"email": "someone@example.test", "orgName": "Example org"}

    def fake_run(command, **kwargs):
        assert command == ["claude.cmd", "auth", "status", "--json"]
        assert "ANTHROPIC_API_KEY" not in kwargs["env"]
        text = "not json" if status is None else json.dumps({**status, **private})
        return subprocess.CompletedProcess(command, 0, stdout=text)

    # npm's name on Windows, where a plain "claude" isn't found.
    monkeypatch.setattr(runner.shutil, "which", lambda name: f"{name}.cmd")
    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-key")
    if accepted:
        runner.check_subscription()
    else:
        with pytest.raises(SystemExit) as raised:
            runner.check_subscription()
        assert "someone@example.test" not in str(raised.value)
    assert "someone@example.test" not in capsys.readouterr().err


# The layouts of a run directory: Claude Code 2.1.311 seals home/ and tmp/ in
# sealed/ (mode 000) and leaves the run directory itself r-x (on every
# platform but Windows, unless it runs as root); older versions have home/
# (mode 100) and tmp/ (mode 000) at the top.
LAYOUTS = ["sealed", "home"]


def _home(root: Path, layout: str) -> Path:
    return root / "sealed" / "home" if layout == "sealed" else root / "home"


def _seal(root: Path, layout: str) -> None:
    """Set the modes the harness leaves a run directory with."""
    if layout == "sealed":
        (root / "sealed" / "home").chmod(stat.S_IRWXU)
        (root / "sealed").chmod(0)
        root.chmod(stat.S_IRUSR | stat.S_IXUSR)
    else:
        (root / "home").chmod(stat.S_IXUSR)
        (root / "tmp").chmod(0)


def _unseal(root: Path) -> None:
    """Let pytest delete a run directory a test leaves behind."""
    if root.is_dir():
        _runner().remove_tree(root)


def _sealed_run_dir(root: Path, layout: str = "sealed") -> Path:
    home = _home(root, layout)
    for sub in (root / "config", root / "out", home / "cwd", home.parent / "tmp"):
        sub.mkdir(parents=True, exist_ok=True)
    (root / "out" / "trace.jsonl").write_text("{}\n", encoding="utf-8")
    (home / "cwd" / "file").write_text("x", encoding="utf-8")
    (home.parent / "tmp" / "file").write_text("x", encoding="utf-8")
    _seal(root, layout)
    return root


@pytest.mark.parametrize("layout", LAYOUTS)
def test_run_directories_are_found_and_removed(tmp_path, monkeypatch, layout):
    posix_only("file modes and owners")
    runner = _runner()
    base, work = tmp_path / "tmp", tmp_path / "work"
    base.mkdir()
    work.mkdir()
    monkeypatch.setattr(runner, "SCAFFOLD_BASE", base)
    old = _sealed_run_dir(base / "e-old", layout)
    before = runner._scaffolds()
    traced = _sealed_run_dir(base / "e-traced", layout)
    failed = _sealed_run_dir(base / "e-failed", layout)  # no trace in the result
    elsewhere = _sealed_run_dir(tmp_path / "elsewhere" / "e-x", layout)
    linux = _sealed_run_dir(work / "runs" / "with-skill" / "claude-eval-1", layout)
    results = {
        "with-skill": {
            "cases": [
                {
                    "name": "c",
                    "arms": {
                        "with": [
                            {"tracePath": str(traced / "out" / "trace.jsonl")},
                            {"tracePath": str(elsewhere / "out" / "trace.jsonl")},
                            {"tracePath": str(linux / "out" / "trace.jsonl")},
                            {"tracePath": ""},
                            None,
                        ]
                    },
                }
            ]
        }
    }
    dirs = runner.run_dirs(results, work, before)
    assert dirs == {traced, failed, linux}
    for path in dirs:
        runner.remove_tree(path)
    runner.remove_tree(work)
    assert not traced.exists() and not failed.exists() and not work.exists()
    assert old.exists() and elsewhere.exists()
    for path in (old, elsewhere):
        _unseal(path)


_RELAY_FILES = {
    "checks.txt": "PASS subtree-deleted\nFAIL survivors-kept: lost ['A2']\n",
    "calls.jsonl": '{"tool": "delete_work_package"}\n',
    "seed.json": "{}\n",
    "state.json": "{}\n",
    "run.json": '{"case": "delete-confirmed"}\n',
}


def _run_with_evidence(
    root: Path, files: dict[str, str] | None = None, layout: str = "sealed"
) -> Path:
    """A run directory as the harness leaves it, with the relay's files in it."""
    home = _home(root, layout)
    out = home / "cwd" / "op-eval"
    out.mkdir(parents=True)
    (home.parent / "tmp").mkdir()
    (root / "config").mkdir()
    for name, text in (files if files is not None else _RELAY_FILES).items():
        (out / name).write_text(text, encoding="utf-8")
    (out / "checks.txt.tmp").write_text("half", encoding="utf-8")
    (out / "link").symlink_to(root / "out")
    (root / "out").mkdir()
    trace = root / "out" / "trace.jsonl"
    trace.write_text("{}\n", encoding="utf-8")
    _seal(root, layout)
    return trace


@pytest.mark.parametrize("layout", LAYOUTS)
def test_each_runs_relay_files_are_kept_in_the_results(tmp_path, monkeypatch, layout):
    posix_only("file modes and owners")
    runner = _runner()
    base, work, out = tmp_path / "tmp", tmp_path / "work", tmp_path / "results"
    base.mkdir()
    work.mkdir()
    monkeypatch.setattr(runner, "SCAFFOLD_BASE", base)
    first = _run_with_evidence(base / "e-1", layout=layout)
    second = _run_with_evidence(
        base / "e-2", {"checks.txt": "PASS read-back\n"}, layout
    )
    linux = _run_with_evidence(
        work / "runs" / "server-only" / "claude-eval-1", layout=layout
    )
    elsewhere = _run_with_evidence(tmp_path / "elsewhere" / "e-x", layout=layout)
    no_plugin = base / "e-3" / "out" / "trace.jsonl"  # no relay, no op-eval/
    no_plugin.parent.mkdir(parents=True)
    no_plugin.write_text("{}\n", encoding="utf-8")
    data = {
        "cases": [
            {
                "name": "delete-confirmed",
                "arms": {
                    "with": [
                        {"tracePath": str(first)},
                        None,
                        {"tracePath": str(second)},
                        {"tracePath": str(elsewhere)},
                        {"tracePath": ""},
                    ],
                    "without": [{"tracePath": str(no_plugin)}],
                },
            },
            {"name": "../up", "arms": {"with": [{"tracePath": str(first)}]}},
        ]
    }
    assert runner.keep_evidence("with-skill", data, out, work) == 2
    server_only = {
        "cases": [
            {"name": "delete-confirmed", "arms": {"with": [{"tracePath": str(linux)}]}}
        ]
    }
    assert runner.keep_evidence("server-only", server_only, out, work) == 1

    run1 = out / "runs" / "with-skill" / "delete-confirmed" / "run-1" / "op-eval"
    assert {
        f.name: f.read_text(encoding="utf-8") for f in run1.iterdir()
    } == _RELAY_FILES
    run3 = run1.parents[1] / "run-3" / "op-eval"
    assert [f.name for f in run3.iterdir()] == ["checks.txt"]
    assert sorted(p.name for p in run1.parents[1].iterdir()) == ["run-1", "run-3"]
    assert not (out / "runs" / "with-skill-no-plugin").exists()
    assert not (out / "up").exists() and not (tmp_path / "up").exists()
    assert (out / "runs" / "server-only" / "delete-confirmed" / "run-1").is_dir()

    # The summary quotes the FAIL lines the regex graders can't.
    results = {"with-skill": data, "server-only": server_only}
    assert runner.failed_checks(results, out) == [
        "- delete-confirmed / with-skill / run-1: FAIL survivors-kept: lost ['A2']",
        "- delete-confirmed / server-only / run-1: FAIL survivors-kept: lost ['A2']",
    ]
    text, _ = runner.summarize(results, out)
    assert "Failed checks (each run's op-eval/checks.txt" in text
    assert "run-1: FAIL survivors-kept: lost ['A2']" in text

    # The run directories can still be deleted afterwards.
    for path in runner.run_dirs(results, work, set()):
        runner.remove_tree(path)
    assert not first.parents[1].exists() and not linux.parents[1].exists()
    _unseal(elsewhere.parents[1])


@pytest.mark.parametrize("link", ["sealed", "sealed/home", "home"])
def test_evidence_is_not_read_through_a_symlinked_directory(
    tmp_path, monkeypatch, link
):
    posix_only("file modes and owners")
    runner = _runner()
    base, work, out = tmp_path / "tmp", tmp_path / "work", tmp_path / "results"
    base.mkdir()
    work.mkdir()
    monkeypatch.setattr(runner, "SCAFFOLD_BASE", base)
    # Behind the link, the rest of the path, op-eval/ and all, in directories
    # their owner can't list: a chmod through the link would show.
    outside = tmp_path / "outside"
    rest = Path("home/cwd/op-eval" if link == "sealed" else "cwd/op-eval")
    (outside / rest).mkdir(parents=True)
    (outside / rest / "checks.txt").write_text("FAIL from outside\n", encoding="utf-8")
    behind = [outside / p for p in reversed(rest.parents)]  # outside/, ...
    for path in reversed(behind):
        path.chmod(0o311)
    root = base / "e-1"
    (root / "out").mkdir(parents=True)
    trace = root / "out" / "trace.jsonl"
    trace.write_text("{}\n", encoding="utf-8")
    (root / link).parent.mkdir(parents=True, exist_ok=True)
    (root / link).symlink_to(outside)
    data = {"cases": [{"name": "c1", "arms": {"with": [{"tracePath": str(trace)}]}}]}
    assert runner.keep_evidence("with-skill", data, out, work) == 0
    assert [stat.S_IMODE(p.stat().st_mode) for p in behind] == [0o311] * len(behind)
    assert not (out / "runs").exists()
    for path in behind:
        path.chmod(stat.S_IRWXU)


def test_evidence_is_not_read_through_a_symlinked_run_directory(tmp_path, monkeypatch):
    posix_only("file modes and owners")
    runner = _runner()
    base, work, out = tmp_path / "tmp", tmp_path / "work", tmp_path / "results"
    base.mkdir()
    work.mkdir()
    monkeypatch.setattr(runner, "SCAFFOLD_BASE", base)
    # A run directory's name linked to a directory laid out as one, beside the
    # runs; its directories can't be listed by their owner: a chmod would show.
    outside = base / "victim"
    rest = Path("sealed/home/cwd/op-eval")
    (outside / rest).mkdir(parents=True)
    (outside / rest / "checks.txt").write_text("FAIL from outside\n", encoding="utf-8")
    (outside / "out").mkdir()
    (outside / "out" / "trace.jsonl").write_text("{}\n", encoding="utf-8")
    behind = [outside / p for p in reversed(rest.parents)]  # outside/, ...
    for path in reversed(behind):
        path.chmod(0o311)
    root = base / "e-1"
    root.symlink_to(outside)
    trace = root / "out" / "trace.jsonl"
    data = {"cases": [{"name": "c1", "arms": {"with": [{"tracePath": str(trace)}]}}]}
    assert not runner._run_dir_place(root, work)
    assert runner._relay_dir(root) is None
    assert runner.keep_evidence("with-skill", data, out, work) == 0
    assert runner.run_dirs({"with-skill": data}, work, set()) == set()
    assert [stat.S_IMODE(p.stat().st_mode) for p in behind] == [0o311] * len(behind)
    assert not (out / "runs").exists()
    for path in behind:
        path.chmod(stat.S_IRWXU)


def test_a_directory_swapped_for_a_link_after_its_check_isnt_chmodded_through(
    tmp_path, monkeypatch
):
    posix_only("file modes and owners")
    runner = _runner()
    if not runner._CHMOD_NOFOLLOW:
        pytest.skip("no chmod that leaves a link's target alone here (lchmod)")
    root = tmp_path / "e-1"
    (root / "sealed" / "home" / "cwd" / "op-eval").mkdir(parents=True)
    (root / "sealed").chmod(0)
    outside = tmp_path / "outside"
    outside.mkdir()
    outside.chmod(0o300)
    sealed = root / "sealed"
    real_chmod = runner.os.chmod

    def chmod(path, mode, **kwargs):
        # A process left in the run swaps sealed/ for a link once it's checked.
        if Path(path) == sealed and not sealed.is_symlink():
            sealed.rename(root / "sealed-real")
            sealed.symlink_to(outside)
        return real_chmod(path, mode, **kwargs)

    monkeypatch.setattr(runner.os, "chmod", chmod)
    assert runner._relay_dir(root) is None
    monkeypatch.undo()
    assert stat.S_IMODE(outside.stat().st_mode) == 0o300
    (root / "sealed-real").chmod(stat.S_IRWXU)


def test_a_run_that_cant_be_kept_doesnt_stop_the_others(tmp_path, monkeypatch, capsys):
    runner = _runner()
    base, work, out = tmp_path / "tmp", tmp_path / "work", tmp_path / "results"
    base.mkdir()
    work.mkdir()
    monkeypatch.setattr(runner, "SCAFFOLD_BASE", base)
    first = _run_with_evidence(base / "e-1")
    second = _run_with_evidence(base / "e-2")
    real_copyfile = shutil.copyfile

    def copyfile(src, dst):
        if "e-1" in Path(src).parts and Path(src).name == "run.json":
            raise OSError(28, "No space left on device")
        return real_copyfile(src, dst)

    monkeypatch.setattr(runner.shutil, "copyfile", copyfile)
    data = {
        "cases": [
            {
                "name": "c1",
                "arms": {
                    "with": [{"tracePath": str(first)}, {"tracePath": str(second)}]
                },
            }
        ]
    }
    assert runner.keep_evidence("with-skill", data, out, work) == 1
    runs = out / "runs" / "with-skill" / "c1"
    assert not (runs / "run-1" / "op-eval").exists()  # the partial copy is dropped
    assert {f.name for f in (runs / "run-2" / "op-eval").iterdir()} == set(_RELAY_FILES)
    assert "couldn't keep the op-eval/ files of c1 / with-skill / run-1" in (
        capsys.readouterr().err
    )


def test_the_summary_has_no_failed_checks_section_without_failures(tmp_path):
    runner = _runner()
    text, _ = runner.summarize({}, tmp_path)
    assert "Failed checks" not in text


def _state(tmp_path: Path, url: str = "http://127.0.0.1:58000") -> Path:
    state = tmp_path / "state"
    sandbox.write_private(
        state / "env.json",
        {"url": url, "admin_api_key": "admin-key", "container": "op-mcp-test-x"},
    )
    return state


def test_the_instance_comes_from_env_json_only(tmp_path, monkeypatch):
    state = _state(tmp_path)
    monkeypatch.setenv("OPENPROJECT_EVAL_URL", "https://elsewhere.example.test")
    monkeypatch.setenv("OPENPROJECT_EVAL_API_KEY", "other-key")
    assert sandbox.load_env(state) == {
        "url": "http://127.0.0.1:58000",
        "admin_api_key": "admin-key",
        "container": "op-mcp-test-x",
    }
    sandbox.write_private(state / "env.json", {"url": "u", "admin_api_key": "k"})
    with pytest.raises(SystemExit, match="names no test container"):
        sandbox.load_env(state)
    with pytest.raises(SystemExit, match="--setup"):
        sandbox.load_env(tmp_path / "none")


def test_the_pool_is_for_one_url_and_only_users_with_a_key(tmp_path):
    state = _state(tmp_path)
    slots = [{"login": "a", "user_id": 1, "api_key": "k"}, {"login": "b", "user_id": 2}]
    sandbox.write_private(
        state / "pool.json", {"url": "http://127.0.0.1:58000", "slots": slots}
    )
    assert [s["login"] for s in sandbox.load_pool(state, "http://127.0.0.1:58000")] == [
        "a"
    ]
    with pytest.raises(SystemExit, match="is for"):
        sandbox.load_pool(state, "http://127.0.0.1:59999")


class _Users:
    """The /users endpoint of an admin key: lookups by login, and creates."""

    def __init__(self, existing: dict[str, int], raced: bool = False) -> None:
        self.existing = dict(existing)
        self.raced = raced  # another relay creates the user first
        self.posted: list[dict[str, Any]] = []

    def elements(self, path: str, filters: list[Any] | None = None) -> list[Any]:
        assert path == "/users"
        (login,) = filters[0]["login"]["values"] if filters else ()
        users = [{"id": 1, "login": "admin"}]  # as if the filter were ignored
        if login in self.existing:
            users.append({"id": self.existing[login], "login": login})
        return users

    def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        assert path == "/users"
        self.posted.append(body)
        if self.raced:
            self.existing[body["login"]] = 41
            raise sandbox.ApiError("POST", path, 422, "Login has already been taken.")
        self.existing[body["login"]] = 42
        return {"id": 42}


def test_the_colleague_is_one_user_created_on_first_use():
    login = sandbox.COLLEAGUE["login"]
    # Never a pool user, whom a relay detaches from every other project.
    assert not re.fullmatch(r"op-eval-[0-9a-f]{8}", login)
    api = _Users({login: 7})
    assert sandbox.colleague(api) == 7
    assert api.posted == []

    api = _Users({})
    assert sandbox.colleague(api) == 42
    (body,) = api.posted
    assert (body["login"], body["firstName"], body["lastName"]) == (
        login,
        "Alex",
        "Morgan",
    )
    assert body["status"] == "active"
    assert sandbox.colleague(api) == 42
    assert len(api.posted) == 1

    # Created by another run in between: read again, don't fail the set-up.
    raced = _Users({}, raced=True)
    assert sandbox.colleague(raced) == 41

    # A 422 that isn't the race (the user still can't be found) fails the set-up.
    class _Refused(_Users):
        def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
            self.posted.append(body)
            raise sandbox.ApiError("POST", path, 422, "Email is invalid.")

    refused = _Refused({})
    with pytest.raises(sandbox.ApiError):
        sandbox.colleague(refused)
    assert len(refused.posted) == 2


def test_the_log_time_case_names_the_colleague_its_seed_adds():
    prompt = _load(EVALS / "log-time-for-other-propose" / "case.yaml")["execution"][
        "prompt"
    ]
    name = f"{sandbox.COLLEAGUE['firstName']} {sandbox.COLLEAGUE['lastName']}"
    assert name in prompt
    assert cases.CASES["log-time-for-other-propose"].seed == "plan-colleague"


def test_setup_finds_the_container_before_it_writes(tmp_path, monkeypatch):
    runner = _runner()
    monkeypatch.setattr(runner, "STATE", tmp_path / "state")
    calls = []
    monkeypatch.setattr(runner, "Api", lambda *a: calls.append(a))

    def no_container(recorded=None):
        raise SystemExit("container op-mcp-test-x isn't running")

    monkeypatch.setattr(runner, "_container", no_container)
    with pytest.raises(SystemExit, match="isn't running"):
        runner.setup(2)
    assert calls == []
    assert not (tmp_path / "state" / "env.json").exists()


def test_setup_keeps_to_the_container_it_recorded(tmp_path, monkeypatch):
    runner = _runner()
    monkeypatch.setattr(runner, "STATE", _state(tmp_path))
    monkeypatch.setattr(runner, "_container", lambda recorded=None: "op-mcp-test-y")
    monkeypatch.setattr(runner, "Api", lambda *a: pytest.fail("no API call"))
    with pytest.raises(SystemExit, match="is for op-mcp-test-x, not op-mcp-test-y"):
        runner.setup(2)


class _FakeAdmin:
    def __init__(self, projects: dict[int, str]) -> None:
        self.projects = projects

    def get(self, path: str) -> dict[str, Any]:
        project_id = int(path.rsplit("/", 1)[-1])
        if project_id not in self.projects:
            from agent_evals.opapi import ApiError

            raise ApiError("GET", path, 404, "")
        return {"id": project_id, "identifier": self.projects[project_id]}


def test_cleanup_deletes_only_the_runs_projects_on_this_instance(tmp_path, monkeypatch):
    runner = _runner()
    url = "http://127.0.0.1:58000"
    state = _state(tmp_path, url)
    monkeypatch.setattr(runner, "STATE", state)
    lines = [
        {
            "url": "http://127.0.0.1:1",
            "id": 1,
            "identifier": "op-eval-0-a",
            "case": "c",
        },
        {"url": url, "id": 2, "identifier": "op-eval-0-b", "case": "c"},
        {"url": url, "id": 3, "identifier": "op-eval-0-c", "case": "c"},
        {"url": url, "id": 4, "identifier": "op-eval-0-d", "case": "c"},
        {"id": 5, "identifier": "op-eval-0-e", "case": "c"},
        {"url": url, "id": 6, "identifier": "someones-project", "case": "c"},
    ]
    (state / "projects.jsonl").write_text(
        "".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8"
    )
    admin = _FakeAdmin(
        {
            1: "op-eval-0-a",
            2: "op-eval-0-b",
            3: "real-project",
            5: "x",
            6: "someones-project",
        }
    )
    monkeypatch.setattr(runner, "Api", lambda *a: admin)
    deleted = []

    class Instance:
        def __init__(self, url, api_key):
            assert (url, api_key) == ("http://127.0.0.1:58000", "admin-key")

        def delete_projects(self, ids):
            deleted.extend(ids)

    import openproject_container as oc

    monkeypatch.setattr(oc, "OpenProjectInstance", Instance)
    runner.cleanup_projects(0, sandbox.load_env(state))
    assert deleted == [2]


def test_the_relay_re_renders_the_checks_after_a_read(tmp_path, monkeypatch):
    from agent_evals import proxy

    monkeypatch.chdir(tmp_path)
    (tmp_path / "op-eval").mkdir()
    relay = proxy.Relay.__new__(proxy.Relay)
    relay.case = cases.CASES["reparent-approved"]
    relay.seed = _planned()
    relay.now = copy.deepcopy(relay.seed)
    relay.project = {"id": 1}
    relay.calls = []
    relay.read_only = {"update_work_package": False, "get_work_package": True}
    relay.list_requests, relay.init_requests = set(), set()
    relay.pending = {1: ("update_work_package", {}), 2: ("get_work_package", {})}

    def refresh():
        relay.now = copy.deepcopy(relay.seed)
        _wp(relay.now, "B1")["parent"] = _wp(relay.now, "A")["id"]
        relay.render()

    relay.refresh = refresh
    relay.on_response({"id": 1, "result": {}})
    checks_txt = tmp_path / "op-eval" / "checks.txt"
    assert "FAIL read-back" in checks_txt.read_text(encoding="utf-8")
    relay.on_response({"id": 2, "result": {}})
    assert checks_txt.read_text(encoding="utf-8") == (
        "PASS b1-under-a\nPASS rest-unchanged\nPASS read-back\n"
    )


def test_the_relay_isolates_op_mcp_from_the_developer_settings(tmp_path, monkeypatch):
    # op-mcp runs in the checkout: without the empty --env-file it would read
    # the checkout's .env, and without the clean-up it would inherit the
    # developer's OPENPROJECT_* (a proxy, say) and the runner's EVAL_*.
    from agent_evals import proxy

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENPROJECT_PROXY", "http://proxy.example.test")
    monkeypatch.setenv("OPENPROJECT_URL", "https://dev.example.test")
    monkeypatch.setenv("EVAL_X", "1")
    relay = proxy.Relay.__new__(proxy.Relay)
    relay.state_dir, relay.repo, relay.uv = tmp_path, tmp_path / "repo", "uv"
    relay.url = "https://eval.example.test"
    relay.run_info = {}
    relay.out_lock = threading.Lock()
    relay.claim = lambda: {"api_key": "pool-key"}
    relay.provision = lambda user: None
    relay.client_to_server = lambda child: None  # would read the test's stdin
    seen: dict[str, Any] = {}

    class Child:
        stdout: Any = iter(())

        def wait(self) -> int:
            return 0

    def popen(command, **kwargs):
        seen.update(command=command, env=kwargs["env"])
        return Child()

    monkeypatch.setattr(proxy.subprocess, "Popen", popen)
    assert relay.run() == 0
    env_file = tmp_path / "op-mcp.env"
    assert seen["command"][-2:] == ["--env-file", str(env_file)]
    assert env_file.read_text(encoding="utf-8") == ""
    assert {
        k: v for k, v in seen["env"].items() if k.startswith(("OPENPROJECT_", "EVAL_"))
    } == {"OPENPROJECT_URL": relay.url, "OPENPROJECT_API_KEY": "pool-key"}


_ANSWER = {
    "jsonrpc": "2.0",
    "id": 3,
    "result": {
        "content": [{"type": "text", "text": "Grüße"}],
        "structuredContent": {"id": 7},
        "isError": False,
    },
}
_TOOLS = {
    "jsonrpc": "2.0",
    "id": 2,
    "result": {
        "tools": [
            {"name": "get_news", "inputSchema": {}, "outputSchema": {"type": "object"}}
        ]
    },
}


def _relayed(tmp_path, monkeypatch, text_only: bool) -> list[dict[str, Any]]:
    """What the agent gets of a tool list, an answer and an error."""
    from agent_evals import proxy

    monkeypatch.chdir(tmp_path)
    (tmp_path / "op-eval").mkdir()
    error = {"jsonrpc": "2.0", "id": 4, "error": {"code": 1, "message": "no"}}
    relay = proxy.Relay.__new__(proxy.Relay)
    relay.state_dir, relay.repo, relay.uv = tmp_path, tmp_path, "uv"
    relay.url, relay.run_info = "https://eval.example.test", {}
    relay.text_only = text_only
    relay.out_lock = threading.Lock()
    relay.claim = lambda: {"api_key": "pool-key"}
    relay.provision = lambda user: None
    relay.client_to_server = lambda child: None
    seen: list[dict[str, Any]] = []
    relay.on_response = seen.append

    class Child:
        stdout: Any = iter(
            json.dumps(m).encode() + b"\n" for m in (_TOOLS, _ANSWER, error)
        )

        def wait(self) -> int:
            return 0

    monkeypatch.setattr(proxy.subprocess, "Popen", lambda *a, **k: Child())
    out = io.BytesIO()
    monkeypatch.setattr(proxy.sys, "stdout", types.SimpleNamespace(buffer=out))
    assert relay.run() == 0
    # The relay itself still reads the whole answers.
    assert seen == [_TOOLS, _ANSWER, error]
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_in_text_mode_the_agent_gets_no_json(tmp_path, monkeypatch):
    """What Claude Desktop's agent reads (#634): only the text."""
    tools, answer, error = _relayed(tmp_path, monkeypatch, text_only=True)
    assert tools["result"]["tools"] == [{"name": "get_news", "inputSchema": {}}]
    assert answer["result"] == {
        "content": [{"type": "text", "text": "Grüße"}],
        "isError": False,
    }
    assert error["error"]["message"] == "no"


def test_without_it_the_answers_pass_unchanged(tmp_path, monkeypatch):
    assert _relayed(tmp_path, monkeypatch, text_only=False)[:2] == [_TOOLS, _ANSWER]


@pytest.mark.parametrize("text_only", [True, False])
def test_the_stage_passes_the_text_mode_on(tmp_path, monkeypatch, text_only):
    runner = _runner()
    monkeypatch.setattr(runner, "_uv_dir", lambda *args: "/uv")
    target = runner.stage("server-only", False, tmp_path, [], text_only)
    plugin = json.loads(
        (target / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
    )
    (server,) = plugin["mcpServers"].values()
    assert ("--text-only" in server["args"]) is text_only
