"""What delete_work_package lists as deleted with it (services/deletion.py, #177). Network-free."""

import json

from test_rescheduling import FakeOpenProject, _rel, _wp

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.services import deletion
from openproject_mcp.tools import work_packages as wp_tools


class WithTime(FakeOpenProject):
    """Also time entries, filtered like OpenProject 16+ (entity_type/entity_id),
    or like 14-15 (work_package) when ``old``."""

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
            {"id": n, "hours": hours}
            for n, (wp_id, hours) in enumerate(self.entries)
            if wp_id in ids
        ]
        return {"total": len(found), "_embedded": {"elements": found}}

    async def delete_work_package(self, wp_id):
        self.requests.append(("delete", wp_id))
        for gone in (wp_id, *[w for w in self.wps if w in (2, 3, 4)]):
            self.wps.pop(gone, None)
        self.move(9, scheduleManually=True)
        return True


def tree(**kwargs):
    """1 with children 2 and 3, 3 with child 4; 9, 10, 11 outside."""
    return WithTime(
        [
            _wp(1, "Phase", "2027-01-04", "2027-01-20"),
            _wp(2, "Design", "2027-01-04", "2027-01-08", parent=1),
            _wp(3, "Build", "2027-01-11", "2027-01-20", parent=1),
            _wp(4, "Wire", "2027-01-11", "2027-01-12", parent=3),
            _wp(9, "Review", "2027-01-11", "2027-01-12"),
            _wp(10, "Ship", "2027-01-21", "2027-01-22"),
            _wp(11, "Order", "2027-01-01", "2027-01-02"),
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
    "  - 3 descendant work packages (its whole subtree):\n"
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


async def test_collect_and_format():
    found = await deletion.collect(tree(), 1)
    assert found.error is None and found.complete
    assert found.ids == {1, 2, 3, 4}
    assert deletion.format_deleted(found) == EXPECTED


async def test_time_filter_of_14_and_15():
    op = tree(old=True)
    found = await deletion.collect(op, 1)
    assert (found.time_entries, found.hours) == (2, 3.5)


async def test_nothing_else():
    op = tree()
    found = await deletion.collect(op, 11)
    found.outside_relations = []  # as if 11 had no relations
    assert deletion.format_deleted(found) == (
        "\nNothing else was deleted with it: it had no child work packages, "
        "no relations and no logged time.\n"
    )


async def test_a_failed_read_is_a_warning():
    op = tree()
    op.fail = OpenProjectAPIError(500, "boom")
    found = await deletion.collect(op, 1)
    assert found.error == "boom"
    assert "⚠️ Could not list what was deleted with it" in deletion.format_deleted(found)


async def test_long_lists_are_cut(monkeypatch):
    monkeypatch.setattr(deletion, "MAX_DESCENDANTS", 2)
    monkeypatch.setattr(deletion, "MAX_LISTED", 1)
    found = await deletion.collect(tree(), 1)
    assert not found.complete and len(found.descendants) == 2
    text = deletion.format_deleted(found)
    assert "  - at least 2 descendant work packages (its whole subtree):\n" in text
    assert "    - #2 Design\n    - … and 1 more\n" in text
    assert "(listing stopped at 2;" in text


async def test_singular_wording():
    found = deletion.Subtree(
        1,
        descendants=[(2, "Design")],
        outside_relations=[_rel(20, 2, "blocks", 9)],
        time_entries=1,
        hours=0.25,
    )
    text = deletion.format_deleted(found)
    assert "  - 1 descendant work package (its whole subtree):\n" in text
    assert "  - 1 relation to work packages outside it:\n" in text
    assert "  - logged time: 1 time entry, 0.25 h in total\n" in text
    assert "lost" not in text


async def test_delete_work_package_answer(monkeypatch):
    op = tree()
    monkeypatch.setattr(wp_tools, "get_client", lambda: op)

    text = await wp_tools.delete_work_package.fn(work_package_id=1)

    assert text.startswith("✅ Work package #1 deleted successfully\n" + EXPECTED)
    # The deleted subtree is not "rescheduled"; 9 went back to manual.
    assert text.endswith(
        "\n🔁 OpenProject also rescheduled 1 other work package:\n"
        "  - #9 Review: scheduling automatic → manual\n"
    )
    assert ("delete", 1) in op.requests
