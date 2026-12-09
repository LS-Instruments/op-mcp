"""Rescheduling side effects (openproject_mcp/services/rescheduling.py, #176). Network-free.

A fake OpenProject holds work packages and relations, answers the three
queries the module makes (work packages by ``id``, by ``parent``, relations
``involved``), and is changed between ``watch`` and ``outcome`` the way
OpenProject would reschedule.
"""

import datetime
import json
from urllib.parse import unquote

import pytest
from fixtures import hal

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.presentation.rescheduling import rescheduled
from openproject_mcp.results.rescheduling import ScheduleChange
from openproject_mcp.services import relations as relation_queries
from openproject_mcp.services import rescheduling
from openproject_mcp.services.rescheduling import ScheduleState, schedule_changes


def _wp(wp_id, subject, start=None, due=None, parent=None, manual=False, date=None):
    wp = {
        "id": wp_id,
        "subject": subject,
        "startDate": start,
        "dueDate": due,
        "scheduleManually": manual,
        "_links": {
            "parent": {"href": f"/api/v3/work_packages/{parent}" if parent else None}
        },
    }
    if date is not None:
        wp["date"] = date
    return wp


def _rel(rel_id, from_id, kind, to_id):
    return {
        "id": rel_id,
        "type": kind,
        "_links": {
            "from": {"href": f"/api/v3/work_packages/{from_id}", "title": "x"},
            "to": {"href": f"/api/v3/work_packages/{to_id}", "title": "y"},
        },
    }


class FakeOpenProject:
    """Work packages and relations, queried like OpenProject 17.9 does."""

    def __init__(self, work_packages, relations=()):
        self.wps = {wp["id"]: wp for wp in work_packages}
        self.relations = list(relations)
        self.requests = []
        self.fail = None

    def _filters(self, filters):
        out = {}
        for f in json.loads(unquote(filters)):
            ((name, spec),) = f.items()
            out[name] = [int(v) for v in spec["values"] if v.isdigit()]
        return out

    async def get_work_packages(self, filters=None, offset=None, page_size=None):
        self.requests.append(("work_packages", filters))
        if self.fail:
            raise self.fail
        f = self._filters(filters)
        if "id" in f:
            if any(i not in self.wps for i in f["id"]):
                raise OpenProjectAPIError(400, "Id filter has invalid values.")
            found = [self.wps[i] for i in f["id"]]
        else:
            found = [
                wp
                for wp in self.wps.values()
                if rescheduling._parent_id(wp) in f["parent"]
            ]
        size = page_size or 20
        page = offset or 1
        window = found[(page - 1) * size : page * size]
        return {"total": len(found), "_embedded": {"elements": window}}

    async def get_work_package(self, wp_id):
        self.requests.append(("work_package", wp_id))
        if wp_id not in self.wps:
            raise OpenProjectAPIError(404, "not found")
        return self.wps[wp_id]

    async def list_work_package_relations(self, filters):
        self.requests.append(("relations", filters))
        involved = set(self._filters(filters)["involved"])
        found = [
            r
            for r in self.relations
            if {relation_queries.end(r, "from")[0], relation_queries.end(r, "to")[0]}
            & involved
        ]
        return {"_embedded": {"elements": found}}

    async def get_work_package_relation(self, relation_id):
        for rel in self.relations:
            if rel["id"] == relation_id:
                return rel
        raise OpenProjectAPIError(404, "not found")

    def move(self, wp_id, **changes):
        self.wps[wp_id] = dict(self.wps[wp_id], **changes)


def chain():
    """A -> B -> C (follows), C's parent P, P's other child D, B's child K,
    and an unrelated X that only relates to A."""
    return FakeOpenProject(
        [
            _wp(1, "A", "2027-01-04", "2027-01-08", manual=True),
            _wp(2, "B", "2027-01-11", "2027-01-13"),
            _wp(3, "C", "2027-01-14", "2027-01-20", parent=5),
            _wp(4, "K", "2027-01-11", "2027-01-12", parent=2),
            _wp(5, "P", "2027-01-14", "2027-01-25"),
            _wp(6, "D", "2027-01-21", "2027-01-25", parent=5),
            _wp(7, "X", "2026-12-01", "2026-12-02"),
            _wp(8, "M", parent=None, date="2027-01-21"),
        ],
        [
            _rel(10, 2, "follows", 1),
            _rel(11, 2, "precedes", 3),  # C follows B, in the other form
            _rel(12, 1, "relates", 7),
            _rel(13, 8, "follows", 3),
        ],
    )


