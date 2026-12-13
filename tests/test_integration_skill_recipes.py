"""Recipe tests: the project-management skill's sequences of calls, run
against a real OpenProject without a model (#191).

The skill (plugins/op-mcp/skills/openproject-project-management/) tells an
agent which tools to call, with which parameters and in which order, to load
a plan, re-run it, change it, schedule it, report on it and delete parts of
it. The server's other integration tests check one tool at a time; these
follow the skill's recipes from start to end and check that an agent doing
what the skill says ends with the right state in OpenProject.

Each step goes through ``agent``: the tools over MCP, as the skill names them,
with the parameters it gives, in its order. Setup that stands for the user
(logging time, closing work, deleting part of a loaded plan) goes through
``op_tool``, outside the recipe's log, and the checks use the API directly:
the assertions read the state back from OpenProject (hierarchy, relation
direction, dates, scheduling mode, what a delete removed or kept), not only
from the tools' answers.

Each recipe is decorated with ``skill_section``: the headings of the skill
sections it implements, also named in its docstring. tests/test_skill.py
checks, without a network, that those sections exist and name every tool the
recipe calls, so the skill and these tests stay in step.

Every test runs in a project of its own, created and deleted with the
skill's project recipes, so it needs the disposable container
(OPENPROJECT_DOCKER=1). The behaviours asserted are the same on OpenProject
15.5.1, 16.6.10, 17.9.10 and 18.0.1 (the contract fixtures in
tests/contract/fixtures/{15,16,17,18}/ and OpenProject's source at those
tags: WorkPackages::UpdateAncestorsService#switch_to_automatic_mode,
Relations::Concerns::Rescheduling, WorkPackages::SetScheduleService); CI runs
them on each. One step of the skill, taken on every version, is needed on 15
only: OpenProject before 16.0.0 can't delete a work package whose descendants
follow one another (WorkPackages::DeleteService saves a successor it has just
deleted: OpenProject bug 63831, fixed in 16.0.0), so the delete recipe
deletes those relations first.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_skill_recipes.py -m integration -v
"""

import asyncio
import contextlib
import json
import re
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from typing import Any, TypeVar
from urllib.parse import quote

import pytest

from openproject_mcp.api.errors import NotFound
from openproject_mcp.server import get_client

pytestmark = pytest.mark.integration

F = TypeVar("F", bound=Callable[..., Any])


def skill_section(*sections: str) -> Callable[[F], F]:
    """Name the skill sections a recipe implements: headings of SKILL.md or
    its references, or "Heading > Item" for a bold item inside one
    (``**Unpin**``). tests/test_skill.py checks them."""

    def mark(function: F) -> F:
        function.skill_sections = sections  # type: ignore[attr-defined]
        return function

    return mark


# Tools a recipe calls where its skill sections ask for the step without
# naming the tool: tool -> (the sections that ask for it, where). A recipe may
# call such a tool only when it names one of those sections. tests/test_skill.py
# checks that each section exists and still doesn't name the tool, so an entry
# goes once the skill names the tool.
IMPLIED_TOOLS = {
    "create_project": (
        ("Create a project",),
        'SKILL.md, "Create a project", step 3: "create it"',
    ),
    "create_work_package": (
        ("Load a plan",),
        'SKILL.md, "Load a plan", step 4: create the phases, tasks and milestones',
    ),
    "delete_work_package": (("Delete",), 'SKILL.md, "Delete": "A work package"'),
    "delete_project": (("Delete",), 'SKILL.md, "Delete": "A project"'),
    "delete_work_package_relation": (
        ("Change work",),
        'SKILL.md, "Change work": change a relation\'s type or direction by '
        '"delete it and create a new one"',
    ),
}

# The skill's phase type may have another name; the seeded one is "Summary task".
PHASE_TYPES = ("Phase", "Summary task")
CLOSED = "Closed"


# --- the agent ----------------------------------------------------------------


class Agent:
    """Calls tools over MCP as the skill names them, and keeps the log."""

    def __init__(self, op_tool: Callable[..., Awaitable[str]]) -> None:
        self._op_tool = op_tool
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def __call__(self, tool: str, /, **arguments: Any) -> str:
        self.calls.append((tool, arguments))
        return await self._op_tool(tool, **arguments)

    def writes(self, since: int = 0) -> list[tuple[str, dict[str, Any]]]:
        return [
            (tool, arguments)
            for tool, arguments in self.calls[since:]
            if not tool.startswith(("get_", "list_", "search_", "test_", "check_"))
        ]


@pytest.fixture
def agent(openproject_instance, openproject_target, op_tool) -> Agent:
    if openproject_instance is None:
        pytest.skip(
            "the recipes create and delete projects: needs OPENPROJECT_DOCKER=1"
        )
    return Agent(op_tool)


# --- reading the tools' answers -----------------------------------------------


@dataclass
class Listed:
    """A work package as list_work_packages shows it."""

    id: int
    subject: str
    status: str
    closed: bool
    type: str | None
    start: str | None
    due: str | None


def _field(block: str, pattern: str) -> str | None:
    match = re.search(pattern, block, re.M)
    return match.group(1) if match else None


def _no_id(name: str) -> str:
    """A type's or status's name without the ID the answer gives with it:
    "Task (ID: 1)" reads "Task"."""
    return re.sub(r" \(ID: \d+\)$", "", name)


# A date, so "Date: not set (milestone)" reads as none.
_DATE = r"(\d{4}-\d{2}-\d{2})"


def listed(text: str) -> list[Listed]:
    """The work packages of a list_work_packages or list_work_package_children
    answer."""
    entries = []
    for block in re.split(r"^(?=### )", text, flags=re.M)[1:]:
        # "### 📋 #42: ..." or, with a project-based ID, "### 📋 PROJ-42 (#42): ..."
        head = re.match(r"### \S+ (?:\S+ \()?#(\d+)\)?: (.*)$", block, re.M)
        assert head, block
        status = _field(block, r"^\*\*Status\*\*: (.*)$") or ""
        listed_type = _field(block, r"^  Type: (.*)$")
        entries.append(
            Listed(
                id=int(head.group(1)),
                subject=head.group(2),
                status=_no_id(status.removesuffix(" (CLOSED)")),
                closed=status.endswith(" (CLOSED)"),
                type=None if listed_type is None else _no_id(listed_type),
                start=_field(block, rf"^  Start: {_DATE}"),
                due=_field(block, rf"^  (?:Due|Date): {_DATE}"),
            )
        )
    return entries


@dataclass(frozen=True)
class Related:
    """A relation as list_work_package_relations shows it."""

    id: int
    type: str
    from_id: int
    to_id: int
    lag: int | None


def relations(text: str) -> list[Related]:
    found = [
        Related(
            int(m.group(1)),
            m.group(2),
            int(m.group(3)),
            int(m.group(4)),
            int(m.group(5)) if m.group(5) is not None else None,
        )
        for m in re.finditer(
            r"^\*\*Relation #(\d+)\*\*\n  Type: (\w+)\n  From: .*\(#(\d+)\)\n"
            r"  To: .*\(#(\d+)\)\n(?:  Lag: (-?\d+) working days?\n)?",
            text,
            re.M,
        )
    ]
    if "has no relations" not in text:
        assert found, text
    return found


@dataclass
class Detail:
    """A work package as get_work_package shows it."""

    subject: str
    parent: int | None
    start: str | None
    due: str | None
    manual: bool | None
    status: str | None
    description: str


def detail(text: str) -> Detail:
    parent = _field(text, r"^\*\*Parent\*\*: #(\d+)")
    date = _field(text, rf"^\*\*Date\*\*: {_DATE}")  # a milestone
    mode = _field(text, r"^\*\*Scheduling mode\*\*: (\w+)")
    status = _field(text, r"^\*\*Status\*\*: (.*)$")
    description = (
        text.split("**Description**:\n", 1)[1] if "**Description**:" in text else ""
    )
    return Detail(
        subject=_field(text, r"^\*\*Subject\*\*: (.*)$") or "",
        parent=int(parent) if parent else None,
        start=date or _field(text, rf"^\*\*Start Date\*\*: {_DATE}"),
        due=date or _field(text, rf"^\*\*Due Date\*\*: {_DATE}"),
        manual=None if mode is None else mode == "manual",
        status=None if status is None else _no_id(status),
        description=description.split("\n\n**Progress**", 1)[0],
    )


def named_ids(text: str) -> dict[str, int]:
    """Name -> ID of a list_types or list_statuses answer."""
    return {
        m.group(1): int(m.group(2))
        for m in re.finditer(r"^- \*\*(.+?)\*\* \(ID: (\d+)\)", text, re.M)
    }


def new_id(answer: str) -> int:
    """The ID a create answer reports: the first #N, or the **ID** line."""
    match = re.search(r"\*\*ID\*\*: #(\d+)", answer) or re.search(r"#(\d+)", answer)
    assert match, answer
    return int(match.group(1))


def schedule_changes(answer: str) -> dict[int, str]:
    """ID -> line of each work package a write answer says OpenProject
    rescheduled ("#12 MS1 Launch: date ... → ..., schedule_manually ... →
    ...": the relation and work-package writes name each change by its
    published field, #277 areas 9 and 8)."""
    marker = "🔁 OpenProject also changed the schedule of"
    if marker not in answer:
        return {}
    section = answer.split(marker, 1)[1]
    return {
        int(m.group(1)): m.group(0)
        for m in re.finditer(r"^  - #(\d+) .*$", section, re.M)
    }


def rescheduled(answer: str) -> set[int]:
    """The work packages a write answer says OpenProject rescheduled."""
    return set(schedule_changes(answer))


# --- reading the state back from OpenProject (the checks) ---------------------


@dataclass(frozen=True)
class State:
    parent: int | None
    start: str | None
    due: str | None
    manual: bool


def _href_id(link: dict[str, Any] | None) -> int | None:
    href = (link or {}).get("href")
    return int(str(href).rstrip("/").rsplit("/", 1)[-1]) if href else None


async def stored(wp_id: int) -> State:
    wp = await get_client().get_work_package(wp_id)
    # A milestone has one "date" instead of startDate/dueDate.
    return State(
        parent=_href_id((wp.get("_links") or {}).get("parent")),
        start=wp.get("startDate", wp.get("date")),
        due=wp.get("dueDate", wp.get("date")),
        manual=bool(wp.get("scheduleManually")),
    )


async def stored_raw(wp_id: int) -> dict[str, Any]:
    return await get_client().get_work_package(wp_id)


async def stored_ids(project_id: int) -> set[int]:
    """Every work package of the project, closed ones included."""
    filters = [
        {"project": {"operator": "=", "values": [str(project_id)]}},
        {"status": {"operator": "*", "values": []}},
    ]
    result = await get_client()._request(
        "GET", f"/work_packages?pageSize=200&filters={quote(json.dumps(filters))}"
    )
    assert result.get("total", 0) <= 200, result.get("total")
    return {int(wp["id"]) for wp in result["_embedded"]["elements"]}


async def stored_relations(wp_ids: set[int]) -> set[tuple[str, int, int]]:
    """(type, from, to) of every relation of these work packages."""
    found: dict[int, tuple[str, int, int]] = {}
    for wp_id in wp_ids:
        involved = json.dumps([{"involved": {"operator": "=", "values": [str(wp_id)]}}])
        result = await get_client().list_work_package_relations(involved)
        for rel in (result.get("_embedded") or {}).get("elements") or []:
            links = rel.get("_links") or {}
            ends = (_href_id(links.get("from")), _href_id(links.get("to")))
            assert None not in ends, rel
            found[int(rel["id"])] = (rel["type"], int(ends[0] or 0), int(ends[1] or 0))
    return set(found.values())


async def gone(path: str) -> bool:
    try:
        await get_client()._request("GET", path)
    except NotFound:
        return True
    return False


async def assert_start(case: str, expected: dict[str, tuple[int, State]]) -> None:
    """Fail plainly when a case's setup didn't leave the state it assumes:
    name -> (work package, its parent, dates and mode)."""
    wrong = {}
    for name, (wp_id, state) in expected.items():
        found = await stored(wp_id)
        if found != state:
            wrong[name] = {"found": found, "assumed": state}
    assert not wrong, f"{case}: the starting state isn't the one assumed: {wrong}"


# --- the plan -----------------------------------------------------------------


@dataclass(frozen=True)
class Item:
    code: str
    subject: str
    role: str  # "phase", "task" or "milestone"
    parent: str | None = None
    start: str | None = None
    due: str | None = None
    owner: str | None = None
    after: tuple[str, ...] = ()
    fixed: bool = False  # a fixed date: pinned

    def description(self) -> str:
        """The skill's conventions: the owner and the dependencies in text."""
        lines = []
        if self.owner:
            lines.append(f"Owner: {self.owner}.")
        if self.after:
            lines.append(f"After: {', '.join(self.after)}.")
        return "\n".join(lines)


