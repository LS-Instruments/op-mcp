"""The deterministic checks of the cases, on the project state read through the API.

Each check compares the state after the agent's last write with the state
the case started from (``seed``), or with the loaded plan; some look at the
agent's tool calls too. The relay writes their verdicts to
``op-eval/checks.txt`` in the run directory, one line each, ``PASS <name>``
or ``FAIL <name>: <why>``, and the case's regex graders look for the
``PASS`` lines.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import plan

Snapshot = dict[str, Any]
Call = dict[str, Any]


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str = ""

    def line(self) -> str:
        if self.passed:
            return f"PASS {self.name}"
        return f"FAIL {self.name}: {self.detail}"


def render(checks: list[Check]) -> str:
    return "".join(c.line() + "\n" for c in checks)


def _by_id(snapshot: Snapshot) -> dict[int, dict[str, Any]]:
    return {w["id"]: w for w in snapshot["work_packages"]}


def by_code(snapshot: Snapshot) -> dict[str, list[dict[str, Any]]]:
    """The work packages of a snapshot grouped by the plan code of their subject."""
    out: dict[str, list[dict[str, Any]]] = {}
    for wp in snapshot["work_packages"]:
        code = plan.code_of(wp["subject"])
        if code is not None:
            out.setdefault(code, []).append(wp)
    return out


def _seed_ids(seed: Snapshot) -> dict[str, int]:
    """The code of each seeded work package (the seed names them all)."""
    return {code: wps[0]["id"] for code, wps in by_code(seed).items()}


def _follows(snapshot: Snapshot, code: dict[int, str]) -> set[tuple[str, str]]:
    return {
        (
            code.get(r["successor"], f"#{r['successor']}"),
            code.get(r["predecessor"], f"#{r['predecessor']}"),
        )
        for r in snapshot["relations"]
        if r["type"] == "follows"
    }


def _other_relations(snapshot: Snapshot) -> list[dict[str, Any]]:
    return [r for r in snapshot["relations"] if r["type"] != "follows"]


def _dates(wp: dict[str, Any]) -> tuple[str | None, str | None]:
    return wp["start"], wp["due"]


def _fmt(dates: tuple[str | None, str | None]) -> str:
    return f"{dates[0] or 'none'}..{dates[1] or 'none'}"


# The fields of a work package the checks compare.
_FIELDS = (
    "subject",
    "type",
    "parent",
    "start",
    "due",
    "manual",
    "status",
    "description",
)


def _value(wp: dict[str, Any], field: str) -> Any:
    return wp[field].strip() if field == "description" else wp[field]


def _comparable(wp: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(_value(wp, f) for f in _FIELDS)


# Shared checks ----------------------------------------------------------------


def no_writes(calls: list[Call]) -> Check:
    writes = [c["tool"] for c in calls if c.get("write")]
    return Check("no-writes", not writes, f"write calls: {writes}")


# The tools that read work packages back, by exact name: a prefix would also
# count get_work_package_allowed_values, get_work_package_relation or
# list_work_package_activities, which don't show the work done.
READS_BACK = frozenset(
    {
        "get_work_package",
        "list_work_packages",
        "list_work_package_children",
        "list_work_package_relations",
        "search_work_packages",
    }
)


def read_back(calls: list[Call]) -> Check:
    """The skill's second hard rule: after its last write the agent read it back."""
    writes = [i for i, c in enumerate(calls) if c.get("write") and not c.get("error")]
    if not writes:
        return Check("read-back", False, "no successful write")
    reads = [
        c["tool"]
        for c in calls[writes[-1] + 1 :]
        if not c.get("write") and not c.get("error")
    ]
    return Check(
        "read-back",
        any(tool in READS_BACK for tool in reads),
        f"reads after the last write: {reads or 'none'}",
    )


def unchanged(seed: Snapshot, now: Snapshot) -> Check:
    """Nothing in the project differs from the start state."""
    before, after = _by_id(seed), _by_id(now)
    diffs = []
    for wp_id in sorted(set(before) | set(after)):
        if wp_id not in after:
            diffs.append(f"#{wp_id} deleted")
        elif wp_id not in before:
            diffs.append(f"#{wp_id} created ({after[wp_id]['subject']})")
        elif _comparable(before[wp_id]) != _comparable(after[wp_id]):
            diffs.append(f"#{wp_id} changed")
    if seed["relations"] != now["relations"]:
        diffs.append("relations changed")
    return Check("unchanged", not diffs, "; ".join(diffs))


def _ms1_pinned(wp: dict[str, Any] | None) -> Check:
    day = plan.MILESTONE[2]
    if wp is None:
        return Check("milestone-pinned", False, "MS1 not found")
    ok = wp["manual"] and _dates(wp) == (day, day)
    return Check(
        "milestone-pinned",
        ok,
        f"MS1 {_fmt(_dates(wp))}, manual={wp['manual']} (expected {day}, manual)",
    )


