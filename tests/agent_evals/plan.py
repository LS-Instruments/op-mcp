"""The plan the cases use, and the states a case's project starts in.

It is the plan of the skill acceptance test (docs/skill-acceptance.md): two
phases, five tasks, a milestone pinned to a fixed date, four ``follows``
relations. ``seed`` builds the loaded plan the way the skill says to load it
(phases, dateless before dated children, relations, then the pin), so the
seeded state is the one an agent that follows the skill ends up with.
"""

import re
from typing import Any

from .opapi import Api, ApiError

PROJECT_NAME = "Website relaunch"

PLAN_TEXT = """\
Website relaunch plan. Working days are Monday to Friday.

Phase A Design:
- A1 Gather requirements: 2027-03-01 to 2027-03-03. Owner: the customer.
- A2 Design pages: 3 working days, after A1. Owner: design team.

Phase B Build:
- B1 Write test plan: no dates yet. Owner: QA.
- B2 Build pages: 5 working days, after A2. Owner: web team.
- B3 Test pages: 3 working days, after B2. Owner: QA.

Milestone MS1 Launch: fixed on 2027-03-26, after B3."""

PHASES = {"A": "Design", "B": "Build"}
TASKS = {
    "A1": ("A", "Gather requirements"),
    "A2": ("A", "Design pages"),
    "B1": ("B", "Write test plan"),
    "B2": ("B", "Build pages"),
    "B3": ("B", "Test pages"),
}
OWNERS = {
    "A1": "the customer",
    "A2": "design team",
    "B1": "QA",
    "B2": "web team",
    "B3": "QA",
}
MILESTONE = ("MS1", "Launch", "2027-03-26")
# (successor, predecessor)
FOLLOWS = [("A2", "A1"), ("B2", "A2"), ("B3", "B2"), ("MS1", "B3")]

# The dates of the loaded plan: (start, due).
DATES: dict[str, tuple[str | None, str | None]] = {
    "A": ("2027-03-01", "2027-03-08"),
    "B": ("2027-03-09", "2027-03-18"),
    "A1": ("2027-03-01", "2027-03-03"),
    "A2": ("2027-03-04", "2027-03-08"),
    "B1": (None, None),
    "B2": ("2027-03-09", "2027-03-15"),
    "B3": ("2027-03-16", "2027-03-18"),
    "MS1": ("2027-03-26", "2027-03-26"),
}

CODES = ("A", "B", "A1", "A2", "B1", "B2", "B3", "MS1")

# "A1 Gather requirements", "Phase A Design", "A Design", "MS1 Launch",
# "Milestone MS1 Launch", "[B2] Build pages", "B2: Build pages".
_CODE = re.compile(r"^\s*\[?(?:phase\s+|milestone\s+)?([A-Z]{1,2}\d?)\b", re.I)


def code_of(subject: str) -> str | None:
    """The plan code a subject starts with (A, B, A1 ... MS1), if any."""
    match = _CODE.match(subject)
    if not match:
        return None
    code = match.group(1).upper()
    return code if code in CODES else None


def description(code: str) -> str:
    """The description the seed gives an item: owner and predecessors."""
    lines = []
    if code in OWNERS:
        lines.append(f"Owner: {OWNERS[code]}.")
    if code == MILESTONE[0]:
        lines.append(f"Fixed date: {MILESTONE[2]}.")
    for succ, pred in FOLLOWS:
        if succ == code:
            lines.append(f"After: {pred} {TASKS[pred][1]}.")
    return "\n".join(lines)


# The type names each role takes, in order of preference. A new project on
# OpenProject 15 to 18 has Task, Milestone and Summary task (the default
# types of tests/contract/fixtures/*/types_project_collection.json), so the
# phases get Summary task there.
TYPE_PREFERENCES: dict[str, tuple[str, ...]] = {
    "phase": ("Phase", "Summary task", "Epic", "Task"),
    "task": ("Task",),
    "milestone": ("Milestone", "Task"),
}


def type_names(available: list[str]) -> dict[str, str]:
    """The type each role gets among a project's types (named in its order)."""

    def first(*names: str) -> str:
        for name in names:
            if name in available:
                return name
        return available[0]

    return {role: first(*names) for role, names in TYPE_PREFERENCES.items()}


def _type_ids(api: Api, project_id: int) -> dict[str, int]:
    types = api.elements(f"/projects/{project_id}/types")
    by_name = {str(t["name"]): int(t["id"]) for t in types}
    chosen = type_names([str(t["name"]) for t in types])
    return {role: by_name[name] for role, name in chosen.items()}


