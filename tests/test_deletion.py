"""What delete_work_package lists as deleted with it (services/deletion.py,
presentation/work_packages.py; #177). Network-free."""

import json

from test_rescheduling import FakeOpenProject, _rel, _wp

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.presentation import render
from openproject_mcp.presentation import work_packages as wp_presentation
from openproject_mcp.results.rescheduling import Rescheduling
from openproject_mcp.results.work_packages import DeletedWorkPackage
from openproject_mcp.services import deletion, rescheduling

NOTHING_MOVED = Rescheduling(work_packages=[], checked=0, complete=True, error=None)
# The rescheduling report of NOTHING_MOVED, which ends the delete's text.
NONE_MOVED_TEXT = (
    "\nNo other work package's schedule changed: none depend on it through "
    "follows/precedes relations or the hierarchy.\n"
)


def _report(found: deletion.Subtree) -> str:
    """The delete's report of what went with the work package, as the tool's
    text gives it (presentation/work_packages.py), from ``outcome``."""
    text = render(
        DeletedWorkPackage(
            id=found.root, deleted=deletion.outcome(found), rescheduled=NOTHING_MOVED
        )
    )
    head = f"✅ Work package #{found.root} deleted successfully\n"
    assert text.startswith(head), text
    assert text.endswith(NONE_MOVED_TEXT), text
    return text[len(head) : -len(NONE_MOVED_TEXT)]