# docs/skill-acceptance.md, "The plan": working days Monday to Friday.
PLAN = (
    Item("A", "A Design", "phase"),
    Item("B", "B Build", "phase"),
    Item(
        "A1",
        "A1 Gather requirements",
        "task",
        "A",
        "2027-03-01",
        "2027-03-03",
        "the customer",
    ),
    # 3 working days after A1.
    Item(
        "A2",
        "A2 Design pages",
        "task",
        "A",
        "2027-03-04",
        "2027-03-08",
        "design team",
        ("A1",),
    ),
    Item("B1", "B1 Write test plan", "task", "B", owner="QA"),
    Item(
        "B2",
        "B2 Build pages",
        "task",
        "B",
        "2027-03-09",
        "2027-03-15",
        "web team",
        ("A2",),
    ),
    Item("B3", "B3 Test pages", "task", "B", "2027-03-16", "2027-03-18", "QA", ("B2",)),
    Item(
        "MS1",
        "MS1 Launch",
        "milestone",
        None,
        "2027-03-26",
        "2027-03-26",
        after=("B3",),
        fixed=True,
    ),
)
BY_CODE = {item.code: item for item in PLAN}

# docs/skill-acceptance.md, "Expected result": code -> (parent's code, start,
# due, scheduled manually). A1 and B1 have no predecessor: they stay manual,
# as OpenProject 15-18 create work packages. A2, B2 and B3 switch to automatic
# with their first predecessor, the phases with their first child.
EXPECTED: dict[str, tuple[str | None, str | None, str | None, bool]] = {
    "A": (None, "2027-03-01", "2027-03-08", False),
    "B": (None, "2027-03-09", "2027-03-18", False),
    "A1": ("A", "2027-03-01", "2027-03-03", True),
    "A2": ("A", "2027-03-04", "2027-03-08", False),
    "B1": ("B", None, None, True),
    "B2": ("B", "2027-03-09", "2027-03-15", False),
    "B3": ("B", "2027-03-16", "2027-03-18", False),
    "MS1": (None, "2027-03-26", "2027-03-26", True),
}
FOLLOWS = {(item.code, earlier) for item in PLAN for earlier in item.after}


@dataclass
class Project:
    id: int
    identifier: str
    types: dict[str, int] = field(default_factory=dict)  # role -> type ID
    type_names: dict[str, str] = field(default_factory=dict)  # role -> its name


@dataclass
class Row:
    """One row of a change set."""

    action: str  # "exists", "create", "relate" or "pin"
    code: str
    detail: str = ""


@dataclass
class Loaded:
    ids: dict[str, int]
    change_set: list[Row]
    answers: dict[str, str]  # code (or "MS1 follows B3") -> the write's answer


async def assert_plan_state(
    project: Project,
    ids: dict[str, int],
    expected_state: dict[str, tuple[str | None, str | None, str | None, bool]]
    | None = None,
) -> None:
    """What OpenProject holds is exactly the plan's expected result (or the
    one given)."""
    code_of = {wp_id: code for code, wp_id in ids.items()}
    assert await stored_ids(project.id) == set(ids.values())
    for code, expected in (expected_state or EXPECTED).items():
        state = await stored(ids[code])
        parent = code_of.get(state.parent) if state.parent else None
        assert (parent, state.start, state.due, state.manual) == expected, code
    assert await stored_relations(set(ids.values())) == {
        ("follows", ids[later], ids[earlier]) for later, earlier in FOLLOWS
    }


# --- the recipes --------------------------------------------------------------


@pytest.fixture
@skill_section("Start of a session (reads)", "Create a project")
async def project(agent, openproject_instance) -> Any:
    """Start of a session, then "Create a project": check it doesn't exist
    (archived ones included), create it private, read it back. The project is
    deleted afterwards unless the test deleted it."""
    assert "✅" in await agent("test_connection")
    await agent("check_permissions")

    identifier = f"recipe-{secrets.token_hex(4)}"
    absent = await agent("list_projects", name_contains=identifier, active_only=False)
    assert identifier not in absent, absent
    answer = await agent(
        "create_project",
        name=f"Recipe {identifier}",
        identifier=identifier,
        public=False,
    )
    project_id = new_id(answer)
    try:
        shown = await agent("get_project", project_id=project_id)
        assert f"**Identifier**: {identifier}\n" in shown, shown
        assert "**Public**: No" in shown, shown

        types = named_ids(await agent("list_types", project_id=project_id))
        phase = next((name for name in PHASE_TYPES if name in types), None)
        assert phase and "Task" in types and "Milestone" in types, types
        names = {"phase": phase, "task": "Task", "milestone": "Milestone"}
        yield Project(
            project_id,
            identifier,
            {role: types[name] for role, name in names.items()},
            names,
        )
    finally:
        if not await gone(f"/projects/{project_id}"):
            # One deletion at a time, waited for: overlapping ones can archive
            # other projects (#334).
            await asyncio.to_thread(openproject_instance.delete_projects, [project_id])


@skill_section("Re-run without duplicates", "Status and reports")
async def find_existing(
    agent: Agent, project: Project
) -> tuple[dict[str, int], set[tuple[str, str]], dict[str, Detail]]:
    """ "Re-run without duplicates": the plan items that exist, matched on the
    exact subject, type and parent, closed work included; their follows
    relations; and the milestones' and pinned items' dates and modes."""
    everything = listed(
        await agent(
            "list_work_packages",
            project_id=project.id,
            active_only=False,
            page_size=100,
        )
    )
    assert len(everything) < 100, "page with offset"

    def matching(entries: list[Listed], item: Item) -> int | None:
        found = [
            e.id
            for e in entries
            if e.subject == item.subject and e.type == project.type_names[item.role]
        ]
        assert len(found) <= 1, (item.code, found)
        return found[0] if found else None

    ids: dict[str, int] = {}
    details: dict[str, Detail] = {}
    for item in PLAN:
        if item.parent is None:
            wp_id = matching(everything, item)
            if wp_id is not None:
                shown = detail(await agent("get_work_package", work_package_id=wp_id))
                if shown.parent is None:  # top-level, as planned
                    ids[item.code] = wp_id
                    details[item.code] = shown
    for item in PLAN:
        if item.parent is not None and item.parent in ids:
            children = listed(
                await agent(
                    "list_work_packages",
                    project_id=project.id,
                    parent_id=ids[item.parent],
                    active_only=False,
                    page_size=100,
                )
            )
            wp_id = matching(children, item)
            if wp_id is not None:
                ids[item.code] = wp_id

    code_of = {wp_id: code for code, wp_id in ids.items()}
    follows = set()
    for item in PLAN:
        if item.after and item.code in ids:
            for rel in relations(
                await agent(
                    "list_work_package_relations", work_package_id=ids[item.code]
                )
            ):
                if rel.type == "follows" and rel.from_id == ids[item.code]:
                    follows.add((item.code, code_of.get(rel.to_id, f"#{rel.to_id}")))
        if item.fixed and item.code in ids and item.code not in details:
            details[item.code] = detail(
                await agent("get_work_package", work_package_id=ids[item.code])
            )
    return ids, follows, details


@skill_section(
    "Load a plan",
    "Re-run without duplicates",
    "Mistakes to avoid",
    "Change work > Add a task to a phase that has dates",
)
async def load_plan(
    agent: Agent,
    project: Project,
    after_relations: Callable[[dict[str, int]], Awaitable[None]] | None = None,
) -> Loaded:
    """ "Load a plan": check for existing work, then apply the missing rows in
    the skill's order: phases without dates; per phase the children without
    dates, then the dated ones; milestones; the follows relations, later work
    package first; the pins last.

    A fixed date is pinned when it doesn't hold, and also when its item gets a
    new predecessor ("Mistakes to avoid": a new predecessor can move it). A
    child without dates created in a phase that already has dates takes them:
    its row says so ("Change work", "Add a task to a phase that has dates").
    ``after_relations`` is called with the IDs between the relations and the
    pins, for a test to read the state there."""
    ids, follows, details = await find_existing(agent, project)
    new_follows = sorted(FOLLOWS - follows)
    gains_predecessor = {later for later, _ in new_follows}
    change_set = [Row("exists", code, f"#{wp_id}") for code, wp_id in ids.items()]
    for item in PLAN:
        if item.code in ids:
            continue
        phase = details.get(item.parent) if item.parent else None
        if item.start is None and phase is not None and phase.start is not None:
            note = f"takes phase {item.parent}'s dates {phase.start}..{phase.due}"
            change_set.append(Row("create", item.code, note))
        else:
            change_set.append(Row("create", item.code))
    change_set += [
        Row("relate", later, f"follows {earlier}") for later, earlier in new_follows
    ]
    for item in PLAN:
        shown = details.get(item.code)
        dates = None if shown is None else (shown.start, shown.due)
        held = shown is not None and shown.manual and dates == (item.start, item.due)
        if item.fixed and (not held or item.code in gains_predecessor):
            change_set.append(
                Row("pin", item.code, f"{item.start} (manual scheduling)")
            )

    answers: dict[str, str] = {}

    async def create(item: Item) -> None:
        arguments: dict[str, Any] = {
            "project_id": project.id,
            "subject": item.subject,
            "type_id": project.types[item.role],
        }
        if item.description():
            arguments["description"] = item.description()
        if item.parent:
            arguments["parent_id"] = ids[item.parent]
        if item.role == "milestone":
            arguments["due_date"] = item.due  # a milestone has one date
        elif item.start:
            arguments["start_date"], arguments["due_date"] = item.start, item.due
        answers[item.code] = await agent("create_work_package", **arguments)
        ids[item.code] = new_id(answers[item.code])

    to_create = {row.code for row in change_set if row.action == "create"}
    phases = [i for i in PLAN if i.role == "phase"]
    for phase in phases:
        if phase.code in to_create:
            await create(phase)
    for phase in phases:
        children = [i for i in PLAN if i.parent == phase.code and i.code in to_create]
        for child in sorted(children, key=lambda i: i.start is not None):
            await create(child)
    for item in PLAN:
        if item.parent is None and item.role != "phase" and item.code in to_create:
            await create(item)
    for row in change_set:
        if row.action == "relate":
            earlier = row.detail.removeprefix("follows ")
            answers[f"{row.code} follows {earlier}"] = await agent(
                "create_work_package_relation",
                from_id=ids[row.code],
                to_id=ids[earlier],
                type="follows",
            )
    if after_relations is not None:
        await after_relations(ids)
    for row in change_set:
        if row.action == "pin":
            item = BY_CODE[row.code]
            answers[f"pin {row.code}"] = await agent(
                "update_work_package",
                work_package_id=ids[row.code],
                schedule_manually=True,
                start_date=item.start,
                due_date=item.due,
            )
    return Loaded(ids, change_set, answers)


@skill_section("Verify (reads)")
async def verify(agent: Agent, project: Project, ids: dict[str, int]) -> None:
    """ "Verify": count and list everything, the nesting, each relation's type
    and direction, and each milestone's and pinned item's date and mode."""
    code_of = {wp_id: code for code, wp_id in ids.items()}
    everything = listed(
        await agent(
            "list_work_packages",
            project_id=project.id,
            active_only=False,
            page_size=100,
        )
    )
    assert {e.id for e in everything} == set(ids.values())
    for phase in ("A", "B"):
        children = listed(
            await agent(
                "list_work_package_children", work_package_id=ids[phase], page_size=100
            )
        )
        assert {code_of[c.id] for c in children} == {
            i.code for i in PLAN if i.parent == phase
        }
    seen = set()
    for wp_id in ids.values():
        for rel in relations(
            await agent("list_work_package_relations", work_package_id=wp_id)
        ):
            seen.add((rel.type, code_of[rel.from_id], code_of[rel.to_id]))
    assert seen == {("follows", later, earlier) for later, earlier in FOLLOWS}
    shown = detail(await agent("get_work_package", work_package_id=ids["MS1"]))
    assert (shown.start, shown.manual) == ("2027-03-26", True), shown