async def test_watch_follows_successors_hierarchy_but_not_siblings():
    op = chain()
    watched = await rescheduling.watch(op, [1])
    assert watched.error is None and watched.complete
    # A, its successors B and C (and C's successor M), B's child K, C's
    # parent P. Not P's other child D, nor X (only "relates").
    assert set(watched.before) == {1, 2, 3, 4, 5, 8}


async def test_watch_from_a_new_parent_goes_up_not_down():
    op = chain()
    watched = await rescheduling.watch(op, [], new_parents=[5])
    assert set(watched.before) == {5}


async def _report(op, watched, exclude=()):
    """The rescheduling report's text, as the writes print it."""
    return rescheduled(await rescheduling.outcome(op, watched, exclude))


async def test_report_lists_what_changed_with_before_and_after():
    op = chain()
    watched = await rescheduling.watch(op, [1])
    op.move(1, startDate="2027-02-01", dueDate="2027-02-05")
    op.move(2, startDate="2027-02-08", dueDate="2027-02-10")
    op.move(3, startDate="2027-02-11", dueDate="2027-02-17", scheduleManually=True)
    op.move(8, date="2027-02-18")

    text = await _report(op, watched, exclude=[1])

    assert text == (
        "\n🔁 OpenProject also changed the schedule of 3 work packages (of 5 "
        "related work packages checked):\n"
        "  - #2 B: start_date 2027-01-11 → 2027-02-08, due_date 2027-01-13 → "
        "2027-02-10\n"
        "  - #3 C: start_date 2027-01-14 → 2027-02-11, due_date 2027-01-20 → "
        "2027-02-17, schedule_manually false → true\n"
        "  - #8 M: date 2027-01-21 → 2027-02-18\n"
    )


async def test_report_skips_deleted_work_packages():
    op = chain()
    watched = await rescheduling.watch(op, [2])
    del op.wps[2], op.wps[4]  # B deleted with its child K
    op.move(3, scheduleManually=True)

    text = await _report(op, watched, exclude=[2])

    assert "  - #3 C: schedule_manually false → true\n" in text
    assert "#4" not in text
    # The id filter was rejected for the missing ones: read one by one.
    assert ("work_package", 4) in op.requests


async def test_report_nothing_changed():
    op = chain()
    watched = await rescheduling.watch(op, [1])
    text = await _report(op, watched, exclude=[1])
    assert text == (
        "\nNo other work package's schedule changed (5 related work packages checked).\n"
    )


async def test_report_nothing_related():
    op = chain()
    watched = await rescheduling.watch(op, [7])
    assert set(watched.before) == {7}
    text = await _report(op, watched, exclude=[7])
    assert "none depend on it" in text


async def test_report_without_watch_is_empty():
    assert await _report(chain(), None) == ""


async def test_limit_on_work_packages_is_reported(monkeypatch):
    monkeypatch.setattr(rescheduling, "MAX_WORK_PACKAGES", 3)
    op = chain()
    watched = await rescheduling.watch(op, [1])
    assert not watched.complete
    assert len(watched.before) <= 3
    result = await rescheduling.outcome(op, watched)
    assert result is not None and result.complete is False
    assert "stopped at its limit" in rescheduled(result)


async def test_limit_on_rounds_is_reported(monkeypatch):
    monkeypatch.setattr(rescheduling, "MAX_ROUNDS", 1)
    op = chain()
    watched = await rescheduling.watch(op, [1])
    assert not watched.complete
    op.move(2, startDate="2027-03-01")
    result = await rescheduling.outcome(op, watched)
    assert result is not None and result.complete is False
    text = rescheduled(result)
    assert "  - #2 B: start_date 2027-01-11 → 2027-03-01\n" in text
    assert "steps along the dependencies" in text


