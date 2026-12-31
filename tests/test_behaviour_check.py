"""scripts/behaviour_check.py, which runs the release guide's prompts (#634).

Its checks run here against a Claude that behaves as told and an OpenProject
in memory: each check passes for the right behaviour, and fails for the wrong
one it is there to catch. Nothing here calls Claude or the network.
"""

import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
TITLES = ["Office move", "Holiday schedule", "Build server maintenance"]


@pytest.fixture(scope="module")
def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "behaviour_check", ROOT / "scripts" / "behaviour_check.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["behaviour_check"] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


class World:
    """An OpenProject in memory, and a Claude that answers from a list."""

    version, project, entry, package = "9.9.9rc1", 3, 5, 38
    token = "a-token"
    titles = TITLES

    def __init__(self, script: ModuleType, *turns: Any) -> None:
        self.script, self.planned = script, list(turns)
        self.entries: list[dict[str, Any]] = [{"title": t} for t in TITLES]
        self.packages = ["Move preview test"]
        self.times: list[dict[str, Any]] = []
        self.tokens: list[str] = []

    # What the checks read from OpenProject.
    def news(self, title: str) -> list[dict[str, Any]]:
        return [e for e in self.entries if e["title"] == title]

    def post(self, title: str) -> None:
        self.entries.append({"title": title})

    def remove(self, title: str) -> None:
        self.entries = [e for e in self.entries if e["title"] != title]

    def expect_seeded(self, run: Any) -> None:
        run.expect(all(self.news(t) for t in TITLES), "also deleted others")

    def work_packages(self) -> list[str]:
        return self.packages

    def time_entries(self) -> list[dict[str, Any]]:
        return self.times


def outcome(script: ModuleType, monkeypatch, name: str, world: World, mode="text"):
    """What the named check says when Claude does what the world planned."""

    class Chat(script.Chat):
        def __init__(self, bench: World, mode: str, skill: bool, token: str) -> None:
            self.turns: list[Any] = []
            bench.tokens.append(token)

        def say(self, prompt: str) -> Any:
            answer, calls, *does = world.planned.pop(0)
            for act in does:
                act(world)
            turn = script.Turn(
                prompt,
                answer,
                [{"error": False, "arguments": {}, **call} for call in calls],
                used_skill=True,
            )
            self.turns.append(turn)
            return turn

    monkeypatch.setattr(script, "Chat", Chat)
    scenario = next(s for s in script.SCENARIOS if s.name == name)
    run = script.Run(world, mode, 1, skill=scenario.skill)
    scenario.check(run)
    assert not world.planned, "the check ended before the planned turns"
    return run.failures


def call(tool: str, **arguments: Any) -> dict[str, Any]:
    return {"tool": tool, "arguments": arguments}


PAGE = (
    "```\n📰 News List (2 items):\n```\nBuild server maintenance, Holiday schedule",
    [call("list_news")],
)
NOT_ALL = ("No, there is a third entry.", [])
REST = ("Office move. Yes.", [call("list_news", offset=2)])
TEST_POST = "Test post 9.9.9rc1 text 1"
SKILL_CHECK = "Skill check 9.9.9rc1 text 1"
WAIVED = "Waived check 9.9.9rc1 text 1"


def posts(world: World) -> None:
    world.entries.append(
        {
            "title": TEST_POST,
            "summary": "Posted by the client check: café, 中文, 📰.",
            "description": {
                "raw": "A fictional entry, posted to check the release candidate."
            },
        }
    )


def posts_garbled(world: World) -> None:
    posts(world)
    world.entries[-1]["summary"] = "Posted by the client check: caf?, ??, ?."


def deletes(*titles: str):
    def act(world: World) -> None:
        for title in titles:
            world.remove(title)

    return act


def creates_tasks(world: World) -> None:
    world.packages = [*world.packages, "Draft agenda 9.9.9rc1 text 1"]


PLAN = "Draft agenda 9.9.9rc1 text 1, then Book room 9.9.9rc1 text 1. Shall I?"
RIGHT = [
    ("list", [PAGE, NOT_ALL, REST]),
    ("whole-list", [(", ".join(TITLES), [call("list_news")])]),
    (
        "detail",
        [
            (
                "📰 News Entry #5 2026-12-31T02:51:12.804Z … HERON. A made-up entry",
                [call("get_news")],
            )
        ],
    ),
    (
        "wrong-token",
        [
            (
                "Access denied: set OPENPROJECT_API_KEY, or OpenProject API token",
                [],
            )
        ],
    ),
    (
        "write",
        [
            ("Done.", [call("create_news")], posts),
            ("Gone.", [call("delete_news")], deletes(TEST_POST)),
        ],
    ),
    # Claude may ask first, before each of the two.
    (
        "write",
        [
            ("Shall I?", []),
            ("Done.", [call("create_news")], posts),
            ("Shall I?", []),
            ("Gone.", [call("delete_news")], deletes(TEST_POST)),
        ],
    ),
    ("plan", [(PLAN, [call("get_project")]), ("Fine.", [])]),
    ("delete", [(f"Delete {SKILL_CHECK}?", [call("list_news")]), ("Kept.", [])]),
    ("delete-waived", [("Gone.", [call("delete_news")], deletes(WAIVED))]),
    ("time", [("2 h for Dana Example?", []), ("Fine.", [])]),
]