class WithTime(FakeOpenProject):
    """Also time entries, filtered like OpenProject 16+ (entity_type/entity_id),
    or like 15 (work_package) when ``old``."""

    def __init__(self, *args, entries=(), old=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.entries = list(entries)  # (work package ID, ISO duration)
        self.old = old

    async def get_time_entries(self, filters=None, max_items=1000):
        self.requests.append(("time_entries", filters))
        parsed = {name: spec for f in json.loads(filters) for name, spec in f.items()}
        key = "work_package" if self.old else "entity_id"
        if key not in parsed:
            raise OpenProjectAPIError(400, "Entity filter does not exist.")
        ids = {int(v) for v in parsed[key]["values"]}
        found = [
            {
                "id": n,
                "hours": hours,
                "_links": {"workPackage": {"href": f"/api/v3/work_packages/{wp_id}"}},
            }
            for n, (wp_id, hours) in enumerate(self.entries)
            if wp_id in ids
        ]
        return {"total": len(found), "_embedded": {"elements": found}}

    async def delete_work_package(self, wp_id):
        """Like 17.9: deletes the descendants in project 1, where the key may
        delete; keeps the others, removing their parent."""
        self.requests.append(("delete", wp_id))
        queue = [wp_id]
        while queue:
            parent = queue.pop(0)
            for child in [
                w for w in self.wps.values() if rescheduling._parent_id(w) == parent
            ]:
                if child["_links"]["project"]["href"].endswith("/1"):
                    queue.append(child["id"])
                else:
                    self.move(child["id"], _links=dict(child["_links"], parent={}))
            self.wps.pop(parent, None)
        self.move(9, scheduleManually=True)
        return True


def _in(project, wp):
    wp["_links"]["project"] = {"href": f"/api/v3/projects/{project}"}
    return wp


def tree(build_project=1, **kwargs):
    """1 with children 2 and 3, 3 with child 4; 9, 10, 11 outside. All in
    project 1, but 3 and 4 in ``build_project``."""
    return WithTime(
        [
            _in(1, _wp(1, "Phase", "2027-01-04", "2027-01-20")),
            _in(1, _wp(2, "Design", "2027-01-04", "2027-01-08", parent=1)),
            _in(build_project, _wp(3, "Build", "2027-01-11", "2027-01-20", parent=1)),
            _in(build_project, _wp(4, "Wire", "2027-01-11", "2027-01-12", parent=3)),
            _in(1, _wp(9, "Review", "2027-01-11", "2027-01-12")),
            _in(1, _wp(10, "Ship", "2027-01-21", "2027-01-22")),
            _in(1, _wp(11, "Order", "2027-01-01", "2027-01-02")),
        ],
        [
            _rel(20, 9, "follows", 2),  # 9 loses its predecessor 2
            _rel(21, 1, "precedes", 10),  # 10 loses its predecessor 1
            _rel(22, 3, "follows", 11),  # 11 loses its successor 3
            _rel(23, 4, "relates", 10),
            _rel(24, 2, "relates", 3),  # inside the subtree
        ],
        entries=[(4, "PT1H30M"), (1, "PT2H"), (9, "PT5H")],
        **kwargs,
    )


EXPECTED = (
    "\nDeleted with it:\n"
    "  - 3 descendant work packages:\n"
    "    - #2 Design\n"
    "    - #3 Build\n"
    "    - #4 Wire\n"
    "  - 4 relations to work packages outside it:\n"
    "    - #20: #9 x follows #2 y\n"
    "    - #21: #1 x precedes #10 y\n"
    "    - #22: #3 x follows #11 y\n"
    "    - #23: #4 x relates #10 y\n"
    "  - 1 relation between the deleted work packages\n"
    "  - logged time: 2 time entries, 3.5 h in total\n"
    "Work packages outside it that lost a predecessor or successor:\n"
    "  - #9 x lost a predecessor: #2 y (relation #20)\n"
    "  - #10 y lost a predecessor: #1 x (relation #21)\n"
    "  - #11 y lost a successor: #3 x (relation #22)\n"
)


async def test_collect_and_report():
    found = await deletion.collect(tree(), 1)
    assert found.error is None and found.complete
    assert found.ids == {1, 2, 3, 4}
    assert _report(found) == EXPECTED


async def test_time_filter_of_14_and_15():
    op = tree(old=True)
    found = await deletion.collect(op, 1)
    assert (found.time_entries, found.hours) == (2, 3.5)


async def test_nothing_else():
    op = tree()
    found = await deletion.collect(op, 11)
    found.relations = []  # as if 11 had no relations
    assert _report(found) == (
        "\nNothing else was deleted with it: it had no child work packages "
        "you can see, no relations and no logged time.\n"
    )


async def test_a_failed_read_is_a_warning():
    op = tree()
    op.fail = OpenProjectAPIError(500, "boom")
    found = await deletion.collect(op, 1)
    assert found.error == "boom"
    assert "⚠️ Could not list what was deleted with it" in _report(found)


async def test_the_listing_stops_at_its_limit_and_lists_every_one_read(monkeypatch):
    monkeypatch.setattr(deletion, "MAX_DESCENDANTS", 2)
    found = await deletion.collect(tree(), 1)
    assert not found.complete and len(found.descendants) == 2
    text = _report(found)
    assert "  - at least 2 descendant work packages:\n" in text
    assert "    - #2 Design\n    - #3 Build\n    (listing stopped at " in text
    assert "more" not in text


def test_the_report_names_the_listing_s_limit():
    """The renderer names the service's limit, which it can't import
    (presentation doesn't read services)."""
    assert wp_presentation._MAX_DESCENDANTS == deletion.MAX_DESCENDANTS


async def test_singular_wording():
    found = deletion.Subtree(
        1,
        descendants=[(2, "Design")],
        relations=[_rel(20, 2, "blocks", 9)],
        entries=[(2, 0.25)],
    )
    text = _report(found)
    assert "  - 1 descendant work package:\n" in text
    assert "  - 1 relation to work packages outside it:\n" in text
    assert "  - logged time: 1 time entry, 0.25 h in total\n" in text
    assert "lost" not in text


async def test_delete_work_package_answer(tool_text):
    op = tree()

    text = await tool_text("delete_work_package", op, work_package_id=1)

    assert text.startswith("✅ Work package #1 deleted successfully\n" + EXPECTED)
    # The deleted subtree is not "rescheduled"; 9 went back to manual.
    assert text.endswith(
        "\n🔁 OpenProject also changed the schedule of 1 work package (of 2 "
        "related work packages checked):\n"
        "  - #9 Review: schedule_manually false → true\n"
    )
    assert ("delete", 1) in op.requests


async def test_descendants_kept_by_openproject(tool_text):
    """17.7+ keep the descendants the key may not delete (#182 review): 3 is
    in project 2, so OpenProject keeps it, without a parent, and 4 under it.
    Neither is listed as deleted, nor are their relations and time, and the
    rescheduling check covers them."""
    op = tree(build_project=2)

    original = op.delete_work_package

    async def delete_and_reschedule(wp_id):
        done = await original(wp_id)
        op.move(3, scheduleManually=True)
        return done

    op.delete_work_package = delete_and_reschedule
    text = await tool_text("delete_work_package", op, work_package_id=1)

    assert text == (
        "✅ Work package #1 deleted successfully\n"
        "\nDeleted with it:\n"
        "  - 1 descendant work package:\n"
        "    - #2 Design\n"
        "  - 3 relations to work packages outside it:\n"
        "    - #20: #9 x follows #2 y\n"
        "    - #21: #1 x precedes #10 y\n"
        "    - #24: #2 x relates #3 y\n"
        "  - logged time: 1 time entry, 2.0 h in total\n"
        "Kept: 2 descendant work packages you may not delete. OpenProject "
        "removed the parent of those marked; the others stay under them:\n"
        "  - #3 Build (parent removed)\n"
        "  - #4 Wire\n"
        "Work packages outside it that lost a predecessor or successor:\n"
        "  - #9 x lost a predecessor: #2 y (relation #20)\n"
        "  - #10 y lost a predecessor: #1 x (relation #21)\n"
        "\n🔁 OpenProject also changed the schedule of 2 work packages (of 4 "
        "related work packages checked):\n"
        "  - #3 Build: schedule_manually false → true\n"
        "  - #9 Review: schedule_manually false → true\n"
    )


async def test_nothing_deleted_but_kept():
    found = deletion.Subtree(
        1,
        descendants=[(3, "Build")],
        work_packages={3: _wp(3, "Build")},
        kept={3: _wp(3, "Build")},
    )
    assert _report(found) == (
        "\nNothing else was deleted with it.\n"
        "Kept: 1 descendant work package you may not delete. OpenProject "
        "removed the parent of those marked; the others stay under them:\n"
        "  - #3 Build (parent removed)\n"
    )


async def test_settle_reads_nothing_when_all_in_the_same_project():
    """Descendants in the root's project are always deleted with it: the key
    may delete there. Nothing is read again after the delete."""
    op = tree()
    found = await deletion.collect(op, 1)
    assert deletion.may_be_kept(found) == []
    await op.delete_work_package(1)
    before = len(op.requests)
    await deletion.settle(op, found)
    assert len(op.requests) == before and found.kept == {}


async def test_settle_checks_other_projects_and_below():
    op = tree(build_project=2)
    found = await deletion.collect(op, 1)
    assert deletion.may_be_kept(found) == [3, 4]
    # Without a project link a descendant may be kept too.
    del found.work_packages[2]["_links"]["project"]
    assert deletion.may_be_kept(found) == [2, 3, 4]


async def test_a_failed_check_after_the_delete_is_a_warning():
    op = tree(build_project=2)
    found = await deletion.collect(op, 1)
    await op.delete_work_package(1)
    op.fail = OpenProjectAPIError(500, "boom")
    await deletion.settle(op, found)
    assert found.kept == {} and found.unchecked == [3, 4]
    text = _report(found)
    assert "  - 3 descendant work packages:\n" in text
    assert (
        "⚠️ Could not check whether OpenProject kept 2 descendant work packages "
        "in other projects, listed above as deleted (from 17.7 on it keeps "
        "those you may not delete, and removes their parent): boom\n"
    ) in text


async def test_delete_does_not_read_twice():
    """rescheduling.watch reuses what collect read: for a lone work package
    without relations, the watch makes no request of its own."""
    op = tree()
    found = await deletion.collect(op, 11)
    found.relations = []
    op.relations = []
    collected = len(op.requests)
    watched = await rescheduling.watch(op, [11], known=deletion.known(found))
    assert len(op.requests) == collected
    assert set(watched.before) == {11} and watched.complete


async def test_known_after_a_failed_read_is_none():
    assert deletion.known(deletion.Subtree(1, error="boom")) is None