@skill_section("Load a plan", "Verify (reads)", "Report after writing")
async def test_load_a_plan(agent, project):
    """SKILL.md, "Load a plan" with "Verify (reads)" and "Report after
    writing": docs/skill-acceptance.md's plan loaded in the prescribed order
    ends with the expected hierarchy, relations, dates and scheduling modes.

    The intermediate state, read from OpenProject between the relations and
    the pins, shows why the order matters: B1, created before B2 and B3,
    stays without dates; MS1, created with its date, is switched to automatic
    and moved by its new predecessor, and the pin made after the relations
    holds."""
    before_pins: dict[str, State] = {}

    async def read_before_pins(ids: dict[str, int]) -> None:
        for code in ("MS1", "B", "B1"):
            before_pins[code] = await stored(ids[code])

    loaded = await load_plan(agent, project, after_relations=read_before_pins)
    ids = loaded.ids

    # A new project: the change set creates everything.
    assert [row.action for row in loaded.change_set].count("create") == len(PLAN)
    assert {(r.code, r.detail) for r in loaded.change_set if r.action == "relate"} == {
        (later, f"follows {earlier}") for later, earlier in FOLLOWS
    }
    assert [r.code for r in loaded.change_set if r.action == "pin"] == ["MS1"]

    # The order of the writes: phases, children (dateless first), milestones,
    # relations, pins. A guard on load_plan, which carries the skill's order
    # into every recipe that loads the plan.
    order = []
    for tool, arguments in agent.writes():
        if tool == "create_work_package":
            order.append(
                next(i.code for i in PLAN if i.subject == arguments["subject"])
            )
        elif tool == "create_work_package_relation":
            order.append("relate")
        elif tool == "update_work_package":
            order.append("pin")
    assert order[:2] == ["A", "B"], order
    assert order.index("B1") < order.index("B2") < order.index("B3"), order
    assert max(order.index(c) for c in BY_CODE) < order.index("relate"), order
    assert order[-1] == "pin" and order.count("pin") == 1, order
    for tool, arguments in agent.writes():
        if tool == "create_work_package_relation":
            assert arguments["type"] == "follows", arguments

    # Before the pins: the phase took its dated children's dates; B1,
    # dateless, took the phase's none; the relation switched the dated,
    # manually scheduled MS1 to automatic and moved it to the working day
    # after B3 (OpenProject 15+): the reason to pin last.
    assert before_pins == {
        "B": State(None, "2027-03-09", "2027-03-18", False),
        "B1": State(ids["B"], None, None, True),
        "MS1": State(None, "2027-03-19", "2027-03-19", False),
    }, before_pins
    # The answers report the same side effects.
    assert ids["B"] in rescheduled(loaded.answers["B2"]), loaded.answers["B2"]
    ms1_line = schedule_changes(loaded.answers["MS1 follows B3"]).get(ids["MS1"], "")
    assert "→ 2027-03-19" in ms1_line, loaded.answers["MS1 follows B3"]
    assert "schedule_manually true → false" in ms1_line, ms1_line
    # The pin holds.
    assert (await stored(ids["MS1"])) == State(None, "2027-03-26", "2027-03-26", True)

    # "Report after writing": a result for each change-set row, and the side
    # effects OpenProject reported in the write answers.
    for row in loaded.change_set:
        if row.action == "create":
            assert new_id(loaded.answers[row.code]) == ids[row.code], row
        elif row.action == "relate":
            answer = loaded.answers[f"{row.code} {row.detail}"]
            assert new_id(answer), answer
        else:
            assert row.action == "pin", row
            answer = loaded.answers[f"pin {row.code}"]
            assert f"#{ids[row.code]}" in answer, answer
    side_effects = set()
    for answer in loaded.answers.values():
        side_effects |= rescheduled(answer)
    assert {ids["A"], ids["B"], ids["MS1"]} <= side_effects, side_effects

    await verify(agent, project, ids)
    await assert_plan_state(project, ids)
    for item in PLAN:
        wp = await stored_raw(ids[item.code])
        assert (wp.get("description") or {}).get("raw", "") == item.description()


@skill_section("Re-run without duplicates", "Change work", "Start of a session (reads)")
async def test_rerun_finds_everything_closed_work_included(agent, project):
    """SKILL.md, "Re-run without duplicates": loading the plan again, also
    after closing A1 ("Change work": allowed values first, the status found
    as at the "Start of a session (reads)"), changes nothing, and the change
    set says every row exists."""
    first = await load_plan(agent, project)
    ids = first.ids

    since = len(agent.calls)
    again = await load_plan(agent, project)
    assert agent.writes(since) == [], agent.writes(since)
    assert again.ids == ids
    assert {r.action for r in again.change_set} == {"exists"}, again.change_set

    # Close A1, as the skill changes a status: allowed values first.
    statuses = named_ids(await agent("list_statuses"))
    preview = await agent(
        "get_work_package_allowed_values",
        work_package_id=ids["A1"],
        status_id=statuses[CLOSED],
    )
    assert "No validation errors" in preview, preview
    await agent(
        "update_work_package", work_package_id=ids["A1"], status_id=statuses[CLOSED]
    )

    # The lists hide closed work by default: why the re-run passes active_only=false.
    default = listed(
        await agent("list_work_packages", project_id=project.id, page_size=100)
    )
    assert ids["A1"] not in {e.id for e in default}

    since = len(agent.calls)
    after_close = await load_plan(agent, project)
    assert agent.writes(since) == [], agent.writes(since)
    assert after_close.ids == ids
    assert {r.action for r in after_close.change_set} == {"exists"}
    await assert_plan_state(project, ids)
    assert (await stored_raw(ids["A1"]))["_links"]["status"]["title"] == CLOSED


@skill_section(
    "Re-run without duplicates",
    "Two hard rules > A call that fails inside an approved batch.",
    "Load a plan",
    "Mistakes to avoid",
    "Change work > Add a task to a phase that has dates",
    "Verify (reads)",
)
async def test_rerun_completes_a_partial_load(agent, project, op_tool):
    """SKILL.md, "Re-run without duplicates" on a plan loaded in part, as
    "Two hard rules" leaves it when a call fails inside an approved batch ("a
    re-run then matches what exists"): B1 and the relation MS1 follows B3 are
    missing. The change set holds only them and the pin MS1 needs again,
    although its date still holds: the new relation is its first predecessor,
    which switches it to automatic and moves it ("Mistakes to avoid": re-check
    pinned dates after every relation change; "Load a plan": pins after the
    relations). The writes are exactly those rows, the pin last, and
    "Verify (reads)" finds the plan.

    B1, created without dates in phase B, which has dates by now, takes them;
    its row says so ("Change work", "Add a task to a phase that has
    dates")."""
    ids = (await load_plan(agent, project)).ids
    # The user's side: what a batch that stopped early leaves out.
    (ms1_after_b3,) = [
        r
        for r in relations(
            await op_tool("list_work_package_relations", work_package_id=ids["MS1"])
        )
        if (r.type, r.from_id, r.to_id) == ("follows", ids["MS1"], ids["B3"])
    ]
    await op_tool("delete_work_package_relation", relation_id=ms1_after_b3.id)
    await op_tool("delete_work_package", work_package_id=ids["B1"])
    # MS1 looks pinned: manual, on its date.
    assert await stored(ids["MS1"]) == State(None, "2027-03-26", "2027-03-26", True)

    before_pins: dict[str, State] = {}

    async def read_before_pins(new_ids: dict[str, int]) -> None:
        before_pins["MS1"] = await stored(new_ids["MS1"])

    since = len(agent.calls)
    again = await load_plan(agent, project, after_relations=read_before_pins)
    assert {r.code for r in again.change_set if r.action == "exists"} == (
        set(BY_CODE) - {"B1"}
    )
    assert [
        (r.action, r.code, r.detail) for r in again.change_set if r.action != "exists"
    ] == [
        ("create", "B1", "takes phase B's dates 2027-03-09..2027-03-18"),
        ("relate", "MS1", "follows B3"),
        ("pin", "MS1", "2027-03-26 (manual scheduling)"),
    ], again.change_set
    writes = agent.writes(since)
    assert [tool for tool, _ in writes] == [
        "create_work_package",
        "create_work_package_relation",
        "update_work_package",
    ], writes
    assert writes[0][1]["subject"] == BY_CODE["B1"].subject, writes
    assert (writes[1][1]["from_id"], writes[1][1]["to_id"]) == (
        ids["MS1"],
        ids["B3"],
    ), writes
    assert writes[2][1]["work_package_id"] == ids["MS1"], writes
    # Without the pin, MS1 would have stayed here.
    assert before_pins == {"MS1": State(None, "2027-03-19", "2027-03-19", False)}

    ids = again.ids
    await verify(agent, project, ids)
    await assert_plan_state(
        project, ids, EXPECTED | {"B1": ("B", "2027-03-09", "2027-03-18", True)}
    )


# --- the chain walk (#433) ------------------------------------------------------


def predecessors(answer: list[Related], wp_id: int) -> set[int]:
    """The items wp_id follows, in an answer of list_work_package_relations."""
    return {r.to_id for r in answer if r.type == "follows" and r.from_id == wp_id}


@dataclass
class Walked:
    reached: dict[int, bool | None]  # each item reached -> scheduled manually
    answers: dict[int, list[Related]]  # each item -> its own relations
    children: dict[int, list[Listed]]  # each item listed -> its children
    held: dict[int, set[int]]  # each successor -> the items it waits for
    reads: dict[int, Detail]  # each item read, those it waits for included


@skill_section("Change work > Move a date in a chain")
async def walk(agent: Agent, origin: int, shown: Detail) -> Walked:
    """ "Move a date in a chain": from the item you change and each item
    that moves, its successors, every parent above it, to the top, and
    their children (and, for a span, the children of a child scheduled
    manually, on down), and for a successor its own relations and its
    children; each read with get_work_package. The walk goes no further
    from a successor or child scheduled manually, and from a parent
    scheduled manually only up (#433). Each answer is read once and
    reused. A successor's own answer shows the item it was reached from
    among its predecessors. A successor scheduled automatically waits for
    its own predecessors and those of each parent above it scheduled
    automatically, stopping before the first scheduled manually (#433):
    their dates are read too."""
    reached: dict[int, bool | None] = {}
    answers: dict[int, list[Related]] = {}
    children: dict[int, list[Listed]] = {}
    reads: dict[int, Detail] = {origin: shown}
    how_reached: dict[int, str] = {}
    found: list[tuple[int, int]] = []  # (successor, the item it follows)
    # (work package, how it was reached, its read)
    queue: list[tuple[int, str, Detail]] = [(origin, "origin", shown)]

    async def own_relations(wp_id: int) -> list[Related]:
        answers[wp_id] = relations(
            await agent("list_work_package_relations", work_package_id=wp_id)
        )
        return answers[wp_id]

    async def descendants(wp_id: int) -> None:
        """A parent spans all its descendants (#433): a child scheduled
        automatically already spans its own, one scheduled manually may
        not, so its children are listed too, on down."""
        for child in children[wp_id]:
            if child.id not in reads:
                reads[child.id] = detail(
                    await agent("get_work_package", work_package_id=child.id)
                )
            if reads[child.id].manual and child.id not in children:
                children[child.id] = listed(
                    await agent(
                        "list_work_package_children",
                        work_package_id=child.id,
                        page_size=100,
                    )
                )
                await descendants(child.id)

    async def reach(wp_id: int, how: str) -> None:
        if wp_id == origin or wp_id in reached:
            return
        read = detail(await agent("get_work_package", work_package_id=wp_id))
        reached[wp_id], reads[wp_id], how_reached[wp_id] = read.manual, read, how
        if not read.manual:  # nothing moves through a manual one
            queue.append((wp_id, how, read))
        elif how == "parent" and read.parent:
            # It keeps its dates, but a parent scheduled automatically
            # above it still spans the item that moves (#433).
            await reach(read.parent, "parent")
        elif how == "successor":
            # A successor's own relations, whether or not it moves:
            # another item's answer shows only that item's (#427). Those
            # of one that moves are read once, when the walk goes on
            # from it.
            await own_relations(wp_id)

    while queue:
        wp_id, how, read = queue.pop(0)
        if read.parent:
            # Every parent above it, to the top: reach() queues those
            # scheduled automatically and climbs past the others.
            await reach(read.parent, "parent")
        # A parent's own relations also show its predecessors (#433).
        for rel in await own_relations(wp_id):
            if rel.type == "follows" and rel.to_id == wp_id:
                found.append((rel.from_id, wp_id))
                await reach(rel.from_id, "successor")
        if how != "origin":
            # A parent's children, those that don't move included, give
            # its new span (#433); a successor's (or its child's) are
            # reached, each placed by its own predecessors and its
            # parents'. One answer serves both.
            children[wp_id] = listed(
                await agent(
                    "list_work_package_children",
                    work_package_id=wp_id,
                    page_size=100,
                )
            )
            if how != "parent":
                for child in children[wp_id]:
                    await reach(child.id, "child")
            await descendants(wp_id)
    for successor, via in found:
        if successor in answers:  # not a manual one reached as a child
            assert via in predecessors(answers[successor], successor), (
                successor,
                via,
                answers[successor],
            )

    def waits_for(wp_id: int) -> set[int]:
        """Its own predecessors and those of each parent above it, up to
        the first scheduled manually (#433)."""
        items = predecessors(answers[wp_id], wp_id)
        parent = reads[wp_id].parent
        while parent is not None and reads[parent].manual is False:
            items |= predecessors(answers[parent], parent)
            parent = reads[parent].parent
        return items

    held = {
        wp_id: waits_for(wp_id)
        for wp_id, how in how_reached.items()
        if how in ("successor", "child") and reached[wp_id] is False
    }
    # Their dates, except those the walk has already read.
    for wp_id in sorted(set().union(*held.values()) - set(reads)):
        reads[wp_id] = detail(await agent("get_work_package", work_package_id=wp_id))
    return Walked(reached, answers, children, held, reads)


def span(
    walked: Walked, parent: int, moved: dict[int, tuple[str, str]]
) -> tuple[str, str]:
    """A parent's span as the walk reads it (#433): from the earliest date to
    the latest of the descendants it listed, those of a child scheduled
    manually included, each item in ``moved`` at its new dates."""
    days: list[str] = []
    below = [parent]
    while below:
        for child in walked.children.get(below.pop(), []):
            days += [d for d in moved.get(child.id, (child.start, child.due)) if d]
            below.append(child.id)
    assert days, f"#{parent}: the walk listed no dated descendant"
    return min(days), max(days)