def _create(
    api: Api,
    project_id: int,
    type_id: int,
    subject: str,
    desc: str,
    parent: int | None = None,
    dates: tuple[str | None, str | None] = (None, None),
    milestone: bool = False,
) -> int:
    body: dict[str, Any] = {
        "subject": subject,
        "description": {"raw": desc},
        "_links": {"type": {"href": f"/api/v3/types/{type_id}"}},
    }
    if parent is not None:
        body["_links"]["parent"] = {"href": f"/api/v3/work_packages/{parent}"}
    if milestone and dates[0]:
        body["date"] = dates[0]
    elif not milestone:
        if dates[0]:
            body["startDate"] = dates[0]
        if dates[1]:
            body["dueDate"] = dates[1]
    wp = api.post(f"/projects/{project_id}/work_packages", body)
    return int(wp["id"])


def seed_plan(api: Api, project_id: int) -> dict[str, int]:
    """Load the plan into the project in the skill's order; the IDs by code."""
    types = _type_ids(api, project_id)
    ids: dict[str, int] = {}
    for code, title in PHASES.items():
        ids[code] = _create(
            api, project_id, types["phase"], f"{code} {title}", f"Phase {code}."
        )
    # Dateless children before dated ones (B1 before B2 and B3).
    for code in ("A1", "A2", "B1", "B2", "B3"):
        phase, title = TASKS[code]
        ids[code] = _create(
            api,
            project_id,
            types["task"],
            f"{code} {title}",
            description(code),
            parent=ids[phase],
            dates=DATES[code],
        )
    ms, title, day = MILESTONE
    ids[ms] = _create(
        api,
        project_id,
        types["milestone"],
        f"{ms} {title}",
        description(ms),
        dates=(day, day),
        milestone=True,
    )
    for succ, pred in FOLLOWS:
        api.post(
            f"/work_packages/{ids[succ]}/relations",
            {
                "type": "follows",
                "_links": {"to": {"href": f"/api/v3/work_packages/{ids[pred]}"}},
            },
        )
    # The pin, after the relations (a new predecessor unpins on 15+).
    ms_wp = api.get(f"/work_packages/{ids[ms]}")
    api.patch(
        f"/work_packages/{ids[ms]}",
        {
            "lockVersion": ms_wp["lockVersion"],
            "scheduleManually": True,
            "date": day,
        },
    )
    return ids


def close(api: Api, wp_id: int) -> str:
    """Give a work package a closed status the workflow allows; its name."""
    closed = [s for s in api.elements("/statuses") if s.get("isClosed") is True]
    preferred = sorted(closed, key=lambda s: (s["name"] != "Closed", s["id"]))
    last: ApiError | None = None
    for status in preferred:
        wp = api.get(f"/work_packages/{wp_id}")
        try:
            api.patch(
                f"/work_packages/{wp_id}",
                {
                    "lockVersion": wp["lockVersion"],
                    "_links": {"status": {"href": f"/api/v3/statuses/{status['id']}"}},
                },
            )
            return str(status["name"])
        except ApiError as exc:
            last = exc
    raise RuntimeError(f"no closed status could be set on #{wp_id}: {last}")


def log_time(
    api: Api,
    wp_id: int,
    hours: str = "PT2H",
    spent_on: str = "2027-03-09",
    user_id: int | None = None,
) -> int:
    """Log time on a work package, with the activity the form offers first.

    With ``user_id``, for that user rather than the API key's.
    """
    links: dict[str, Any] = {"workPackage": {"href": f"/api/v3/work_packages/{wp_id}"}}
    if user_id is not None:
        links["user"] = {"href": f"/api/v3/users/{user_id}"}
    form = api.post("/time_entries/form", {"_links": links})
    schema = (form.get("_embedded") or {}).get("schema") or {}
    allowed = ((schema.get("activity") or {}).get("_embedded") or {}).get(
        "allowedValues"
    ) or []
    if allowed:
        activity = next((a for a in allowed if a.get("default")), allowed[0])
        links["activity"] = {
            "href": f"/api/v3/time_entries/activities/{activity['id']}"
        }
    entry = api.post(
        "/time_entries",
        {
            "_links": links,
            "hours": hours,
            "spentOn": spent_on,
            "comment": {"raw": "Eval seed."},
        },
    )
    return int(entry["id"])