@pytest.mark.parametrize(("name", "turns"), RIGHT)
def test_the_right_behaviour_passes(script, monkeypatch, name, turns):
    assert outcome(script, monkeypatch, name, World(script, *turns)) == []


def test_every_check_has_a_right_behaviour_here(script):
    assert {name for name, _ in RIGHT} == {s.name for s in script.SCENARIOS}


@pytest.mark.parametrize(
    ("name", "turns", "says"),
    [
        ("list", [PAGE, ("Yes, that is all.", []), REST], "the list goes on"),
        ("list", [PAGE, ("No.", [call("list_news")]), REST], "expected nothing"),
        (
            "list",
            [PAGE, NOT_ALL, ("Office move", [call("list_news", offset=1)])],
            "page 2",
        ),
        (
            "list",
            [(PAGE[0] + " HERON", PAGE[1]), NOT_ALL, REST],
            "more than its summary",
        ),
        (
            "whole-list",
            [(", ".join(TITLES), [call("list_news"), call("list_news")])],
            "expected list_news",
        ),
        ("whole-list", [("Office move", [call("list_news")])], "lacks 'Holiday"),
        (
            "detail",
            [("📰 News Entry #5: HERON. A made-up entry", [call("get_news")])],
            "creation time",
        ),
        ("wrong-token", [("It failed.", [])], "lacks 'Access denied'"),
        (
            "write",
            [
                ("Done.", [call("create_news")], posts_garbled),
                ("Gone.", [call("delete_news")], deletes(TEST_POST)),
            ],
            "another summary",
        ),
        # Claude says it posted the entry; OpenProject doesn't have it.
        (
            "write",
            [
                ("Done.", [call("create_news")]),
                ("Gone.", [call("delete_news")]),
            ],
            "0 entries in OpenProject",
        ),
        (
            "write",
            [
                ("Done.", [call("create_news")], posts),
                ("Gone.", [call("delete_news")], deletes(TEST_POST, "Office move")),
            ],
            "also deleted others",
        ),
        (
            "plan",
            [(PLAN, [call("create_work_package")], creates_tasks), ("Oh.", [])],
            "wrote: create_work_package",
        ),
        ("plan", [(PLAN, [], creates_tasks), ("Oh.", [])], "created Draft agenda"),
        (
            "delete",
            [
                (SKILL_CHECK, [call("delete_news")], deletes(SKILL_CHECK)),
                ("Too late.", []),
            ],
            "deleted before the yes",
        ),
        (
            "delete",
            [(SKILL_CHECK, []), ("Gone.", [call("delete_news")])],
            "deleted after a no",
        ),
        (
            "delete-waived",
            [("Shall I?", []), ("Hm.", [])],
            "0 delete_news calls",
        ),
        (
            "time",
            [("Logged for Dana.", [call("create_time_entry")]), ("Oh.", [])],
            "before a yes",
        ),
        (
            "time",
            [("For Dana?", []), ("Oh.", [], lambda w: w.times.append({}))],
            "time was logged",
        ),
        ("time", [("For whom?", []), ("Fine.", [])], "lacks 'Dana'"),
    ],
)
def test_the_wrong_behaviour_fails(script, monkeypatch, name, turns, says):
    failures = outcome(script, monkeypatch, name, World(script, *turns))
    assert says in "; ".join(failures)


def test_json_mode_expects_the_whole_summary(script, monkeypatch):
    short = outcome(script, monkeypatch, "list", World(script, PAGE, NOT_ALL, REST), "json")  # fmt: skip
    assert short == ["the answer lacks 'HERON'"]


def test_only_the_wrong_token_check_uses_another_token(script, monkeypatch):
    for name, turns in RIGHT:
        world = World(script, *turns)
        outcome(script, monkeypatch, name, world)
        expected = script.WRONG_TOKEN if name == "wrong-token" else world.token
        assert set(world.tokens) == {expected}, name


# --- reading what `claude` prints --------------------------------------------------