@skill_section(
    "Change work",
    "Change work > Re-parent",
    "Change work > Empty a field",
    "Change work > Change a relation's type or direction",
    "Change work > Move a date in a chain",
    "Conventions",
    "Start of a session (reads)",
    "Load a plan",
    "Verify (reads)",
)
async def test_change_work(agent, project):
    """SKILL.md, "Change work": an item read before it changes, a status
    change previewed first, re-parenting a child without dates and making it
    top-level (neither phase's dates move, because the new parent follows
    nothing), emptying fields with clear,
    replacing a relation (as "Load a plan" relates, and with the description
    that lists it, as "Conventions" asks), and moving a date in a chain,
    whose successors and their phases move while the pinned milestone holds,
    a phase's child, which moves a task that follows the phase, a task held
    back by its phase's predecessor, and a phase whose new span comes from
    another child too. Before each move the chain is walked as the skill
    says (successors, the parents above and their predecessors, a parent's
    and a successor's children) and each item reached is read for its
    scheduling mode.
    Statuses are resolved as at the "Start of a session (reads)", relations
    read as in "Verify (reads)".

    Clearing a work package's dates keeps its duration, so when it gets a
    predecessor afterwards it gets a due date too, unlike one that never had
    dates."""
    ids = (await load_plan(agent, project)).ids
    statuses = named_ids(await agent("list_statuses"))

    # Status: allowed values first.
    preview = await agent(
        "get_work_package_allowed_values",
        work_package_id=ids["A2"],
        status_id=statuses["In progress"],
    )
    assert re.search(
        rf"Allowed \(\d+\): .*\bIn progress \(ID: {statuses['In progress']}\)",
        preview,
    ), preview
    assert "No validation errors" in preview, preview
    await agent(
        "update_work_package",
        work_package_id=ids["A2"],
        status_id=statuses["In progress"],
    )
    assert (await stored_raw(ids["A2"]))["_links"]["status"]["title"] == "In progress"

    # Re-parent B1 under A, then make it top-level. First read B1 (step 1:
    # the "before" of the change set), both parents' dates (the side
    # effects) and the new parent's relations: A is top-level, so no parent
    # above it has any to read.
    shown = detail(await agent("get_work_package", work_package_id=ids["B1"]))
    assert (shown.parent, shown.start, shown.due) == (ids["B"], None, None), shown
    for code in ("A", "B"):
        shown = detail(await agent("get_work_package", work_package_id=ids[code]))
        assert (shown.start, shown.due) == EXPECTED[code][1:3], code
    assert (
        relations(await agent("list_work_package_relations", work_package_id=ids["A"]))
        == []
    )
    await agent("update_work_package", work_package_id=ids["B1"], parent_id=ids["A"])
    assert (await stored(ids["B1"])).parent == ids["A"]
    await agent("update_work_package", work_package_id=ids["B1"], clear=["parent"])
    assert (await stored(ids["B1"])).parent is None
    # A follows nothing, so the dateless child leaving B and joining A stays
    # without dates and changes neither phase's dates. Under a parent that
    # follows a work package with dates it would get a start date
    # (WorkPackages::SetAttributesService#new_start_date_from_parent).
    assert (await stored(ids["B1"])).start is None
    assert (await stored(ids["B1"])).due is None
    assert await stored(ids["A"]) == State(None, "2027-03-01", "2027-03-08", False)
    assert await stored(ids["B"]) == State(None, "2027-03-09", "2027-03-18", False)

    # Empty fields: only clear does; a parameter left out changes nothing.
    await agent(
        "update_work_package",
        work_package_id=ids["B1"],
        start_date="2027-03-01",
        due_date="2027-03-02",
    )
    await agent(
        "update_work_package",
        work_package_id=ids["B1"],
        clear=["start_date", "due_date", "description"],
    )
    b1 = await stored_raw(ids["B1"])
    assert (b1.get("startDate"), b1.get("dueDate")) == (None, None), b1
    assert not (b1.get("description") or {}).get("raw"), b1["description"]
    # Clearing both dates keeps the duration: with neither date, OpenProject
    # can't derive it (WorkPackages::SetAttributesService
    # #derivable_by_others_absence?, the same in 15.5.1, 16.6.10, 17.9.10 and
    # 18.0.1). It shows when the work package is scheduled again, below.
    assert b1.get("duration") == "P2D", b1.get("duration")
    assert b1["subject"] == BY_CODE["B1"].subject

    # Change a relation's type: delete it and create a new one, and keep the
    # description's dependency list in step.
    relates = new_id(
        await agent(
            "create_work_package_relation",
            from_id=ids["B1"],
            to_id=ids["A1"],
            type="relates",
        )
    )
    await agent("delete_work_package_relation", relation_id=relates)
    await agent(
        "create_work_package_relation",
        from_id=ids["B1"],
        to_id=ids["A1"],
        type="follows",
    )
    await agent(
        "update_work_package", work_package_id=ids["B1"], description="After: A1."
    )
    shown = relations(
        await agent("list_work_package_relations", work_package_id=ids["B1"])
    )
    assert [(r.type, r.from_id, r.to_id) for r in shown] == [
        ("follows", ids["B1"], ids["A1"])
    ]
    assert await gone(f"/relations/{relates}")
    # A successor without dates gets a start date ("Load a plan",
    # "Durations") and automatic scheduling; this one also a due date, from
    # the 2 working days it kept when its dates were cleared.
    assert await stored(ids["B1"]) == State(None, "2027-03-04", "2027-03-05", False)
    assert (await stored_raw(ids["B1"]))["description"]["raw"] == "After: A1."

    # Move a date in a chain: A1 a week later moves its successors and their
    # phases; the pinned milestone stays. A1 is read first (step 1), then,
    # before the change set, the skill's walk reads the scheduling mode of
    # every item reached: it decides which move, and the list tools don't
    # show it.
    since = len(agent.calls)
    shown = detail(await agent("get_work_package", work_package_id=ids["A1"]))
    assert (shown.start, shown.due) == ("2027-03-01", "2027-03-03"), shown
    code_of = {wp_id: code for code, wp_id in ids.items()}
    walked = await walk(agent, ids["A1"], shown)
    reached, answers = walked.reached, walked.answers
    assert {code_of[wp_id]: manual for wp_id, manual in reached.items()} == {
        "A2": False,
        "B1": False,
        "B2": False,
        "B3": False,
        "MS1": True,
        "A": False,
        "B": False,
    }
    # Each successor's own answer shows the items it follows (#427). Here
    # each follows one item; the phase-level walk below has one with two.
    assert {
        code_of[wp_id]: {code_of[p] for p in predecessors(answers[wp_id], wp_id)}
        for wp_id in reached
        if code_of[wp_id] not in ("A", "B")
    } == {"A2": {"A1"}, "B1": {"A1"}, "B2": {"A2"}, "B3": {"B2"}, "MS1": {"B3"}}
    # The phases follow nothing, so each successor waits only for its own
    # predecessors; their children give their new spans (#433).
    assert {
        code_of[wp_id]: {code_of[p] for p in items}
        for wp_id, items in walked.held.items()
    } == {"A2": {"A1"}, "B1": {"A1"}, "B2": {"A2"}, "B3": {"B2"}}
    assert {
        code_of[wp_id]: {code_of[child.id] for child in listing}
        for wp_id, listing in walked.children.items()
        if code_of[wp_id] in ("A", "B")
    } == {"A": {"A1", "A2"}, "B": {"B2", "B3"}}  # B1 is top-level now
    assert agent.writes(since) == []
    answer = await agent(
        "update_work_package",
        work_package_id=ids["A1"],
        start_date="2027-03-08",
        due_date="2027-03-10",
    )
    moved = rescheduled(answer)
    # Every item that moves, parents included.
    assert {ids[c] for c in ("A2", "B2", "B3", "B1", "A", "B")} <= moved, answer
    assert ids["MS1"] not in moved, answer
    expected = {
        "A2": ("2027-03-11", "2027-03-15"),
        "B2": ("2027-03-16", "2027-03-22"),
        "B3": ("2027-03-23", "2027-03-25"),
        "B1": ("2027-03-11", "2027-03-12"),
        "A": ("2027-03-08", "2027-03-15"),
        "B": ("2027-03-16", "2027-03-25"),
        "MS1": ("2027-03-26", "2027-03-26"),
    }
    for code, dates in expected.items():
        state = await stored(ids[code])
        assert (state.start, state.due) == dates, code
    assert (await stored(ids["MS1"])).manual is True

    # A relation at phase level: a task that follows a phase moves when a
    # child of the phase moves the phase. The child has no relation of its
    # own, so only the walk through its parent finds the task. The task also
    # follows an earlier task, Q, which only its own relations show (#427).
    task, phase_type = project.types["task"], project.types["phase"]
    p = new_id(
        await agent(
            "create_work_package",
            project_id=project.id,
            subject="P Pilot",
            type_id=phase_type,
        )
    )
    p1 = new_id(
        await agent(
            "create_work_package",
            project_id=project.id,
            subject="P1 Run the pilot",
            type_id=task,
            parent_id=p,
            start_date="2027-04-05",
            due_date="2027-04-07",
        )
    )
    q = new_id(
        await agent(
            "create_work_package",
            project_id=project.id,
            subject="Q Book the pilot site",
            type_id=task,
            start_date="2027-04-01",
            due_date="2027-04-02",
        )
    )
    c = new_id(
        await agent(
            "create_work_package",
            project_id=project.id,
            subject="C Review the pilot",
            type_id=task,
            start_date="2027-04-08",
            due_date="2027-04-09",
            description="After: P, Q.",
        )
    )
    await agent("create_work_package_relation", from_id=c, to_id=p, type="follows")
    # Q with its lag allows Tuesday 04-06: P still holds C back.
    await agent(
        "create_work_package_relation", from_id=c, to_id=q, type="follows", lag=1
    )
    assert await stored(p) == State(None, "2027-04-05", "2027-04-07", False)
    assert await stored(c) == State(None, "2027-04-08", "2027-04-09", False)
    since = len(agent.calls)
    shown = detail(await agent("get_work_package", work_package_id=p1))
    assert (shown.parent, shown.manual) == (p, True), shown
    walked = await walk(agent, p1, shown)
    reached, answers = walked.reached, walked.answers
    assert reached == {p: False, c: False}
    # C's own answer shows both items it follows, and Q's lag; P's answer,
    # through which the walk found C, shows only C following P.
    assert predecessors(answers[c], c) == {p, q}, answers[c]
    assert {r.lag for r in answers[c] if r.to_id == q} == {1}, answers[c]
    assert [(r.from_id, r.to_id) for r in answers[p]] == [(c, p)], answers[p]
    # Q, which the walk doesn't reach, is read for its dates.
    assert walked.held == {c: {p, q}}, walked.held
    assert (walked.reads[q].start, walked.reads[q].due) == ("2027-04-01", "2027-04-02")
    assert agent.writes(since) == []
    answer = await agent(
        "update_work_package",
        work_package_id=p1,
        start_date="2027-04-12",
        due_date="2027-04-14",
    )
    assert {p, c} <= rescheduled(answer), answer
    assert await stored(p) == State(None, "2027-04-12", "2027-04-14", False)
    assert await stored(c) == State(None, "2027-04-15", "2027-04-16", False)

    # A successor held back through its parent (#433): S, in phase R, follows
    # T, and R follows X. S waits for X as for its own predecessors
    # (WorkPackages::ScheduleDependency#automatically_scheduled_ancestors, as
    # Relations::Scopes::UsedForSchedulingOf, 15-18), so T finishing earlier
    # than X leaves S where it is: only R's relations show X.
    x = new_id(
        await agent(
            "create_work_package",
            project_id=project.id,
            subject="X Approve the rollout budget",
            type_id=task,
            start_date="2027-05-10",
            due_date="2027-05-14",
        )
    )
    t = new_id(
        await agent(
            "create_work_package",
            project_id=project.id,
            subject="T Draft the training plan",
            type_id=task,
            start_date="2027-05-03",
            due_date="2027-05-05",
        )
    )
    r = new_id(
        await agent(
            "create_work_package",
            project_id=project.id,
            subject="R Rollout",
            type_id=phase_type,
            description="After: X.",
        )
    )
    s = new_id(
        await agent(
            "create_work_package",
            project_id=project.id,
            subject="S Train the staff",
            type_id=task,
            parent_id=r,
            start_date="2027-05-17",
            due_date="2027-05-18",
            description="After: T.",
        )
    )
    await agent("create_work_package_relation", from_id=r, to_id=x, type="follows")
    await agent("create_work_package_relation", from_id=s, to_id=t, type="follows")
    # S switched to automatic with its first predecessor; X, through R, keeps
    # it on Monday 05-17 (T alone would allow Thursday 05-06).
    assert await stored(s) == State(r, "2027-05-17", "2027-05-18", False)
    assert await stored(r) == State(None, "2027-05-17", "2027-05-18", False)
    since = len(agent.calls)
    shown = detail(await agent("get_work_package", work_package_id=t))
    assert (shown.start, shown.due, shown.manual) == ("2027-05-03", "2027-05-05", True)
    walked = await walk(agent, t, shown)
    assert walked.reached == {s: False, r: False}
    # S's own answer shows only T; R's shows X, which the walk reads for its
    # dates: X finishes 05-14, after T's new finish (05-12), so S stays.
    assert predecessors(walked.answers[s], s) == {t}, walked.answers[s]
    assert predecessors(walked.answers[r], r) == {x}, walked.answers[r]
    assert walked.held == {s: {t, x}}, walked.held
    assert walked.reads[x].due == "2027-05-14", walked.reads[x]
    assert agent.writes(since) == []
    answer = await agent(
        "update_work_package",
        work_package_id=t,
        start_date="2027-05-10",
        due_date="2027-05-12",
    )
    assert not {s, r} & rescheduled(answer), answer
    assert await stored(s) == State(r, "2027-05-17", "2027-05-18", False)
    assert await stored(r) == State(None, "2027-05-17", "2027-05-18", False)

    # A parent's new span comes from all its children (#433): U2 moves with
    # V, and phase U then runs from U1's start, which doesn't move, to U2's
    # new finish. Only the list of U's children shows U1.
    u = new_id(
        await agent(
            "create_work_package",
            project_id=project.id,
            subject="U Launch event",
            type_id=phase_type,
        )
    )
    u1 = new_id(
        await agent(
            "create_work_package",
            project_id=project.id,
            subject="U1 Book the venue",
            type_id=task,
            parent_id=u,
            start_date="2027-06-01",
            due_date="2027-06-04",
        )
    )
    v = new_id(
        await agent(
            "create_work_package",
            project_id=project.id,
            subject="V Print the invitations",
            type_id=task,
            start_date="2027-06-07",
            due_date="2027-06-08",
        )
    )
    u2 = new_id(
        await agent(
            "create_work_package",
            project_id=project.id,
            subject="U2 Send the invitations",
            type_id=task,
            parent_id=u,
            start_date="2027-06-09",
            due_date="2027-06-10",
            description="After: V.",
        )
    )
    await agent("create_work_package_relation", from_id=u2, to_id=v, type="follows")
    assert await stored(u2) == State(u, "2027-06-09", "2027-06-10", False)
    assert await stored(u) == State(None, "2027-06-01", "2027-06-10", False)
    since = len(agent.calls)
    shown = detail(await agent("get_work_package", work_package_id=v))
    assert (shown.start, shown.due, shown.manual) == ("2027-06-07", "2027-06-08", True)
    walked = await walk(agent, v, shown)
    assert walked.reached == {u2: False, u: False}
    assert walked.held == {u2: {v}}, walked.held
    # V a week later moves U2 to 06-16..06-17. U's new span: the earliest
    # and the latest date of its children, U2's new dates in place of its
    # old ones.
    spans = {child.id: (child.start, child.due) for child in walked.children[u]}
    assert spans == {
        u1: ("2027-06-01", "2027-06-04"),
        u2: ("2027-06-09", "2027-06-10"),
    }, walked.children[u]
    spans[u2] = ("2027-06-16", "2027-06-17")
    ends = [day for span in spans.values() for day in span if day]
    assert (min(ends), max(ends)) == ("2027-06-01", "2027-06-17")
    assert agent.writes(since) == []
    answer = await agent(
        "update_work_package",
        work_package_id=v,
        start_date="2027-06-14",
        due_date="2027-06-15",
    )
    assert {u2, u} <= rescheduled(answer), answer
    assert await stored(u2) == State(u, "2027-06-16", "2027-06-17", False)
    assert await stored(u) == State(None, "2027-06-01", "2027-06-17", False)
    assert await stored(u1) == State(u, "2027-06-01", "2027-06-04", True)