async def test_children_are_paged_and_capped(monkeypatch):
    monkeypatch.setattr(rescheduling, "PAGE_SIZE", 2)
    kids = [_wp(100 + i, f"kid {i}", parent=1) for i in range(5)]
    op = FakeOpenProject([_wp(1, "parent"), *kids])
    found, complete = await rescheduling.children(op, [1], limit=10)
    assert complete and [k["id"] for k in found] == [100, 101, 102, 103, 104]
    found, complete = await rescheduling.children(op, [1], limit=3)
    assert not complete and len(found) == 3
    found, complete = await rescheduling.children(op, [1], limit=5)
    assert complete and len(found) == 5


async def test_children_when_the_server_sends_smaller_pages(monkeypatch):
    """The server caps pageSize at its maximum page size (a setting): count
    what came back, not what was asked for (#182 review)."""

    class Capped(FakeOpenProject):
        async def get_work_packages(self, filters=None, offset=None, page_size=None):
            return await super().get_work_packages(filters, offset, min(page_size, 2))

    kids = [_wp(100 + i, f"kid {i}", parent=1) for i in range(5)]
    op = Capped([_wp(1, "parent"), *kids])
    found, complete = await rescheduling.children(op, [1], limit=10)
    assert complete and [k["id"] for k in found] == [100, 101, 102, 103, 104]


async def test_a_round_reads_children_and_relations_at_once():
    """Within a round, the children and the relations are read concurrently:
    the children's request waits here until the relations' one has started."""
    import asyncio

    class Concurrent(FakeOpenProject):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.relations_started = asyncio.Event()

        async def get_work_packages(self, filters=None, offset=None, page_size=None):
            if '"parent"' in unquote(filters):
                await asyncio.wait_for(self.relations_started.wait(), 1)
            return await super().get_work_packages(filters, offset, page_size)

        async def list_work_package_relations(self, filters):
            self.relations_started.set()
            await asyncio.sleep(0)
            return await super().list_work_package_relations(filters)

    watched = await rescheduling.watch(
        Concurrent(chain().wps.values(), chain().relations), [1]
    )
    assert watched.error is None and {1, 2, 3} <= set(watched.before)


async def test_watch_update_does_not_read_the_work_package_again():
    op = chain()
    current = op.wps[7]
    watched = await rescheduling.watch_update(
        op, 7, {"startDate": "2027-01-01"}, current
    )
    assert watched is not None and set(watched.before) == {7}
    # Its children and relations only: X is neither fetched by ID nor alone.
    assert [kind for kind, _ in op.requests] == ["work_packages", "relations"]
    assert all(
        '"id"' not in unquote(f) for kind, f in op.requests if kind == "work_packages"
    )


async def test_a_failed_read_before_writing_is_a_warning():
    op = chain()
    op.fail = OpenProjectAPIError(500, "boom")
    watched = await rescheduling.watch(op, [1])
    assert watched.error == "boom"
    text = await _report(op, watched)
    assert text.startswith(
        "\n⚠️ Could not check whether OpenProject changed the schedule of "
        "other work packages (boom).\n"
    )


async def test_a_failed_read_after_writing_is_a_warning():
    op = chain()
    watched = await rescheduling.watch(op, [1])
    op.fail = RuntimeError("gone")
    assert "Could not check" in await _report(op, watched)


async def test_fetch_skips_hidden_and_raises_other_errors():
    class Hidden(FakeOpenProject):
        async def get_work_package(self, wp_id):
            raise OpenProjectAPIError(403 if wp_id == 9 else 500, "no")

    op = Hidden([_wp(1, "A")])
    with pytest.raises(OpenProjectAPIError):
        await rescheduling.fetch(op, [1, 2])  # 2: a 500 when read alone
    assert await rescheduling.fetch(Hidden([_wp(1, "A")]), [9]) == {}


async def test_watch_update_only_for_scheduling_fields():
    op = chain()
    assert await rescheduling.watch_update(op, 3, {"subject": "x"}) is None
    watched = await rescheduling.watch_update(op, 3, {"startDate": "2027-01-01"})
    assert watched is not None and {3, 5, 8} <= set(watched.before)
    watched = await rescheduling.watch_update(op, 4, {"parent_id": 7})
    assert watched is not None and {4, 2, 7} <= set(watched.before)
    watched = await rescheduling.watch_update(op, 4, {"parent_id": None})
    assert watched is not None and 7 not in watched.before