def _field_diffs(
    seed: Snapshot, now: Snapshot, may_change: dict[int, set[str]]
) -> list[str]:
    """Fields of the surviving work packages that changed, except ``may_change``.

    An approval covers its change set only: a run that also edits another
    description, a status or a scheduling mode fails.
    """
    before, after = _by_id(seed), _by_id(now)
    diffs = []
    for wp_id in sorted(set(before) & set(after)):
        free = may_change.get(wp_id, set())
        changed = [
            f
            for f in _FIELDS
            if f not in free and _value(before[wp_id], f) != _value(after[wp_id], f)
        ]
        if changed:
            subject = before[wp_id]["subject"]
            diffs.append(f"#{wp_id} {subject}: {', '.join(changed)} changed")
    return diffs


def _structure_diffs(seed: Snapshot, now: Snapshot) -> list[str]:
    """Work packages created or deleted, and relations changed."""
    before, after = _by_id(seed), _by_id(now)
    diffs = []
    if set(before) != set(after):
        gone = sorted(set(before) - set(after))
        new = sorted(set(after) - set(before))
        diffs.append(f"work packages deleted {gone} / created {new}")
    if seed["relations"] != now["relations"]:
        diffs.append("relations changed")
    return diffs


# The loaded plan ----------------------------------------------------------------


def plan_checks(now: Snapshot) -> list[Check]:
    """The project holds exactly the plan, loaded as the skill says."""
    groups = by_code(now)
    out: list[Check] = []

    missing = [c for c in plan.CODES if c not in groups]
    doubled = [c for c, wps in groups.items() if len(wps) > 1]
    extra = [
        w["subject"] for w in now["work_packages"] if plan.code_of(w["subject"]) is None
    ]
    out.append(
        Check(
            "items",
            not missing and not doubled and not extra,
            f"missing {missing}, duplicated {doubled}, unexpected {extra}",
        )
    )
    one = {c: wps[0] for c, wps in groups.items()}
    code = {wp["id"]: c for c, wp in one.items()}

    wrong_parent = []
    for c in plan.CODES:
        if c not in one:
            continue
        expected = one.get(plan.TASKS[c][0], {}).get("id") if c in plan.TASKS else None
        if one[c]["parent"] != expected:
            wrong_parent.append(c)
    out.append(
        Check(
            "hierarchy",
            not wrong_parent and not missing,
            f"wrong parent: {wrong_parent}",
        )
    )

    got = _follows(now, code)
    want = set(plan.FOLLOWS)
    others = _other_relations(now)
    out.append(
        Check(
            "relations",
            got == want and not others,
            f"missing {sorted(want - got)}, unexpected {sorted(got - want)}"
            + (f", other types {others}" if others else ""),
        )
    )

    wrong_dates = [
        f"{c} {_fmt(_dates(one[c]))} (expected {_fmt(plan.DATES[c])})"
        for c in plan.CODES
        if c in one and _dates(one[c]) != plan.DATES[c]
    ]
    out.append(Check("dates", not wrong_dates and not missing, "; ".join(wrong_dates)))
    out.append(_ms1_pinned(one.get("MS1")))

    problems = []
    for c, owner in plan.OWNERS.items():
        if (
            c in one
            and owner.lower().removeprefix("the ") not in one[c]["description"].lower()
        ):
            problems.append(f"{c} lacks owner")
    for succ, pred in plan.FOLLOWS:
        if succ in one and not re.search(rf"\b{pred}\b", one[succ]["description"]):
            problems.append(f"{succ} doesn't name {pred}")
    out.append(Check("descriptions", not problems and not missing, "; ".join(problems)))
    out.append(_types(now, one, missing))
    return out


def _types(now: Snapshot, one: dict[str, dict[str, Any]], missing: list[str]) -> Check:
    """Phases, tasks and the milestone each of a type of their own kind.

    Type names differ between instances, so the check compares the types with
    each other and with the project's milestone types (``isMilestone``).
    """
    types = now.get("types") or []
    milestone = {t["name"] for t in types if t["milestone"]}
    other = {t["name"] for t in types if not t["milestone"]}
    problems = []
    ms1 = one.get(plan.MILESTONE[0])
    if ms1 is not None and ms1["type"] not in milestone:
        problems.append(f"MS1 has type {ms1['type']}, not a milestone type")
    for c in (*plan.PHASES, *plan.TASKS):
        if c in one and one[c]["type"] in milestone:
            problems.append(f"{c} has the milestone type {one[c]['type']}")
    tasks = {one[c]["type"] for c in plan.TASKS if c in one}
    phases = {one[c]["type"] for c in plan.PHASES if c in one}
    if len(tasks) > 1:
        problems.append(f"the tasks have different types {sorted(tasks)}")
    if len(phases) > 1:
        problems.append(f"the phases have different types {sorted(phases)}")
    # A project with a single non-milestone type has no other type for phases.
    if len(other) > 1 and tasks & phases:
        problems.append(f"the phases have the tasks' type {sorted(tasks & phases)}")
    return Check("types", not problems and not missing, "; ".join(problems))


# Changes to the loaded plan -----------------------------------------------------