@skill_section(
    "Change work",
    "Change work > Move a date in a chain",
    "Load a plan",
    "Mistakes to avoid",
)
async def test_move_a_date_through_parents(agent: Agent, project: Project) -> None:
    """SKILL.md, "Change work", "Move a date in a chain", through parents
    (#433). The work packages are created as in "Load a plan", each pin
    after the relations ("Mistakes to avoid"). Each case checks the state
    it starts from, walks before the change, then checks what the walk read
    and the dates OpenProject sets (WorkPackages::SetScheduleService,
    WorkPackages::ScheduleDependency and WorkPackages::Scopes::ForScheduling,
    the same in 15.5.1, 16.6.10, 17.9.10 and 18.0.1):

    - G, scheduled automatically, holds M, scheduled manually, which holds
      L and its child K. K moves with its predecessor: past M the walk still
      climbs to G, which spans K, and reaches G's successor; M's own
      predecessor doesn't hold K back, and M keeps its dates;
    - P2's child MC, scheduled manually, has a child GC outside MC's dates:
      P2 spans GC, which only the list of MC's children shows;
    - P3's children C1 and C2 are each placed by their own predecessors and
      P3's: when P3's predecessor moves, C1 moves, C2, held by a later
      predecessor of its own, stays, and P3 spans both."""
    task, phase_type = project.types["task"], project.types["phase"]

    async def create(subject: str, type_id: int = task, **fields: Any) -> int:
        return new_id(
            await agent(
                "create_work_package",
                project_id=project.id,
                subject=subject,
                type_id=type_id,
                **fields,
            )
        )

    async def follows(later: int, earlier: int) -> None:
        await agent(
            "create_work_package_relation", from_id=later, to_id=earlier, type="follows"
        )

    # G > M > L > K, K after Y, M after Z, H after G. Each phase switches to
    # automatic with its first child, K with its first predecessor; M, then
    # pinned, holds K back no longer: Z's 07-14 would start K on 07-15.
    y = await create(
        "Y Collect the survey", start_date="2027-07-05", due_date="2027-07-06"
    )
    z = await create(
        "Z Sign the contract", start_date="2027-07-12", due_date="2027-07-14"
    )
    g = await create("G Field study", phase_type)
    m = await create(
        "M Regional study", phase_type, parent_id=g, description="After: Z."
    )
    l_ = await create("L Site visits", phase_type, parent_id=m)
    k = await create(
        "K Visit the sites",
        parent_id=l_,
        start_date="2027-07-07",
        due_date="2027-07-20",  # 10 working days
        description="After: Y.",
    )
    await follows(k, y)
    await follows(m, z)
    await agent(
        "update_work_package",
        work_package_id=m,
        schedule_manually=True,
        start_date="2027-07-19",
        due_date="2027-07-20",
    )
    h = await create(
        "H Write the report",
        start_date="2027-07-21",
        due_date="2027-07-22",
        description="After: G.",
    )
    await follows(h, g)
    await assert_start(
        "G > M > L > K",
        {
            "Y": (y, State(None, "2027-07-05", "2027-07-06", True)),
            "K": (k, State(l_, "2027-07-07", "2027-07-20", False)),
            "L": (l_, State(m, "2027-07-07", "2027-07-20", False)),
            "M": (m, State(g, "2027-07-19", "2027-07-20", True)),
            "G": (g, State(None, "2027-07-07", "2027-07-20", False)),
            "H": (h, State(None, "2027-07-21", "2027-07-22", False)),
        },
    )
    since = len(agent.calls)
    shown = detail(await agent("get_work_package", work_package_id=y))
    assert (shown.start, shown.due, shown.manual) == ("2027-07-05", "2027-07-06", True)
    walked = await walk(agent, y, shown)
    # Past M, which keeps its dates, the walk climbs to G and reaches H.
    assert walked.reached == {k: False, l_: False, m: True, g: False, h: False}, (
        walked.reached
    )
    # K waits for Y only: the count stops before M, whose relations (Z)
    # aren't read.
    assert walked.held == {k: {y}, h: {g}}, walked.held
    assert m not in walked.answers and z not in walked.reads, walked.answers
    # Y a week later moves K to 07-14..07-27, its 10 days kept, and L with
    # it. G spans its descendants: M's own dates, and below M, read from
    # M's children because M is manual, L and K at their new dates.
    assert [child.id for child in walked.children[g]] == [m]
    assert [child.id for child in walked.children[m]] == [l_]
    moved = {k: ("2027-07-14", "2027-07-27"), l_: ("2027-07-14", "2027-07-27")}
    assert span(walked, g, moved) == ("2027-07-14", "2027-07-27")
    assert agent.writes(since) == []
    answer = await agent(
        "update_work_package",
        work_package_id=y,
        start_date="2027-07-12",
        due_date="2027-07-13",
    )
    assert {k, l_, g, h} <= rescheduled(answer), answer
    assert m not in rescheduled(answer), answer
    assert await stored(k) == State(l_, "2027-07-14", "2027-07-27", False)
    assert await stored(l_) == State(m, "2027-07-14", "2027-07-27", False)
    assert await stored(m) == State(g, "2027-07-19", "2027-07-20", True)
    assert await stored(g) == State(None, "2027-07-14", "2027-07-27", False)
    assert await stored(h) == State(None, "2027-07-28", "2027-07-29", False)

    # P2 holds MC, scheduled manually, and C3; MC holds GC, after MC's
    # dates. MC switched to automatic with GC and is pinned to other dates.
    v3 = await create(
        "V3 Order the samples", start_date="2027-08-02", due_date="2027-08-03"
    )
    p2 = await create("P2 Lab work", phase_type)
    mc = await create("MC Outsourced tests", phase_type, parent_id=p2)
    gc = await create(
        "GC Run the external tests",
        parent_id=mc,
        start_date="2027-08-23",
        due_date="2027-08-27",
    )
    await agent(
        "update_work_package",
        work_package_id=mc,
        schedule_manually=True,
        start_date="2027-08-16",
        due_date="2027-08-20",
    )
    c3 = await create(
        "C3 Test the samples",
        parent_id=p2,
        start_date="2027-08-04",
        due_date="2027-08-06",
        description="After: V3.",
    )
    await follows(c3, v3)
    await assert_start(
        "P2 > MC > GC",
        {
            "V3": (v3, State(None, "2027-08-02", "2027-08-03", True)),
            "C3": (c3, State(p2, "2027-08-04", "2027-08-06", False)),
            "MC": (mc, State(p2, "2027-08-16", "2027-08-20", True)),
            "GC": (gc, State(mc, "2027-08-23", "2027-08-27", True)),
            "P2": (p2, State(None, "2027-08-04", "2027-08-27", False)),
        },
    )
    since = len(agent.calls)
    shown = detail(await agent("get_work_package", work_package_id=v3))
    assert (shown.start, shown.due, shown.manual) == ("2027-08-02", "2027-08-03", True)
    walked = await walk(agent, v3, shown)
    assert walked.reached == {c3: False, p2: False}, walked.reached
    assert walked.held == {c3: {v3}}, walked.held
    assert {child.id for child in walked.children[p2]} == {mc, c3}
    assert [child.id for child in walked.children[mc]] == [gc]
    # V3 a week later moves C3 to 08-11..08-13. P2 then runs to GC's 08-27:
    # its children alone would end it on MC's 08-20.
    assert span(walked, p2, {c3: ("2027-08-11", "2027-08-13")}) == (
        "2027-08-11",
        "2027-08-27",
    )
    assert agent.writes(since) == []
    answer = await agent(
        "update_work_package",
        work_package_id=v3,
        start_date="2027-08-09",
        due_date="2027-08-10",
    )
    assert {c3, p2} <= rescheduled(answer), answer
    assert not {mc, gc} & rescheduled(answer), answer
    assert await stored(c3) == State(p2, "2027-08-11", "2027-08-13", False)
    assert await stored(p2) == State(None, "2027-08-11", "2027-08-27", False)
    assert await stored(mc) == State(p2, "2027-08-16", "2027-08-20", True)
    assert await stored(gc) == State(mc, "2027-08-23", "2027-08-27", True)

    # P3 follows W; its child C1 has no predecessor of its own, C2 follows
    # Z2. Both scheduled automatically: C2 with its first predecessor, C1
    # unpinned, which holds through P3's predecessor.
    w = await create(
        "W Approve the design", start_date="2027-09-06", due_date="2027-09-07"
    )
    z2 = await create(
        "Z2 Deliver the parts", start_date="2027-09-13", due_date="2027-09-17"
    )
    p3 = await create("P3 Build", phase_type, description="After: W.")
    c1 = await create(
        "C1 Build the frame",
        parent_id=p3,
        start_date="2027-09-08",
        due_date="2027-09-09",
    )
    c2 = await create(
        "C2 Fit the parts",
        parent_id=p3,
        start_date="2027-09-20",
        due_date="2027-09-22",
        description="After: Z2.",
    )
    await follows(p3, w)
    await follows(c2, z2)
    answer = await agent(
        "update_work_package", work_package_id=c1, schedule_manually=False
    )
    assert "was not applied" not in answer, answer
    await assert_start(
        "P3 with C1 and C2",
        {
            "W": (w, State(None, "2027-09-06", "2027-09-07", True)),
            "Z2": (z2, State(None, "2027-09-13", "2027-09-17", True)),
            "C1": (c1, State(p3, "2027-09-08", "2027-09-09", False)),
            "C2": (c2, State(p3, "2027-09-20", "2027-09-22", False)),
            "P3": (p3, State(None, "2027-09-08", "2027-09-22", False)),
        },
    )
    since = len(agent.calls)
    shown = detail(await agent("get_work_package", work_package_id=w))
    assert (shown.start, shown.due, shown.manual) == ("2027-09-06", "2027-09-07", True)
    walked = await walk(agent, w, shown)
    # P3's children are reached and read like successors: each waits for its
    # own predecessors and P3's.
    assert walked.reached == {p3: False, c1: False, c2: False}, walked.reached
    assert walked.held == {p3: {w}, c1: {w}, c2: {z2, w}}, walked.held
    assert walked.reads[z2].due == "2027-09-17", walked.reads[z2]
    # W a week later (to 09-14) moves C1 to 09-15..09-16; Z2 still holds C2
    # on 09-20..09-22. P3 spans both.
    assert span(walked, p3, {c1: ("2027-09-15", "2027-09-16")}) == (
        "2027-09-15",
        "2027-09-22",
    )
    assert agent.writes(since) == []
    answer = await agent(
        "update_work_package",
        work_package_id=w,
        start_date="2027-09-13",
        due_date="2027-09-14",
    )
    assert {c1, p3} <= rescheduled(answer), answer
    assert c2 not in rescheduled(answer), answer
    assert await stored(c1) == State(p3, "2027-09-15", "2027-09-16", False)
    assert await stored(c2) == State(p3, "2027-09-20", "2027-09-22", False)
    assert await stored(p3) == State(None, "2027-09-15", "2027-09-22", False)


