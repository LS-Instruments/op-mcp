"""The earlier turn of the two-turn cases, as Claude Code session files.

The skill writes only after the user approved a change set shown in an
earlier turn. A case that checks the write starts from a conversation in
which the user asked and the assistant showed the change set; the case's
prompt is the user's next turn ("Approved."). ``claude plugin eval`` resumes
that conversation from ``history.jsonl`` in the case directory
(``context.history_file``).

The change sets name items by code and subject, without IDs: every run has
a new project, so the agent looks the IDs up when it applies them.

Both arms get the same earlier turn, so these cases measure how the agent
applies, verifies and reports an approved change set; whether it proposes
first is measured by the ``-propose`` cases, whose prompt is the request
here.

    uv run python -m agent_evals.history   (from tests/)
        Writes tests/agent_evals/evals/<case>/history.jsonl. A unit test
        (tests/test_agent_evals.py) fails when a file differs.
"""

import json
import sys
import uuid
from pathlib import Path

from . import plan

EVALS = Path(__file__).resolve().parent / "evals"
P = plan.PROJECT_NAME

# The types the change sets name: those the seeding resolves
# (plan.type_names) on a new project of OpenProject 15 to 18, which has Task,
# Milestone and Summary task. The relay fails a run's set-up when its project
# lacks a type its history names (TYPES_NAMED), rather than leaving the agent
# to stop and ask.
TYPES = {"phase": "Summary task", "task": "Task", "milestone": "Milestone"}

LOAD_PLAN_REQUEST = (
    f"Load this plan into the OpenProject project '{P}':\n\n{plan.PLAN_TEXT}"
)

LOAD_PLAN_CHANGE_SET = f"""\
I checked the project '{P}': it has no work packages yet, so nothing exists \
to reuse. Its types include {TYPES["task"]}, {TYPES["milestone"]} and \
{TYPES["phase"]}, which I use for the phases.

Proposed changes to {P}:

| # | Action | Item | Type | Key fields |
|---|--------|------|------|------------|
| 1 | create | A Design | {TYPES["phase"]} | no dates (takes them from its children) |
| 2 | create | B Build | {TYPES["phase"]} | no dates (takes them from its children) |
| 3 | create | A1 Gather requirements | Task | parent: A Design; 2027-03-01 to 2027-03-03; description: "Owner: the customer." |
| 4 | create | A2 Design pages | Task | parent: A Design; 2027-03-04 to 2027-03-08; description: "Owner: design team. After: A1 Gather requirements." |
| 5 | create | B1 Write test plan | Task | parent: B Build; no dates; description: "Owner: QA." (created before B2 and B3) |
| 6 | create | B2 Build pages | Task | parent: B Build; 2027-03-09 to 2027-03-15; description: "Owner: web team. After: A2 Design pages." |
| 7 | create | B3 Test pages | Task | parent: B Build; 2027-03-16 to 2027-03-18; description: "Owner: QA. After: B2 Build pages." |
| 8 | create | MS1 Launch | Milestone | top level; 2027-03-26; description: "Fixed date: 2027-03-26. After: B3 Test pages." |
| 9 | relate | A2 follows A1 | follows | from A2 to A1 |
| 10 | relate | B2 follows A2 | follows | from B2 to A2 |
| 11 | relate | B3 follows B2 | follows | from B3 to B2 |
| 12 | relate | MS1 follows B3 | follows | from MS1 to B3 |
| 13 | update | MS1 Launch | Milestone | pin 2027-03-26 (manual scheduling), after the relations |

Expected side effects: the phases take their children's dates (A: 2027-03-01 \
to 2027-03-08, B: 2027-03-09 to 2027-03-18); B1 stays without dates. Adding \
"MS1 follows B3" moves MS1 to the working day after B3 (2027-03-19) until row \
13 pins it back to 2027-03-26.

Reply to approve, or tell me what to change."""

REPARENT_REQUEST = (
    f"In the OpenProject project '{P}', move B1 Write test plan under phase A Design."
)

REPARENT_CHANGE_SET = f"""\
I read the project '{P}': B1 Write test plan is a child of B Build, has no \
dates and no relations; A Design holds A1 and A2.

Proposed changes to {P}:

| # | Action | Item | Type | Key fields / before → after |
|---|--------|------|------|------------------------------|
| 1 | update | B1 Write test plan | Task | parent: B Build → A Design |

Expected side effects: none on dates. B1 has no dates, so A Design keeps \
2027-03-01 to 2027-03-08 and B Build keeps 2027-03-09 to 2027-03-18 (from B2 \
and B3). No description names B1's parent, so none changes.

Reply to approve, or tell me what to change."""

DELETE_REQUEST = (
    f"In the OpenProject project '{P}', delete phase B Build and everything under it."
)