async def test_watch_relation_watches_the_successor():
    op = chain()
    follows = await rescheduling.watch_relation(op, "follows", 7, 6)
    precedes = await rescheduling.watch_relation(op, "precedes", 6, 7)
    assert follows is not None and set(follows.before) == {7}
    assert precedes is not None and set(precedes.before) == {7}
    assert await rescheduling.watch_relation(op, "blocks", 7, 6) is None


async def test_watch_existing_relation():
    op = chain()
    watched = await rescheduling.watch_existing_relation(op, 11)
    assert watched is not None and 3 in watched.before
    assert await rescheduling.watch_existing_relation(op, 12) is None
    missing = await rescheduling.watch_existing_relation(op, 99)
    assert missing is not None and missing.error == "not found"


async def test_watch_create_goes_up_from_the_parent():
    op = chain()
    assert await rescheduling.watch_create(op, None) is None
    assert op.requests == []  # no parent: nothing read
    # Under C: C, its parent P and C's successor M; not C's sibling D, nor
    # C's other children.
    watched = await rescheduling.watch_create(op, 3)
    assert watched is not None and set(watched.before) == {3, 5, 8}


def test_schedule_changes():
    before = ScheduleState("A", None, None, None, None)
    after = ScheduleState("A", "2027-01-01", None, None, True)
    assert schedule_changes(before, after) == [
        ScheduleChange(
            field="start_date", before=None, after=datetime.date(2027, 1, 1)
        ),
        ScheduleChange(field="schedule_manually", before=None, after=True),
    ]
    assert schedule_changes(after, after) == []


def test_successor_and_predecessor():
    assert relation_queries.successor(_rel(1, 2, "follows", 3)) == 2
    assert relation_queries.predecessor(_rel(1, 2, "follows", 3)) == 3
    assert relation_queries.successor(_rel(1, 2, "precedes", 3)) == 3
    assert relation_queries.predecessor(_rel(1, 2, "precedes", 3)) == 2
    assert relation_queries.successor(_rel(1, 2, "relates", 3)) is None
    assert relation_queries.predecessor(_rel(1, 2, "blocks", 3)) is None
    assert relation_queries.involving_any([1, 2]) == [
        {"involved": {"operator": "=", "values": ["1", "2"]}}
    ]


# --- the tools ----------------------------------------------------------------