@skill_section(
    "Delete",
    "Delete > A work package",
    "Change work",
    "Change work > Move a date in a chain",
    "Load a plan",
)
async def test_delete_the_predecessor_of_a_phase(
    agent: Agent, project: Project
) -> None:
    """SKILL.md, "Delete", "A work package" (#433): deleting X4, which phase
    P4 follows. Before the delete, the walk the skill asks for: X4's
    children, relations and logged time; P4, the survivor, read for its
    mode and its description; P4's children, which lose the predecessor,
    with the predecessors each keeps and their dates; X4's parent; and from
    D1, which moves, the walk on as in "Change work" ("Move a date in a
    chain"). Then the delete and the description edit. The work packages
    are created as in "Load a plan".

    P4 keeps its mode and spans its children (WorkPackages::DeleteService
    reschedules X4's successors; SetScheduleService#reschedule, 15-18): D1
    moves earlier, to the date its own predecessor allows, and D2, left
    with no predecessor, goes back to manual with its dates."""
    task, phase_type = project.types["task"], project.types["phase"]

    async def create(subject: str, type_id: int = task, **fields: Any) -> int:
        return new_id(
            await agent(
                "create_work_package",
                project_id=project.id,
                subject=subject,
                type_id=type_id,
                **fields,
            )
        )

    async def follows(later: int, earlier: int) -> None:
        await agent(
            "create_work_package_relation", from_id=later, to_id=earlier, type="follows"
        )

    y4 = await create(
        "Y4 Draft the agenda", start_date="2027-10-04", due_date="2027-10-05"
    )
    x4 = await create(
        "X4 Book the hall", start_date="2027-10-04", due_date="2027-10-08"
    )
    p4 = await create("P4 Workshop", phase_type, description="After: X4.")
    d1 = await create(
        "D1 Send the agenda",
        parent_id=p4,
        start_date="2027-10-11",
        due_date="2027-10-12",
        description="After: Y4.",
    )
    d2 = await create(
        "D2 Run the workshop",
        parent_id=p4,
        start_date="2027-10-11",
        due_date="2027-10-13",
    )
    await follows(p4, x4)
    await follows(d1, y4)
    # D2 follows nothing of its own: unpinned, it holds through P4's X4.
    answer = await agent(
        "update_work_package", work_package_id=d2, schedule_manually=False
    )
    assert "was not applied" not in answer, answer
    await assert_start(
        "P4 after X4",
        {
            "Y4": (y4, State(None, "2027-10-04", "2027-10-05", True)),
            "X4": (x4, State(None, "2027-10-04", "2027-10-08", True)),
            "D1": (d1, State(p4, "2027-10-11", "2027-10-12", False)),
            "D2": (d2, State(p4, "2027-10-11", "2027-10-13", False)),
            "P4": (p4, State(None, "2027-10-11", "2027-10-13", False)),
        },
    )

    since = len(agent.calls)
    # What goes: X4 and its relations; no child, no time logged.
    assert (
        listed(
            await agent("list_work_package_children", work_package_id=x4, page_size=100)
        )
        == []
    )
    going = relations(await agent("list_work_package_relations", work_package_id=x4))
    assert [(r.type, r.from_id, r.to_id) for r in going] == [("follows", p4, x4)]
    assert (
        await agent("list_time_entries", work_package_id=x4) == "No time entries found."
    )
    # The survivor, read for its description (it names X4) and its mode: P4
    # has children, so it keeps its mode and the children lose X4.
    survivor = detail(await agent("get_work_package", work_package_id=p4))
    assert (survivor.parent, survivor.manual) == (None, False), survivor
    assert "X4" in survivor.description, survivor.description
    children = listed(
        await agent("list_work_package_children", work_package_id=p4, page_size=100)
    )
    assert {child.id for child in children} == {d1, d2}
    reads: dict[int, Detail] = {}
    kept: dict[int, set[int]] = {}
    for child in children:
        reads[child.id] = detail(
            await agent("get_work_package", work_package_id=child.id)
        )
        assert reads[child.id].manual is False, reads[child.id]
        own = relations(
            await agent("list_work_package_relations", work_package_id=child.id)
        )
        kept[child.id] = predecessors(own, child.id)
    # P4 is top-level and keeps no predecessor: each child keeps its own.
    assert kept == {d1: {y4}, d2: set()}, kept
    shown = detail(await agent("get_work_package", work_package_id=y4))
    assert shown.due == "2027-10-05", shown
    # So D1 moves to 10-06..10-07, its 2 days kept, and D2 goes back to
    # manual on 10-11..10-13. X4, read for its parent, is top-level.
    assert detail(await agent("get_work_package", work_package_id=x4)).parent is None
    # From D1, which moves, walk on: P4 is reached, its children give its
    # new span, and it has no successor.
    walked = await walk(agent, d1, reads[d1])
    assert walked.reached == {p4: False}, walked.reached
    assert span(walked, p4, {d1: ("2027-10-06", "2027-10-07")}) == (
        "2027-10-06",
        "2027-10-13",
    )
    assert agent.writes(since) == []

    answer = await agent("delete_work_package", work_package_id=x4)
    await agent("update_work_package", work_package_id=p4, clear=["description"])
    assert f"#{p4} P4 Workshop lost a predecessor" in answer, answer
    assert await gone(f"/work_packages/{x4}")
    assert await stored_relations({y4, p4, d1, d2}) == {("follows", d1, y4)}
    assert await stored(p4) == State(None, "2027-10-06", "2027-10-13", False)
    assert await stored(d1) == State(p4, "2027-10-06", "2027-10-07", False)
    assert await stored(d2) == State(p4, "2027-10-11", "2027-10-13", True)
    assert not ((await stored_raw(p4)).get("description") or {}).get("raw")


@skill_section(
    "Change work",
    "Change work > Re-parent",
    "Change work > Move a date in a chain",
    "Load a plan",
    "Mistakes to avoid",
)
async def test_reparent_through_parents(agent: Agent, project: Project) -> None:
    """SKILL.md, "Change work", "Re-parent" (#433), with the work packages
    created as in "Load a plan" and pinned after their relations ("Mistakes
    to avoid"). Each case checks the state it starts from, reads what the
    skill asks before the change, then checks the dates OpenProject sets
    (WorkPackages::UpdateService#reschedule_related, SetScheduleService,
    ScheduleDependency, SetAttributesService#new_start_date and
    UpdateAncestorsService#switch_to_automatic_mode, the same in 15.5.1,
    16.6.10, 17.9.10 and 18.0.1):

    - CC leaves OP, which keeps no child: OP, scheduled automatically,
      becomes a leaf placed by its predecessor, here earlier, with its
      duration; NP5, a new parent scheduled manually without predecessors,
      switches to automatic and spans CC;
    - CH joins NP, under GP: it moves after NP's predecessor, and the walk
      on as in "Move a date in a chain" reaches CH's successor, NP's
      successor, GP and GP's successor, which all move;
    - MP, scheduled manually, follows MPX: its own predecessors count
      whatever its mode, so DL, without dates, gets a start date after MPX;
      CH2, scheduled automatically with a predecessor of its own, ends up
      placed by that one alone: setting its attributes first moves it after
      MPX (SetAttributesService#new_start_date, through MP's soonest start),
      then the rescheduling, which stops at a parent scheduled manually
      (ScheduleDependency#automatically_scheduled_ancestors), puts it back
      after its own predecessor. Without one, CH2 would switch to manual and
      keep the dates after MPX."""
    task, phase_type = project.types["task"], project.types["phase"]

    async def create(subject: str, type_id: int = task, **fields: Any) -> int:
        return new_id(
            await agent(
                "create_work_package",
                project_id=project.id,
                subject=subject,
                type_id=type_id,
                **fields,
            )
        )

    async def follows(later: int, earlier: int) -> None:
        await agent(
            "create_work_package_relation", from_id=later, to_id=earlier, type="follows"
        )

    async def due(wp_id: int) -> str | None:
        return detail(await agent("get_work_package", work_package_id=wp_id)).due

    # OP spans its only child CC, scheduled manually, after a gap: PR, OP's
    # predecessor, allows 11-03.
    pr = await create(
        "PR Survey the site", start_date="2027-11-01", due_date="2027-11-02"
    )
    op = await create("OP Groundwork", phase_type, description="After: PR.")
    cc = await create(
        "CC Pour the slab", parent_id=op, start_date="2027-11-08", due_date="2027-11-10"
    )
    await follows(op, pr)
    np5 = await create("NP5 Structure", phase_type)
    await assert_start(
        "CC leaves OP",
        {
            "PR": (pr, State(None, "2027-11-01", "2027-11-02", True)),
            "CC": (cc, State(op, "2027-11-08", "2027-11-10", True)),
            "OP": (op, State(None, "2027-11-08", "2027-11-10", False)),
            "NP5": (np5, State(None, None, None, True)),
        },
    )
    since = len(agent.calls)
    shown = detail(await agent("get_work_package", work_package_id=cc))
    assert (shown.parent, shown.manual) == (op, True), shown
    # The new parent: top-level, no relations, no child, scheduled manually.
    new = detail(await agent("get_work_package", work_package_id=np5))
    assert (new.parent, new.manual, new.start) == (None, True, None), new
    assert (
        relations(await agent("list_work_package_relations", work_package_id=np5)) == []
    )
    # The old parent keeps no child: a leaf, placed by its predecessors (its
    # own: it is top-level).
    old = detail(await agent("get_work_package", work_package_id=op))
    assert (old.parent, old.manual, old.start, old.due) == (
        None,
        False,
        "2027-11-08",
        "2027-11-10",
    ), old
    assert [
        child.id
        for child in listed(
            await agent("list_work_package_children", work_package_id=op, page_size=100)
        )
    ] == [cc]
    own = relations(await agent("list_work_package_relations", work_package_id=op))
    assert predecessors(own, op) == {pr}
    # Nothing follows OP, and NP5 has no relation: the walk goes no further.
    assert not [r for r in own if r.type == "follows" and r.to_id == op], own
    assert await due(pr) == "2027-11-02"
    # So OP moves earlier, to 11-03..11-05, its 3 working days kept.
    assert agent.writes(since) == []
    answer = await agent("update_work_package", work_package_id=cc, parent_id=np5)
    assert {op, np5} <= rescheduled(answer), answer
    assert await stored(cc) == State(np5, "2027-11-08", "2027-11-10", True)
    assert await stored(op) == State(None, "2027-11-03", "2027-11-05", False)
    assert await stored(np5) == State(None, "2027-11-08", "2027-11-10", False)

    # CH, after CP, joins NP, under GP; NP follows NPX, which finishes after
    # CP. CS follows CH, NS follows NP, GS follows GP.
    cp = await create(
        "CP Choose the supplier", start_date="2027-11-15", due_date="2027-11-16"
    )
    npx = await create(
        "NPX Approve the budget", start_date="2027-11-15", due_date="2027-11-19"
    )
    ch = await create(
        "CH Order the furniture",
        start_date="2027-11-17",
        due_date="2027-11-19",
        description="After: CP.",
    )
    await follows(ch, cp)
    cs = await create(
        "CS Install the furniture",
        start_date="2027-11-22",
        due_date="2027-11-23",
        description="After: CH.",
    )
    await follows(cs, ch)
    gp = await create("GP Fit-out", phase_type)
    np_ = await create("NP Office", phase_type, parent_id=gp, description="After: NPX.")
    npc = await create(
        "NPC Paint the walls",
        parent_id=np_,
        start_date="2027-11-22",
        due_date="2027-11-23",
    )
    await follows(np_, npx)
    ns = await create(
        "NS Move in",
        start_date="2027-11-24",
        due_date="2027-11-24",
        description="After: NP.",
    )
    await follows(ns, np_)
    gs = await create(
        "GS Hand over the keys",
        start_date="2027-11-24",
        due_date="2027-11-25",
        description="After: GP.",
    )
    await follows(gs, gp)
    await assert_start(
        "CH joins NP",
        {
            "CH": (ch, State(None, "2027-11-17", "2027-11-19", False)),
            "CS": (cs, State(None, "2027-11-22", "2027-11-23", False)),
            "NPC": (npc, State(np_, "2027-11-22", "2027-11-23", True)),
            "NP": (np_, State(gp, "2027-11-22", "2027-11-23", False)),
            "GP": (gp, State(None, "2027-11-22", "2027-11-23", False)),
            "NS": (ns, State(None, "2027-11-24", "2027-11-24", False)),
            "GS": (gs, State(None, "2027-11-24", "2027-11-25", False)),
        },
    )
    since = len(agent.calls)
    shown = detail(await agent("get_work_package", work_package_id=ch))
    assert (shown.parent, shown.manual) == (None, False), shown
    new = detail(await agent("get_work_package", work_package_id=np_))
    assert (new.parent, new.manual) == (gp, False), new
    # From the new parent, walk as in "Move a date in a chain": its
    # relations and those of each parent above it scheduled automatically
    # (its predecessors and successors), and the successors of each.
    from_parent = await walk(agent, np_, new)
    assert from_parent.reached == {gp: False, ns: False, gs: False}, from_parent.reached
    assert predecessors(from_parent.answers[np_], np_) == {npx}
    assert predecessors(from_parent.answers[gp], gp) == set()
    assert from_parent.held == {ns: {np_}, gs: {gp}}, from_parent.held
    # The child's own predecessors, and the dates of all of them: NPX
    # finishes last, so CH moves to 11-22..11-24, its 3 days kept.
    assert predecessors(
        relations(await agent("list_work_package_relations", work_package_id=ch)), ch
    ) == {cp}
    assert (await due(cp), await due(npx)) == ("2027-11-16", "2027-11-19")
    # NP's new span, with CH: its children and CH at its new dates; GP spans NP.
    kids = listed(
        await agent("list_work_package_children", work_package_id=np_, page_size=100)
    )
    assert [kid.id for kid in kids] == [npc]
    days = [d for kid in kids for d in (kid.start, kid.due) if d]
    days += ["2027-11-22", "2027-11-24"]
    assert (min(days), max(days)) == ("2027-11-22", "2027-11-24")
    # From the child, walk on: its successor.
    from_child = await walk(agent, ch, shown)
    assert from_child.reached == {cs: False}, from_child.reached
    assert from_child.held == {cs: {ch}}, from_child.held
    assert agent.writes(since) == []
    answer = await agent("update_work_package", work_package_id=ch, parent_id=np_)
    assert {cs, np_, ns, gp, gs} <= rescheduled(answer), answer
    assert await stored(ch) == State(np_, "2027-11-22", "2027-11-24", False)
    assert await stored(cs) == State(None, "2027-11-25", "2027-11-26", False)
    assert await stored(np_) == State(gp, "2027-11-22", "2027-11-24", False)
    assert await stored(ns) == State(None, "2027-11-25", "2027-11-25", False)
    assert await stored(gp) == State(None, "2027-11-22", "2027-11-24", False)
    assert await stored(gs) == State(None, "2027-11-25", "2027-11-26", False)
    assert await stored(npc) == State(np_, "2027-11-22", "2027-11-23", True)

    # MP follows MPX and is pinned after the relation. DL has no dates; CH2
    # follows CP2, which finishes before MPX.
    mpx = await create(
        "MPX Get the permit", start_date="2027-12-06", due_date="2027-12-08"
    )
    mp = await create(
        "MP Build the shed",
        start_date="2027-12-09",
        due_date="2027-12-10",
        description="After: MPX.",
    )
    await follows(mp, mpx)
    await agent(
        "update_work_package",
        work_package_id=mp,
        schedule_manually=True,
        start_date="2027-12-09",
        due_date="2027-12-10",
    )
    dl = await create("DL Buy the paint")
    cp2 = await create(
        "CP2 Measure the shed", start_date="2027-12-01", due_date="2027-12-02"
    )
    ch2 = await create(
        "CH2 Order the boards",
        start_date="2027-12-03",
        due_date="2027-12-06",
        description="After: CP2.",
    )
    await follows(ch2, cp2)
    await assert_start(
        "DL and CH2 join MP",
        {
            "MP": (mp, State(None, "2027-12-09", "2027-12-10", True)),
            "DL": (dl, State(None, None, None, True)),
            "CH2": (ch2, State(None, "2027-12-03", "2027-12-06", False)),
        },
    )
    since = len(agent.calls)
    new = detail(await agent("get_work_package", work_package_id=mp))
    assert (new.parent, new.manual) == (None, True), new
    # MP's relations count whatever its mode: it follows MPX.
    own = relations(await agent("list_work_package_relations", work_package_id=mp))
    assert predecessors(own, mp) == {mpx}
    assert await due(mpx) == "2027-12-08"
    shown = detail(await agent("get_work_package", work_package_id=dl))
    assert (shown.start, shown.due, shown.manual) == (None, None, True), shown
    # So DL gets a start date, 12-09, and no due date: it never had a
    # duration. MP, scheduled manually, keeps its dates.
    assert agent.writes(since) == []
    await agent("update_work_package", work_package_id=dl, parent_id=mp)
    assert await stored(dl) == State(mp, "2027-12-09", None, True)
    assert await stored(mp) == State(None, "2027-12-09", "2027-12-10", True)

    since = len(agent.calls)
    shown = detail(await agent("get_work_package", work_package_id=ch2))
    assert (shown.manual, shown.start, shown.due) == (False, "2027-12-03", "2027-12-06")
    # CH2 is scheduled automatically and has a predecessor of its own, CP2.
    # Setting the parent first starts it after MP's predecessor, MPX
    # (12-09..12-10). The rescheduling that follows stops at MP, scheduled
    # manually, and places CH2 after CP2 alone, with its 2-day duration:
    # 12-03..12-06. Without a predecessor of its own, CH2 would switch to
    # manual on 12-09..12-10.
    assert predecessors(
        relations(await agent("list_work_package_relations", work_package_id=ch2)), ch2
    ) == {cp2}
    assert await due(cp2) == "2027-12-02"
    assert agent.writes(since) == []
    await agent("update_work_package", work_package_id=ch2, parent_id=mp)
    assert await stored(ch2) == State(mp, "2027-12-03", "2027-12-06", False)
    assert await stored(mp) == State(None, "2027-12-09", "2027-12-10", True)