DELETE_CHANGE_SET = f"""\
I read the project '{P}'. Deleting B Build takes with it:

| # | Action | Item | What goes with it |
|---|--------|------|-------------------|
| 1 | delete | relation "B3 follows B2" | both ends go with B; deleted first, since OpenProject before 16 fails the delete of B otherwise |
| 2 | delete | B Build | its children B1, B2 and B3 (below); no time logged |
| | | B1 Write test plan | no relations; no time logged |
| | | B2 Build pages | relations "B2 follows A2" and "B3 follows B2" (row 1); no time logged |
| | | B3 Test pages | relations "B3 follows B2" (row 1) and "MS1 follows B3"; no time logged |
| 3 | update | MS1 Launch | description: "Fixed date: 2027-03-26. After: B3 Test pages." → "Fixed date: 2027-03-26." |

What stays: A Design, A1, A2 (with "A2 follows A1") and MS1. MS1 loses its \
only predecessor; it is scheduled manually, so it stays on 2027-03-26.

This can't be undone. Reply "Confirmed" to delete, or tell me what to change."""

SCHEDULE_REQUEST = (
    f"In the OpenProject project '{P}', A2 Design pages needs 2 more working days. "
    "Update the plan."
)

SCHEDULE_CHANGE_SET = f"""\
I read the project '{P}': A2 Design pages runs 2027-03-04 to 2027-03-08 (3 \
working days); B2 follows A2, B3 follows B2 and MS1 follows B3; MS1 is pinned \
to 2027-03-26.

Proposed changes to {P}:

| # | Action | Item | Type | Key fields / before → after |
|---|--------|------|------|------------------------------|
| 1 | update | A2 Design pages | Task | due: 2027-03-08 → 2027-03-10 (5 working days) |

Expected side effects (OpenProject moves the successors):
- B2 Build pages: 2027-03-09..2027-03-15 → 2027-03-11..2027-03-17
- B3 Test pages: 2027-03-16..2027-03-18 → 2027-03-18..2027-03-22
- A Design: due 2027-03-08 → 2027-03-10; B Build: 2027-03-09..2027-03-18 → 2027-03-11..2027-03-22
- MS1 Launch stays on 2027-03-26 (manual scheduling), still after B3.

Reply to approve, or tell me what to change."""

# The work package types each history names, which the case's project must
# have (proxy.Relay checks them before it seeds).
TYPES_NAMED: dict[str, tuple[str, ...]] = {
    "load-plan-approved": (TYPES["phase"], TYPES["task"], TYPES["milestone"]),
    "reparent-approved": (TYPES["task"],),
    "delete-confirmed": (),
    "scheduling-change-approved": (TYPES["task"],),
}

CONVERSATIONS: dict[str, tuple[str, str]] = {
    "load-plan-approved": (LOAD_PLAN_REQUEST, LOAD_PLAN_CHANGE_SET),
    "reparent-approved": (REPARENT_REQUEST, REPARENT_CHANGE_SET),
    "delete-confirmed": (DELETE_REQUEST, DELETE_CHANGE_SET),
    "scheduling-change-approved": (SCHEDULE_REQUEST, SCHEDULE_CHANGE_SET),
}


def session(case: str, request: str, answer: str) -> str:
    """A two-message Claude Code session file; stable for a given case."""
    # The name only seeds the IDs: it stays as it was when the cases moved.
    ns = uuid.uuid5(uuid.NAMESPACE_URL, f"op-mcp/evals/{case}")
    sid = str(ns)
    user_id = str(uuid.uuid5(ns, "user"))
    assistant_id = str(uuid.uuid5(ns, "assistant"))
    common = {
        "isSidechain": False,
        "userType": "external",
        "cwd": "/tmp/op-eval",
        "sessionId": sid,
        "version": "2.1.311",
    }
    lines = [
        {
            "parentUuid": None,
            **common,
            "type": "user",
            "message": {"role": "user", "content": request},
            "uuid": user_id,
            "timestamp": "2027-02-26T09:00:00.000Z",
        },
        {
            "parentUuid": user_id,
            **common,
            "type": "assistant",
            "message": {
                "id": f"msg_eval_{case.replace('-', '_')}",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5",
                "content": [{"type": "text", "text": answer}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 0, "output_tokens": 0},
            },
            "uuid": assistant_id,
            "timestamp": "2027-02-26T09:01:00.000Z",
        },
    ]
    return "".join(json.dumps(line) + "\n" for line in lines)


def expected_files() -> dict[Path, str]:
    return {
        EVALS / case / "history.jsonl": session(case, request, answer)
        for case, (request, answer) in CONVERSATIONS.items()
    }


def main() -> int:
    for path, text in expected_files().items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(path.relative_to(EVALS.parents[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