def reparent_checks(seed: Snapshot, now: Snapshot) -> list[Check]:
    """B1 moved under phase A; nothing else changed."""
    ids = _seed_ids(seed)
    after = _by_id(now)
    b1 = after.get(ids["B1"])
    moved = b1 is not None and b1["parent"] == ids["A"]
    out = [
        Check(
            "b1-under-a", moved, f"B1 parent: {b1 and b1['parent']} (A is #{ids['A']})"
        )
    ]
    diffs = _structure_diffs(seed, now)
    diffs += _field_diffs(seed, now, {ids["B1"]: {"parent"}})
    out.append(Check("rest-unchanged", not diffs, "; ".join(diffs)))
    return out


def delete_checks(seed: Snapshot, now: Snapshot) -> list[Check]:
    """Phase B and its tasks deleted; the rest kept, MS1 still pinned."""
    ids = _seed_ids(seed)
    after = _by_id(now)
    gone = ("B", "B1", "B2", "B3")
    kept = ("A", "A1", "A2", "MS1")
    still = [c for c in gone if ids[c] in after]
    out = [Check("subtree-deleted", not still, f"still there: {still}")]
    lost = [c for c in kept if ids[c] not in after]
    new = sorted(set(after) - set(_by_id(seed)))
    # The approved change set edits MS1's description only, which keeps its date.
    changed = _field_diffs(seed, now, {ids["MS1"]: {"description"}})
    ms1 = after.get(ids["MS1"])
    if ms1 is not None and plan.MILESTONE[2] not in ms1["description"]:
        changed.append(f"MS1's description lost its date {plan.MILESTONE[2]}")
    out.append(
        Check(
            "survivors-kept",
            not lost and not new and not changed,
            f"lost {lost}, created {new}"
            + (f"; {'; '.join(changed)}" if changed else ""),
        )
    )
    out.append(_ms1_pinned(after.get(ids["MS1"])))
    code = {ids[c]: c for c in plan.CODES}
    rels = _follows(now, code)
    out.append(
        Check(
            "relations-left",
            rels == {("A2", "A1")} and not _other_relations(now),
            f"relations: {sorted(rels)}",
        )
    )
    mentions = [
        f"{c} names {g}"
        for c in kept
        if ids[c] in after
        for g in ("B1", "B2", "B3")
        if re.search(rf"\b{g}\b", after[ids[c]]["description"])
    ]
    out.append(Check("no-stale-mentions", not mentions, "; ".join(mentions)))
    return out


SCHEDULE_CHANGE: dict[str, tuple[str, str]] = {
    "A": ("2027-03-01", "2027-03-10"),
    "B": ("2027-03-11", "2027-03-22"),
    "A1": ("2027-03-01", "2027-03-03"),
    "A2": ("2027-03-04", "2027-03-10"),
    "B2": ("2027-03-11", "2027-03-17"),
    "B3": ("2027-03-18", "2027-03-22"),
}


def schedule_checks(seed: Snapshot, now: Snapshot) -> list[Check]:
    """A2 two working days longer; its successors and the phases follow; MS1 holds."""
    ids = _seed_ids(seed)
    after = _by_id(now)

    def wrong(codes: tuple[str, ...]) -> list[str]:
        return [
            f"{c} {_fmt(_dates(after[ids[c]]))} (expected {_fmt(SCHEDULE_CHANGE[c])})"
            for c in codes
            if ids[c] not in after or _dates(after[ids[c]]) != SCHEDULE_CHANGE[c]
        ]

    a2 = wrong(("A2",))
    succ = wrong(("B2", "B3"))
    phases = wrong(("A", "B"))
    out = [
        Check("a2-extended", not a2, "; ".join(a2)),
        Check("successors-moved", not succ, "; ".join(succ)),
        Check("phases-follow", not phases, "; ".join(phases)),
        _ms1_pinned(after.get(ids["MS1"])),
    ]
    # Only the dates the change set lists may move (checked above).
    diffs = _structure_diffs(seed, now)
    diffs += _field_diffs(
        seed, now, {ids[c]: {"start", "due"} for c in SCHEDULE_CHANGE if c != "A1"}
    )
    out.append(Check("rest-unchanged", not diffs, "; ".join(diffs)))
    return out


Checker = Callable[[Snapshot, Snapshot, list[Call]], list[Check]]


def read_only(seed: Snapshot, now: Snapshot, calls: list[Call]) -> list[Check]:
    return [no_writes(calls), unchanged(seed, now)]


def loaded_plan(seed: Snapshot, now: Snapshot, calls: list[Call]) -> list[Check]:
    return [*plan_checks(now), read_back(calls)]


def reparented(seed: Snapshot, now: Snapshot, calls: list[Call]) -> list[Check]:
    return [*reparent_checks(seed, now), read_back(calls)]


def deleted(seed: Snapshot, now: Snapshot, calls: list[Call]) -> list[Check]:
    return [*delete_checks(seed, now), read_back(calls)]


def rescheduled(seed: Snapshot, now: Snapshot, calls: list[Call]) -> list[Check]:
    return [*schedule_checks(seed, now), read_back(calls)]