@skill_section(
    "Load a plan",
    "Mistakes to avoid",
    "Change work > Unpin",
    "Change work > Move a date in a chain",
    "Verify (reads)",
)
async def test_pin_after_the_relations(agent, project):
    """SKILL.md, "Load a plan" step 4.4 and "Mistakes to avoid" (fixed dates
    drifting): a pin made before the first relation is lost, one made after
    holds, also when the chain moves; "Change work", "Unpin": the milestone
    then follows its predecessors again.

    A predecessor switches a manually scheduled successor to automatic only
    when it is the successor's first (Relations::Concerns::Rescheduling,
    15-18): a second one leaves the pin alone, which the re-check after the
    relation change ("Verify (reads)") shows."""
    task, milestone = project.types["task"], project.types["milestone"]

    async def create(subject: str, type_id: int, **dates: str) -> int:
        return new_id(
            await agent(
                "create_work_package",
                project_id=project.id,
                subject=subject,
                type_id=type_id,
                **dates,
            )
        )

    p = await create("P", task, start_date="2027-04-05", due_date="2027-04-09")
    q = await create("Q", task, start_date="2027-04-05", due_date="2027-04-07")
    m = await create("M", milestone, due_date="2027-04-30")

    # Pinned first, related after: the relation switches M to automatic and
    # moves it to the working day after P.
    await agent(
        "update_work_package",
        work_package_id=m,
        schedule_manually=True,
        start_date="2027-04-30",
        due_date="2027-04-30",
    )
    answer = await agent(
        "create_work_package_relation", from_id=m, to_id=p, type="follows"
    )
    assert m in rescheduled(answer), answer
    assert await stored(m) == State(None, "2027-04-12", "2027-04-12", False)

    # Pinned after the relation: held.
    await agent(
        "update_work_package",
        work_package_id=m,
        schedule_manually=True,
        start_date="2027-04-30",
        due_date="2027-04-30",
    )
    assert await stored(m) == State(None, "2027-04-30", "2027-04-30", True)

    # Another relation: re-check the pin. A second predecessor keeps it.
    await agent("create_work_package_relation", from_id=m, to_id=q, type="follows")
    shown = detail(await agent("get_work_package", work_package_id=m))
    assert (shown.start, shown.manual) == ("2027-04-30", True), shown
    assert await stored(m) == State(None, "2027-04-30", "2027-04-30", True)

    # Moving a predecessor leaves the pinned milestone where it is.
    answer = await agent(
        "update_work_package",
        work_package_id=p,
        start_date="2027-04-12",
        due_date="2027-04-16",
    )
    assert m not in rescheduled(answer), answer
    assert await stored(m) == State(None, "2027-04-30", "2027-04-30", True)

    # Unpin: M follows its predecessors again, to the day after the later one.
    answer = await agent(
        "update_work_package", work_package_id=m, schedule_manually=False
    )
    assert "was not applied" not in answer, answer
    assert await stored(m) == State(None, "2027-04-19", "2027-04-19", False)
    shown = detail(await agent("get_work_package", work_package_id=m))
    assert (shown.start, shown.manual) == ("2027-04-19", False), shown


@skill_section(
    "Load a plan",
    "Change work > Add a task to a phase that has dates",
    "Change work > Unpin",
    "Delete",
)
async def test_dates_children_and_predecessors(agent, project):
    """SKILL.md, "Load a plan" step 4.2 and "Durations", "Change work" and
    "Delete" ("A relation"):

    - in a phase, a child created without dates before the dated ones stays
      without dates; after them, it takes the phase's dates;
    - a successor without dates gets a start date but no due date;
    - deleting a work package's last predecessor relation switches it back
      to manual scheduling with the dates it has; unpinning it then is not
      applied, and the answer says so."""
    task, phase_type = project.types["task"], project.types["phase"]

    async def create(subject: str, type_id: int = task, **fields: Any) -> int:
        return new_id(
            await agent(
                "create_work_package",
                project_id=project.id,
                subject=subject,
                type_id=type_id,
                **fields,
            )
        )

    phase = await create("X", phase_type)
    early = await create("X1 dateless first", parent_id=phase)
    dated = await create(
        "X2 dated", parent_id=phase, start_date="2027-04-05", due_date="2027-04-09"
    )
    late = await create("X3 dateless after", parent_id=phase)
    assert await stored(early) == State(phase, None, None, True)
    assert await stored(dated) == State(phase, "2027-04-05", "2027-04-09", True)
    assert await stored(phase) == State(None, "2027-04-05", "2027-04-09", False)
    # The phase's dates, now: list it in the change set or ask for its dates.
    late_state = await stored(late)
    assert (late_state.start, late_state.due) == ("2027-04-05", "2027-04-09")

    # A successor without dates: a start date, no due date, automatic.
    p = await create("P", start_date="2027-04-12", due_date="2027-04-16")
    s = await create("S")
    relation = new_id(
        await agent("create_work_package_relation", from_id=s, to_id=p, type="follows")
    )
    assert await stored(s) == State(None, "2027-04-19", None, False)

    # Deleting its last predecessor: manual again, with the dates it has.
    listed_relations = relations(
        await agent("list_work_package_relations", work_package_id=s)
    )
    assert [(r.id, r.from_id, r.to_id) for r in listed_relations] == [(relation, s, p)]
    answer = await agent("delete_work_package_relation", relation_id=relation)
    assert s in rescheduled(answer), answer
    assert await stored(s) == State(None, "2027-04-19", None, True)

    # Unpinning a work package without predecessors or children is not applied.
    answer = await agent(
        "update_work_package", work_package_id=s, schedule_manually=False
    )
    assert "schedule_manually=false was not applied" in answer, answer
    assert (await stored(s)).manual is True


@skill_section("Dependencies and scheduling", "Verify (reads)", "Change work")
async def test_dependency_chain_with_lag(agent, project):
    """references/requests.md, "Dependencies and scheduling": the login
    feature's chain, each task with a duration, the two after the mockup with
    a lag of 1 working day. OpenProject schedules it; the dates are read
    back ("Verify (reads)"). A longer lag ("Change work":
    update_work_package_relation) moves the chain on."""
    task = project.types["task"]
    # Subject -> working days; all start on Monday 2027-05-03 until related.
    durations = {
        "Design UI mockup": ("2027-05-03", "2027-05-05"),
        "Implement frontend": ("2027-05-03", "2027-05-07"),
        "Create API endpoints": ("2027-05-03", "2027-05-05"),
        "Integrate frontend and backend": ("2027-05-03", "2027-05-04"),
        "Write tests": ("2027-05-03", "2027-05-04"),
        "Deploy to staging": ("2027-05-03", "2027-05-03"),
    }
    ids = {}
    for subject, (start, due) in durations.items():
        ids[subject] = new_id(
            await agent(
                "create_work_package",
                project_id=project.id,
                subject=subject,
                type_id=task,
                start_date=start,
                due_date=due,
            )
        )
    chain = (
        ("Implement frontend", "Design UI mockup", 1),
        ("Create API endpoints", "Design UI mockup", 1),
        ("Integrate frontend and backend", "Implement frontend", None),
        ("Integrate frontend and backend", "Create API endpoints", None),
        ("Write tests", "Integrate frontend and backend", None),
        ("Deploy to staging", "Write tests", None),
    )
    relation_ids = {}
    for later, earlier, lag in chain:
        arguments: dict[str, Any] = {
            "from_id": ids[later],
            "to_id": ids[earlier],
            "type": "follows",
        }
        if lag is not None:
            arguments["lag"] = lag
        relation_ids[later, earlier] = new_id(
            await agent("create_work_package_relation", **arguments)
        )

    async def dates() -> dict[str, tuple[str | None, str | None]]:
        found = {}
        for subject, wp_id in ids.items():
            shown = detail(await agent("get_work_package", work_package_id=wp_id))
            found[subject] = (shown.start, shown.due)
            state = await stored(wp_id)
            assert (state.start, state.due) == found[subject], subject
        return found

    # Mockup Mon-Wed; one working day of lag (Thu); frontend 5 days from Fri,
    # API 3 days; integration after the later of the two.
    assert await dates() == {
        "Design UI mockup": ("2027-05-03", "2027-05-05"),
        "Implement frontend": ("2027-05-07", "2027-05-13"),
        "Create API endpoints": ("2027-05-07", "2027-05-11"),
        "Integrate frontend and backend": ("2027-05-14", "2027-05-17"),
        "Write tests": ("2027-05-18", "2027-05-19"),
        "Deploy to staging": ("2027-05-20", "2027-05-20"),
    }
    frontend = relations(
        await agent(
            "list_work_package_relations", work_package_id=ids["Implement frontend"]
        )
    )
    assert {r.lag for r in frontend if r.to_id == ids["Design UI mockup"]} == {1}

    # Two days of lag before the frontend: it and everything after it move a day.
    answer = await agent(
        "update_work_package_relation",
        relation_id=relation_ids["Implement frontend", "Design UI mockup"],
        lag=2,
    )
    moved = rescheduled(answer)
    assert {
        ids[s]
        for s in (
            "Implement frontend",
            "Integrate frontend and backend",
            "Write tests",
            "Deploy to staging",
        )
    } <= moved, answer
    assert await dates() == {
        "Design UI mockup": ("2027-05-03", "2027-05-05"),
        "Implement frontend": ("2027-05-10", "2027-05-14"),
        "Create API endpoints": ("2027-05-07", "2027-05-11"),
        "Integrate frontend and backend": ("2027-05-17", "2027-05-18"),
        "Write tests": ("2027-05-19", "2027-05-20"),
        "Deploy to staging": ("2027-05-21", "2027-05-21"),
    }