class ToolFake(FakeOpenProject):
    """Also the write calls the tools make, applying OpenProject's rescheduling."""

    def __init__(self, *args, on_write=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.on_write = on_write or (lambda: None)

    def _relation(self, rel_id, from_id, kind, to_id, **fields):
        """A relation as OpenProject answers a write: both work packages
        linked and embedded, titled with their subjects."""
        ends = [(i, self.wps[i]["subject"]) for i in (from_id, to_id)]
        rel = hal.relation(rel_id, *ends, kind, embedded=True)
        return {**rel, **fields}

    # The answer names the work packages as they were when the relation was
    # written, before the rescheduling the fake applies next.
    async def create_work_package_relation(self, data):
        answer = self._relation(50, data["from_id"], data["type"], data["to_id"])
        self.on_write()
        return answer

    async def update_work_package_relation(self, relation_id, data):
        stored = await self.get_work_package_relation(relation_id)
        ends = [relation_queries.end(stored, side)[0] for side in ("from", "to")]
        answer = self._relation(
            relation_id, ends[0], stored["type"], ends[1], lag=data.get("lag")
        )
        self.on_write()
        return answer

    async def delete_work_package_relation(self, relation_id):
        self.on_write()
        return True

    async def create_work_package(self, data):
        new_id = max(self.wps) + 1
        self.wps[new_id] = _wp(
            new_id,
            data["subject"],
            data.get("startDate"),
            data.get("dueDate"),
            parent=data.get("parent_id"),
        )
        self.on_write()
        # Answered as OpenProject 15-18 answer a create (hal.answered).
        return hal.answered(self.wps[new_id])

    async def update_work_package(self, wp_id, data, current=None):
        self.on_write()
        return hal.answered(dict(self.wps[wp_id], id=wp_id))

    async def delete_work_package(self, wp_id):
        self.on_write()
        del self.wps[wp_id]
        return True


def _tool_fake(on_write):
    op = chain()
    fake = ToolFake(list(op.wps.values()), op.relations)
    fake.on_write = lambda: on_write(fake)
    return fake


async def test_relation_tools_report_rescheduling(tool_text):
    fake = _tool_fake(lambda op: op.move(7, startDate="2027-01-11"))
    created = await tool_text(
        "create_work_package_relation", fake, from_id=7, to_id=1, type="follows"
    )
    # The relation tools' report in full (#277 area 9): the work packages
    # checked, each change by its published field name.
    assert created.endswith(
        "\n\n🔁 OpenProject also changed the schedule of 1 work package "
        "(of 1 related work package checked):\n"
        "  - #7 X: start_date 2026-12-01 → 2027-01-11\n"
    )

    fake = _tool_fake(lambda op: op.move(2, scheduleManually=True))
    deleted = await tool_text("delete_work_package_relation", fake, relation_id=10)
    assert deleted.startswith("✅ Relation #10 deleted successfully\n\n🔁")
    assert "  - #2 B: schedule_manually false → true\n" in deleted

    fake = _tool_fake(lambda op: op.move(3, startDate="2027-01-15"))
    updated = await tool_text(
        "update_work_package_relation", fake, relation_id=11, lag=1
    )
    assert "  - #3 C: start_date 2027-01-14 → 2027-01-15\n" in updated

    fake = _tool_fake(lambda op: None)
    relates = await tool_text(
        "create_work_package_relation", fake, from_id=7, to_id=1, type="relates"
    )
    assert "🔁" not in relates and "schedule changed" not in relates


async def test_work_package_tools_report_rescheduling(tool_text):
    def move_chain(op):
        op.move(1, startDate="2027-02-01", dueDate="2027-02-05")
        op.move(2, startDate="2027-02-08", dueDate="2027-02-10")

    updated = await tool_text(
        "update_work_package",
        _tool_fake(move_chain),
        work_package_id=1,
        start_date="2027-02-01",
        due_date="2027-02-05",
    )
    assert updated.endswith(
        "\n🔁 OpenProject also changed the schedule of 1 work package (of 5 "
        "related work packages checked):\n"
        "  - #2 B: start_date 2027-01-11 → 2027-02-08, due_date 2027-01-13 → "
        "2027-02-10\n"
    )

    deleted = await tool_text(
        "delete_work_package",
        _tool_fake(lambda op: op.move(3, scheduleManually=True)),
        work_package_id=8,
    )
    assert "#8" not in deleted.split("\n", 1)[1]

    def lose_predecessor(op):
        op.move(3, scheduleManually=True)

    deleted = await tool_text(
        "delete_work_package",
        _tool_fake(lose_predecessor),
        work_package_id=2,
    )
    assert deleted.startswith("✅ Work package #2 deleted successfully\n")
    assert "  - #3 C: schedule_manually false → true\n" in deleted


async def test_create_work_package_reports_the_parent_chain(tool_text):
    """A dated child under manual A: A takes the child's dates and switches
    to automatic scheduling, and B (follows A) moves with it (#176)."""

    def adopt(op):
        op.move(1, dueDate="2027-01-15", scheduleManually=False)
        op.move(2, startDate="2027-01-18", dueDate="2027-01-20")

    created = await tool_text(
        "create_work_package",
        _tool_fake(adopt),
        project_id=1,
        subject="Child",
        type_id=1,
        parent_id=1,
        start_date="2027-01-04",
        due_date="2027-01-15",
    )
    assert created.startswith("✅ Work package #9 created successfully!")
    assert created.endswith(
        "\n🔁 OpenProject also changed the schedule of 2 work packages (of 6 "
        "related work packages checked):\n"
        "  - #1 A: due_date 2027-01-08 → 2027-01-15, schedule_manually true → "
        "false\n"
        "  - #2 B: start_date 2027-01-11 → 2027-01-18, due_date 2027-01-13 → "
        "2027-01-20\n"
    )
    assert "#9 Child:" not in created  # the new work package itself

    fake = _tool_fake(lambda op: None)
    alone = await tool_text(
        "create_work_package",
        fake,
        project_id=1,
        subject="Alone",
        type_id=1,
        start_date="2027-01-04",
    )
    assert fake.requests == []  # no parent: no rescheduling check
    assert "🔁" not in alone and "schedule changed" not in alone