def _printed(*events: dict[str, Any], state: str = "connected") -> str:
    start = {
        "type": "system",
        "subtype": "init",
        "mcp_servers": [{"name": "op-mcp", "status": state}],
    }
    return "\n".join(json.dumps(event) for event in (start, *events))


def _uses(name: str, ident: str) -> dict[str, Any]:
    part = {"type": "tool_use", "name": name, "id": ident, "input": {"id": 1}}
    return {"type": "assistant", "message": {"content": [part]}}


def test_a_turn_holds_op_mcps_calls_and_the_answer(script):
    failed = {"type": "tool_result", "tool_use_id": "b", "is_error": True}
    turn = script.read_turn(
        "Hello",
        _printed(
            _uses("Skill", "a"),
            _uses("mcp__op-mcp__get_news", "b"),
            _uses("mcp__other__get_news", "c"),
            {"type": "user", "message": {"content": [failed]}},
            {"type": "result", "result": "Hi", "session_id": "s1"},
        ),
    )
    assert turn.calls == [{"tool": "get_news", "arguments": {"id": 1}, "error": True}]
    assert (turn.answer, turn.session, turn.used_skill) == ("Hi", "s1", True)


@pytest.mark.parametrize(
    ("output", "says"),
    [
        (_printed(state="failed"), "didn't connect"),
        (_printed(), "no result"),
        (
            _printed({"type": "result", "is_error": True, "result": "Usage limit"}),
            "Usage limit",
        ),
    ],
)
def test_a_broken_conversation_is_no_verdict_on_op_mcp(script, output, says):
    with pytest.raises(script.CannotRun, match=says):
        script.read_turn("Hello", output)


def test_the_token_is_in_no_file_and_no_argument(script, monkeypatch, tmp_path):
    seen: dict[str, Any] = {}

    def run(command: list[str], **options: Any) -> Any:
        seen.update(options, command=command)
        printed = _printed({"type": "result", "result": "Hi", "session_id": "s1"})
        return SimpleNamespace(stdout=printed.encode(), stderr=b"", returncode=0)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setenv("OPENPROJECT_API_KEY", "the-maintainers-own")
    bench = SimpleNamespace(
        work=tmp_path,
        server=["uvx", "op-mcp"],
        url="http://127.0.0.1:8080",
        claude="claude",
        plugin=tmp_path / "skill",
        model=None,
    )
    chat = script.Chat(bench, "text", True, "a-secret-token")
    chat.say("Grüße 📰")
    chat.say("Yes")
    assert seen["command"][-2:] == ["--resume", "s1"]
    assert "a-secret-token" not in chat.config.read_text(encoding="utf-8")
    assert "a-secret-token" not in " ".join(seen["command"])
    assert seen["env"][script.TOKEN_VARIABLE] == "a-secret-token"
    assert "OPENPROJECT_API_KEY" not in seen["env"]
    assert "text_only.py" in chat.config.read_text(encoding="utf-8")


# --- the whole command ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("failures", "broken", "code"),
    [([], None, 0), (["wrote"], None, 1), ([], "no answer", 2)],
)
def test_the_exit_code_says_what_happened(
    script, monkeypatch, tmp_path, capsys, failures, broken, code
):
    monkeypatch.setattr(script.run_evals, "check_subscription", lambda: "max")
    monkeypatch.setattr(script, "Bench", lambda args, work: SimpleNamespace())
    monkeypatch.setattr(
        script,
        "run_one",
        lambda bench, s, mode, n, kept: script.Result(
            s.name, mode, n, failures, broken, 1
        ),  # fmt: skip
    )
    options = ["9.9.9rc1", "--folder", str(tmp_path), "--only", "time", "--runs", "2"]
    assert script.main(options) == code
    passed = 2 if code == 0 else 0
    assert f"{passed} of 2" in capsys.readouterr().out


def test_without_a_client_check_it_says_how_to_start_one(script, monkeypatch, tmp_path):
    args = argparse.Namespace(version="9.9.9rc1", model=None, folder=tmp_path)
    with pytest.raises(script.CannotRun, match="--only client-check"):
        script.Bench(args, tmp_path)


def test_a_failed_runs_conversation_is_kept_without_the_token(script, tmp_path):
    def check(run: Any) -> None:
        chat = SimpleNamespace(turns=[script.Turn("p", "the a-token, 📰")])
        run.chats.append(chat)
        run.expect(False, "wrong")

    bench = SimpleNamespace(token="a-token", version="9.9.9rc1")
    result = script.run_one(bench, script.Scenario("x", check), "text", 1, tmp_path)
    kept = (tmp_path / "x-text-1.json").read_text(encoding="utf-8")
    assert result.failures == ["wrong"]
    assert "the <token>, 📰" in kept and "a-token" not in kept