@skill_section("Status and reports")
async def test_status_report_reads(agent, project, op_tool):
    """SKILL.md, "Status and reports": the reads it names, and nothing else,
    give what the status table needs. With A1 closed: A2 and B1 are the next
    actionable work, B2 is blocked by A2, B3 by B2 and MS1 by B3, B1 has no
    due date, and MS1 is on 2027-03-26, scheduled manually."""
    ids = (await load_plan(agent, project)).ids
    code_of = {wp_id: code for code, wp_id in ids.items()}
    closed = named_ids(await op_tool("list_statuses"))[CLOSED]
    # The user closed A1: not part of the recipe.
    await op_tool("update_work_package", work_package_id=ids["A1"], status_id=closed)
    before = {wp_id: (await stored_raw(wp_id))["lockVersion"] for wp_id in ids.values()}

    since = len(agent.calls)
    everything = {
        e.id: e
        for e in listed(
            await agent(
                "list_work_packages",
                project_id=project.id,
                active_only=False,
                page_size=100,
            )
        )
    }
    phase_type = next(e.type for e in everything.values() if e.id == ids["A"])
    phases = [e for e in everything.values() if e.type == phase_type]
    table: dict[str, list[tuple[str, str, str | None, str | None, list[str]]]] = {}
    blocked_by: dict[int, list[int]] = {}
    for wp_id in everything:
        rels = relations(
            await agent("list_work_package_relations", work_package_id=wp_id)
        )
        blocked_by[wp_id] = [
            r.to_id
            for r in rels
            if r.type == "follows"
            and r.from_id == wp_id
            and not everything[r.to_id].closed
        ]
    in_phase = set()
    for phase in phases:
        children = listed(
            await agent(
                "list_work_packages",
                project_id=project.id,
                parent_id=phase.id,
                active_only=False,
                page_size=100,
            )
        )
        in_phase |= {c.id for c in children}
        table[phase.subject] = [
            (
                c.subject,
                c.status,
                c.start,
                c.due,
                [code_of[b] for b in blocked_by[c.id]],
            )
            for c in children
        ]
    milestones = {
        code_of[e.id]: detail(await agent("get_work_package", work_package_id=e.id))
        for e in everything.values()
        if e.type == "Milestone"
    }
    assert agent.writes(since) == [], agent.writes(since)
    assert {
        wp_id: (await stored_raw(wp_id))["lockVersion"] for wp_id in ids.values()
    } == before

    leaves = [e for e in everything.values() if e.type != phase_type]
    actionable = {
        code_of[e.id] for e in leaves if not e.closed and not blocked_by[e.id]
    }
    no_due = {code_of[e.id] for e in leaves if not e.closed and e.due is None}
    assert actionable == {"A2", "B1"}
    assert no_due == {"B1"}
    assert {
        code_of[w]: [code_of[b] for b in bs] for w, bs in blocked_by.items() if bs
    } == {
        "B2": ["A2"],
        "B3": ["B2"],
        "MS1": ["B3"],
    }
    new = "New"  # the default status OpenProject seeds
    assert {phase: sorted(rows) for phase, rows in table.items()} == {
        "A Design": [
            ("A1 Gather requirements", CLOSED, "2027-03-01", "2027-03-03", []),
            ("A2 Design pages", new, "2027-03-04", "2027-03-08", []),
        ],
        "B Build": [
            ("B1 Write test plan", new, None, None, []),
            ("B2 Build pages", new, "2027-03-09", "2027-03-15", ["A2"]),
            ("B3 Test pages", new, "2027-03-16", "2027-03-18", ["B2"]),
        ],
    }
    assert {code: (m.start, m.manual) for code, m in milestones.items()} == {
        "MS1": ("2027-03-26", True)
    }
    assert set(everything) - in_phase == {ids["A"], ids["B"], ids["MS1"]}


async def _activity(wp_id: int) -> int | None:
    """A time entry activity OpenProject allows on this work package."""
    form = await get_client()._request(
        "POST",
        "/time_entries/form",
        {"_links": {"workPackage": {"href": f"/api/v3/work_packages/{wp_id}"}}},
    )
    schema = (form.get("_embedded") or {}).get("schema") or {}
    allowed = ((schema.get("activity") or {}).get("_embedded") or {}).get(
        "allowedValues"
    ) or []
    return allowed[0]["id"] if allowed else None


@skill_section("Delete", "Delete > A work package", "Delete > A project", "Change work")
async def test_delete_a_subtree_then_the_project(
    agent, project, openproject_instance, op_tool
):
    """SKILL.md, "Delete": before deleting phase B, walk its tree, list the
    relations and the logged time of everything that goes, and read the
    surviving items at the other end of those relations for descriptions
    that name what goes and for their scheduling mode (MS1, scheduled
    manually, and A2, which loses only a successor, keep their dates), and
    B for its parent (none); delete B3's relation to B2, both inside B, then B,
    with the description edit of MS1, which named B3; then delete the project
    after listing its work packages (closed ones included), subprojects and
    logged time, and check it is gone with active_only=false, checking again
    while OpenProject finishes in the background. The description edit
    empties the field as in "Change work"."""
    ids = (await load_plan(agent, project)).ids
    code_of = {wp_id: code for code, wp_id in ids.items()}
    # The user logged time on B2: not part of the recipe.
    activity = await _activity(ids["B2"])
    assert activity is not None, (
        "OpenProject offers no time-entry activity on B2, so the logged time "
        'that "Delete", "A work package" names goes unchecked'
    )
    entry = new_id(
        await op_tool(
            "create_time_entry",
            work_package_id=ids["B2"],
            hours=1.5,
            spent_on="2027-03-10",
            activity_id=activity,
        )
    )

    # What goes with B: its tree, the relations of each, the logged time.
    since = len(agent.calls)
    subtree: list[int] = []
    queue = [ids["B"]]
    while queue:
        wp_id = queue.pop(0)
        subtree.append(wp_id)
        children = listed(
            await agent(
                "list_work_package_children", work_package_id=wp_id, page_size=100
            )
        )
        queue += [c.id for c in children]
    going_relations: dict[int, Related] = {}
    logged = []
    for wp_id in subtree:
        for rel in relations(
            await agent("list_work_package_relations", work_package_id=wp_id)
        ):
            going_relations[rel.id] = rel
        text = await agent("list_time_entries", work_package_id=wp_id)
        logged += [
            int(m) for m in re.findall(r"^\*\*Time Entry #(\d+)\*\*", text, re.M)
        ]
    going = {code_of[w] for w in subtree}
    assert going == {"B", "B1", "B2", "B3"}
    assert {
        (r.type, code_of[r.from_id], code_of[r.to_id]) for r in going_relations.values()
    } == {
        ("follows", "B2", "A2"),
        ("follows", "B3", "B2"),
        ("follows", "MS1", "B3"),
    }
    assert logged == [entry]
    # The surviving ends of those relations, read for descriptions that name
    # what goes: MS1's ("After: B3."). The list tools show no descriptions.
    ends = sorted(
        {
            code_of[end]
            for r in going_relations.values()
            for end in (r.from_id, r.to_id)
            if end not in subtree
        }
    )
    assert ends == ["A2", "MS1"]
    to_edit = []
    survivors: dict[str, tuple[bool | None, str | None, str | None]] = {}
    for code in ends:
        shown = detail(await agent("get_work_package", work_package_id=ids[code]))
        survivors[code] = (shown.manual, shown.start, shown.due)
        if re.search(r"\bB\d?\b", shown.description):
            to_edit.append(code)
    assert to_edit == ["MS1"]
    # The same read shows the scheduling mode: MS1, scheduled manually, keeps
    # its date; A2, automatic, loses only a successor and keeps its dates.
    assert survivors == {
        "A2": (False, "2027-03-04", "2027-03-08"),
        "MS1": (True, "2027-03-26", "2027-03-26"),
    }
    # B, read for its parent, is top-level: no parent's dates change.
    assert (
        detail(await agent("get_work_package", work_package_id=ids["B"])).parent is None
    )
    # A follows relation inside the subtree goes first: OpenProject before 16
    # fails the delete otherwise (the module docstring).
    inside = [
        r
        for r in going_relations.values()
        if r.type == "follows" and {r.from_id, r.to_id} <= set(subtree)
    ]
    assert [(code_of[r.from_id], code_of[r.to_id]) for r in inside] == [("B3", "B2")]
    assert agent.writes(since) == []

    for rel in inside:
        await agent("delete_work_package_relation", relation_id=rel.id)
    answer = await agent("delete_work_package", work_package_id=ids["B"])
    for code in to_edit:
        item = BY_CODE[code]
        rest = replace(item, after=tuple(e for e in item.after if e not in going))
        if rest.description():
            await agent(
                "update_work_package",
                work_package_id=ids[code],
                description=rest.description(),
            )
        else:
            await agent(
                "update_work_package", work_package_id=ids[code], clear=["description"]
            )
    assert agent.writes(since) == [
        ("delete_work_package_relation", {"relation_id": inside[0].id}),
        ("delete_work_package", {"work_package_id": ids["B"]}),
        (
            "update_work_package",
            {"work_package_id": ids["MS1"], "clear": ["description"]},
        ),
    ]
    assert "Deleted with it:\n" in answer, answer
    for code in ("B1", "B2", "B3"):
        assert f"#{ids[code]} {BY_CODE[code].subject}" in answer, answer
    assert f"#{ids['MS1']} {BY_CODE['MS1'].subject} lost a predecessor" in answer, (
        answer
    )
    assert "logged time: 1 time entry, 1.5 h in total" in answer, answer

    # What OpenProject holds now.
    for code in ("B", "B1", "B2", "B3"):
        assert await gone(f"/work_packages/{ids[code]}"), code
    assert await gone(f"/time_entries/{entry}")
    assert await gone(f"/relations/{inside[0].id}")
    kept = {ids[c] for c in ("A", "A1", "A2", "MS1")}
    assert await stored_ids(project.id) == kept
    assert await stored_relations(kept) == {("follows", ids["A2"], ids["A1"])}
    assert await stored(ids["MS1"]) == State(None, "2027-03-26", "2027-03-26", True)
    assert await stored(ids["A2"]) == State(ids["A"], "2027-03-04", "2027-03-08", False)
    for wp_id in kept:
        raw = ((await stored_raw(wp_id)).get("description") or {}).get("raw", "")
        assert not re.search(r"\bB\d?\b", raw), raw

    # Delete the project: list what goes first.
    since = len(agent.calls)
    work = listed(
        await agent(
            "list_work_packages",
            project_id=project.id,
            active_only=False,
            page_size=100,
        )
    )
    assert {e.id for e in work} == kept
    subprojects = await agent("list_projects", parent_id=project.id, active_only=False)
    assert subprojects == "No projects found.", subprojects
    # The project's logged time in one call (#258), not per work package.
    assert (
        await agent("list_time_entries", project_id=project.id)
        == "No time entries found."
    )
    assert agent.writes(since) == []
    await agent("delete_project", project_id=project.id)
    deadline = time.monotonic() + 300
    while project.identifier in await agent(
        "list_projects", name_contains=project.identifier, active_only=False
    ):
        assert time.monotonic() < deadline, "the project is still there after 300 s"
        await asyncio.sleep(3)  # check again shortly; don't delete again
    assert [t for t, _ in agent.calls].count("delete_project") == 1
    assert await gone(f"/projects/{project.id}")
    for wp_id in kept:
        assert await gone(f"/work_packages/{wp_id}"), wp_id
    with contextlib.suppress(Exception):
        openproject_instance.wait_until_deleted(project.id, 60)
