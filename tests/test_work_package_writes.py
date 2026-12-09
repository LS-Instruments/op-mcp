"""The work-package writes as result models (#277, area 8):
create_work_package, update_work_package, delete_work_package and
add_work_package_comment. Network-free.

- The text is byte for byte what the tools wrote before they returned result
  models (ADR 0002, part 6): the renderers against the old text, moved
  unchanged into utils/formatting.py (and services/deletion.py's
  ``format_deleted``), for the answer shapes the unit tests use. The
  recorded responses of OpenProject 15-18 are compared in
  tests/contract/test_contract.py (``TEXT_BEFORE``).
- The structured content: the written work package as get_work_package
  publishes it, flat, with what the write did beside it (#277, Q23 (a)): the
  custom fields the call set, what OpenProject set or changed on its own
  (typed as #277 Q3 (b) decided), what it rescheduled, the notices; a
  delete's report; the comment as an activity.
- The strict reads (#277, Q6 (a)): an answer op-mcp can't read after
  OpenProject applied the write is an Internal error that says the write
  happened.
"""

import copy
from datetime import date

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal
from test_deletion import tree
from test_rescheduling import _rel, _wp

from openproject_mcp import compat
from openproject_mcp.mapping import work_packages as wp_mapping
from openproject_mcp.presentation import render
from openproject_mcp.results import Notice, Ref
from openproject_mcp.results.rescheduling import Rescheduling
from openproject_mcp.results.work_packages import (
    CustomFieldValue,
    DeletedWorkPackage,
    FieldChange,
)
from openproject_mcp.services import deletion, rescheduling
from openproject_mcp.utils import formatting

NOTHING_MOVED = Rescheduling(work_packages=[], checked=0, complete=True, error=None)
SINCE = ".".join(map(str, compat.INTERNAL_COMMENTS))

# --- the text is today's ---------------------------------------------------------

# A written work package in full: every line the confirmation prints.
WRITTEN = hal.answered(
    {
        "id": 101,
        "subject": "Calibrate laser module",
        "startDate": "2026-11-02",
        "dueDate": "2026-11-20",
        "percentageDone": 40,
        "description": {"format": "markdown", "raw": "Align\nthe optics"},
        "customField4": "abc",
        "customField5": {"format": "markdown", "raw": "x" * 250},
        "customField6": True,
        "customField7": 12.5,
        "_embedded": {
            "type": {"id": 1, "name": "Task"},
            "status": {"id": 7, "name": "In progress"},
            "priority": {"id": 9, "name": "High"},
            "project": {"id": 98, "name": "CS Tasks", "identifier": "tasks"},
        },
        "_links": {
            "assignee": {"href": "/api/v3/users/3", "title": "Ada Lovelace"},
            "responsible": {"href": "/api/v3/users/4", "title": "Grace Hopper"},
            "category": {"href": "/api/v3/categories/2"},
            "parent": {"href": "/api/v3/work_packages/50", "title": "Optics"},
            "version": {"href": "/api/v3/versions/181", "title": "Release 2"},
            "targetVersions": [
                {"href": "/api/v3/versions/181", "title": "Release 2"},
                {"href": "/api/v3/versions/182"},
            ],
            "customField8": {"href": "/api/v3/custom_options/12", "title": "Red"},
            "customField9": [
                {"href": "/api/v3/users/3", "title": "Ada"},
                {"href": "/api/v3/users/5"},
            ],
            "customField10": {"href": None},
        },
    }
)
MILESTONE = hal.answered(
    {
        "id": 102,
        "subject": "Beta",
        "date": "2026-12-21",
        "_embedded": {"type": {"id": 2, "name": "Milestone", "isMilestone": True}},
    }
)
BARE = hal.answered({"id": 103, "subject": "Bare", "percentageDone": None})
CUSTOM_FIELDS = {
    "customField4": "abc",
    "customField5": {"raw": "x" * 250},
    "customField6": True,
    "customField7": 12.5,
    "customField8": {"href": "/api/v3/custom_options/12"},
    "customField9": [{"href": "/api/v3/users/3"}],
    "customField10": {"href": None},
    "customField11": "kept nowhere",
}

CREATES = {
    "subject alone": (WRITTEN, {"project": 98, "subject": "S", "type": 1}),
    "every field set": (
        WRITTEN,
        {
            "project": 98,
            "subject": "S",
            "type": 1,
            "description": "Align",
            "assignee_id": 3,
            "version_id": 181,
            "startDate": "2026-11-02",
            "dueDate": "2026-11-20",
            "parent_id": 50,
            **CUSTOM_FIELDS,
        },
    ),
    "a child takes its parent's dates": (
        WRITTEN,
        {"project": 98, "subject": "S", "type": 1, "parent_id": 50},
    ),
    "a milestone keeps one date": (
        MILESTONE,
        {"startDate": "2026-12-14", "dueDate": "2026-12-21", "parent_id": 50},
    ),
    "a milestone without dates": (MILESTONE, {"project": 98}),
    "fields OpenProject didn't store": (
        BARE,
        {"assignee_id": 3, "version_id": 9, "startDate": "2026-01-02"},
    ),
}


@pytest.mark.parametrize("wp, data", CREATES.values(), ids=list(CREATES))
@pytest.mark.parametrize(
    "status_notice",
    [None, wp_mapping.status_not_set("Created, but the status could not be set")],
    ids=["status set", "status refused"],
)
def test_a_created_work_package_reads_as_before(wp, data, status_notice):
    created = wp_mapping.created_work_package(
        wp, data, rescheduled=NOTHING_MOVED, status_notice=status_notice
    )
    before = formatting.create_answer(wp, data)
    if status_notice is not None:
        before += f"\n⚠️ {status_notice.message}\n"
    before += rescheduling.format_report([], 0, True)
    assert render(created) == before


UPDATES = {
    "a subject": (WRITTEN, WRITTEN, {"subject": "S"}),
    "every field cleared": (
        WRITTEN,
        BARE,
        {
            "assignee_id": None,
            "parent_id": None,
            "version_id": None,
            "startDate": None,
            "dueDate": None,
            "description": None,
            "customField4": "",
            "customField5": {"raw": ""},
            "customField8": {"href": None},
            "customField9": [],
        },
    ),
    "custom fields": (WRITTEN, WRITTEN, CUSTOM_FIELDS),
    "a milestone with two dates": (
        MILESTONE,
        MILESTONE,
        {"startDate": "2026-12-21", "dueDate": "2026-12-28"},
    ),
    "a scheduling mode kept": (
        BARE,
        dict(BARE, scheduleManually=True),
        {"schedule_manually": False},
    ),
    "automatic kept": (BARE, BARE, {"schedule_manually": True}),
    "changes OpenProject made": (
        BARE,
        WRITTEN,
        {"type_id": 1},
    ),
    "changes back": (WRITTEN, BARE, {"subject": "S"}),
}


@pytest.mark.parametrize("before, after, data", UPDATES.values(), ids=list(UPDATES))
@pytest.mark.parametrize("skipped", [False, True], ids=["", "percentage skipped"])
def test_an_updated_work_package_reads_as_before(before, after, data, skipped):
    requested = set(data) | ({"percentage_done"} if skipped else set())
    updated = wp_mapping.updated_work_package(
        before,
        after,
        data,
        requested,
        rescheduled=None,
        percentage_done_skipped=skipped,
    )
    note = (
        "\n⚠️ percentage_done is read-only on this instance and was skipped; the "
        "other fields were updated."
        if skipped
        else ""
    )
    assert render(updated) == formatting.update_answer(
        before, after, data, requested, note
    )


def test_an_update_of_versions_on_17_7_reads_as_before():
    """17.7 sends both version links: each version counts once (#350)."""
    before = hal.answered(
        {"id": 5, "_links": {"version": {"href": "/api/v3/versions/1", "title": "A"}}}
    )
    after = hal.answered(
        {
            "id": 5,
            "_links": {
                "version": {"href": "/api/v3/versions/2", "title": "B"},
                "targetVersions": [
                    {"href": "/api/v3/versions/2", "title": "B"},
                    {"href": "/api/v3/versions/3", "title": "C"},
                ],
                "observedInVersions": [],
            },
        }
    )
    updated = wp_mapping.updated_work_package(
        before, after, {"subject": "S"}, {"subject"}, rescheduled=None
    )
    assert render(updated) == formatting.update_answer(
        before, after, {"subject": "S"}, {"subject"}
    )
    # An empty list of links where there was none is no change.
    assert [(c.field, c.api_name) for c in updated.changes] == [
        ("versions", "targetVersions")
    ]


def test_a_create_names_its_versions_version_as_1_x_printed_them():
    """17.8+ can send only targetVersions; the text still says version, as
    1.x printed it, so the hidden api_name does too (#277 area 8)."""
    wp = hal.answered(
        {
            "id": 6,
            "subject": "S",
            "_links": {
                "targetVersions": [{"href": "/api/v3/versions/2", "title": "B"}]
            },
        }
    )
    data = {"project": 98, "subject": "S", "type": 1}
    created = wp_mapping.created_work_package(wp, data, rescheduled=NOTHING_MOVED)
    assert ("versions", "version") in [(c.field, c.api_name) for c in created.changes]
    assert render(created) == formatting.create_answer(
        wp, data
    ) + rescheduling.format_report([], 0, True)


COMMENTS = {
    "posted": ({"id": 77, "comment": {"raw": "Done"}, "internal": True}, True),
    "public though asked internal": ({"id": 78, "comment": {"raw": "Done"}}, True),
    "a long comment": ({"id": 79, "comment": {"raw": "y" * 201}}, False),
    "no raw text": ({"id": 80, "comment": {}}, False),
    "no user": ({"id": 81, "comment": {"raw": "c"}, "_links": {}}, False),
}


@pytest.mark.parametrize("answer, internal", COMMENTS.values(), ids=list(COMMENTS))
def test_a_comment_reads_as_before(answer, internal):
    answer = hal.comment_answer(
        {"_links": {"user": {"href": "/api/v3/users/3"}}, **answer}
    )
    names = {3: "Ada Lovelace"}
    posted = wp_mapping.work_package_comment(
        answer, 42, names, comment="the argument", internal=internal
    )
    assert render(posted) == formatting.comment_answer(
        answer, 42, answer["id"], "the argument", internal, names, SINCE
    )


async def _subtrees():
    """What delete_work_package found, in each state its report words."""
    collected = await deletion.collect(tree(), 1)
    kept = await deletion.collect(tree(build_project=2), 1)
    op = tree(build_project=2)
    await op.delete_work_package(1)
    await deletion.settle(op, kept)
    unchecked = await deletion.collect(tree(build_project=2), 1)
    unchecked.unchecked, unchecked.settle_error = [3, 4], "boom"
    cut = deletion.Subtree(
        1,
        descendants=[(n, f"Part {n}") for n in range(2, 40)],
        complete=False,
        relations=[_rel(20, 2, "blocks", 90)],
        entries=[(2, 0.25)],
    )
    return {
        "collected": collected,
        "kept": kept,
        "unchecked": unchecked,
        "cut": cut,
        "nothing": deletion.Subtree(11),
        "nothing but kept": deletion.Subtree(
            1, descendants=[(3, "Build")], kept={3: _wp(3, "Build")}
        ),
        "a failed read": deletion.Subtree(1, error="boom"),
        "a line break": deletion.Subtree(
            1,
            descendants=[(2, "Two\nlines")],
            relations=[_rel(20, 9, "precedes", 2)],
        ),
    }


async def test_a_delete_reads_as_before():
    for name, found in (await _subtrees()).items():
        deleted = DeletedWorkPackage(
            id=1, deleted=deletion.outcome(found), rescheduled=NOTHING_MOVED
        )
        before = (
            "✅ Work package #1 deleted successfully\n"
            + deletion.format_deleted(found)
            + rescheduling.format_report([], 0, True)
        )
        assert render(deleted) == before, name


# --- what the results publish -------------------------------------------------


async def test_a_create_publishes_what_openproject_set_on_its_own(call_tool):
    class Client:
        async def create_work_package(self, data):
            return copy.deepcopy(WRITTEN)

    result = await call_tool(
        "create_work_package",
        {"project_id": 98, "subject": "S", "type_id": 1, "custom_fields": {}},
        Client(),
    )
    payload = result.structured_content
    assert payload["id"] == 101 and payload["subject"] == "Calibrate laser module"
    assert payload["project"] == {"id": 98, "name": "CS Tasks", "identifier": "tasks"}
    assert payload["custom_fields_set"] == []
    assert payload["changes"] == [
        {"field": "start_date", "before": None, "after": "2026-11-02"},
        {"field": "due_date", "before": None, "after": "2026-11-20"},
        {
            "field": "assignee",
            "before": None,
            "after": {"id": 3, "name": "Ada Lovelace"},
        },
        {
            "field": "responsible",
            "before": None,
            "after": {"id": 4, "name": "Grace Hopper"},
        },
        {"field": "category", "before": None, "after": {"id": 2, "name": None}},
        {
            "field": "versions",
            "before": None,
            "after": [{"id": 181, "name": "Release 2"}, {"id": 182, "name": None}],
        },
        {"field": "description", "before": None, "after": "Align\nthe optics"},
    ]
    # Without a parent nothing else can move: op-mcp didn't check.
    assert payload["rescheduled"] is None
    assert payload["notices"] == []
    assert "fields_given" not in payload


def test_the_custom_fields_the_call_set_are_published_as_stored():
    created = wp_mapping.created_work_package(WRITTEN, CUSTOM_FIELDS, rescheduled=None)
    assert created.custom_fields_set == [
        CustomFieldValue(key="customField10", name=None, value=None),
        CustomFieldValue(key="customField11", name=None, value=None),
        CustomFieldValue(key="customField4", name=None, value="abc"),
        CustomFieldValue(key="customField5", name=None, value="x" * 250),
        CustomFieldValue(key="customField6", name=None, value="Yes"),
        CustomFieldValue(key="customField7", name=None, value="12.5"),
        CustomFieldValue(key="customField8", name=None, value="Red (ID: 12)"),
        CustomFieldValue(key="customField9", name=None, value="Ada (ID: 3), ? (ID: 5)"),
    ]


def test_an_update_publishes_what_openproject_changed_typed():
    """#277, Q3 (b): a link as a reference, several as a list, a date as a
    date, a number and a boolean as sent; a field the call set is never
    one OpenProject changed on its own."""
    before = hal.answered(
        {
            "id": 5,
            "startDate": "2026-01-05",
            "percentageDone": 0,
            "scheduleManually": True,
            "_links": {"status": {"href": "/api/v3/statuses/1", "title": "New"}},
        }
    )
    after = dict(
        before,
        startDate="2026-01-12",
        percentageDone=100,
        scheduleManually=False,
        _links=dict(
            before["_links"],
            status={"href": "/api/v3/statuses/12", "title": "Closed"},
        ),
    )
    updated = wp_mapping.updated_work_package(
        before, after, {"type_id": 2}, {"type_id"}, rescheduled=None
    )
    assert updated.changes == [
        FieldChange(
            field="status",
            api_name="status",
            before=Ref(id=1, name="New"),
            after=Ref(id=12, name="Closed"),
        ),
        FieldChange(
            field="start_date",
            api_name="startDate",
            before=date(2026, 1, 5),
            after=date(2026, 1, 12),
        ),
        FieldChange(
            field="percentage_done", api_name="percentageDone", before=0, after=100
        ),
        FieldChange(
            field="schedule_manually",
            api_name="scheduleManually",
            before=True,
            after=False,
        ),
    ]
    asked = wp_mapping.updated_work_package(
        before,
        after,
        {"status_id": 12, "startDate": "2026-01-12"},
        {"status_id", "startDate"},
        rescheduled=None,
    )
    assert [change.field for change in asked.changes] == [
        "percentage_done",
        "schedule_manually",
    ]


def test_an_update_publishes_its_notices():
    milestone = dict(MILESTONE, scheduleManually=True)
    updated = wp_mapping.updated_work_package(
        milestone,
        milestone,
        {
            "startDate": "2026-12-21",
            "dueDate": "2026-12-28",
            "schedule_manually": False,
        },
        {"startDate", "dueDate", "schedule_manually", "percentage_done"},
        rescheduled=None,
        percentage_done_skipped=True,
    )
    assert [(n.code, n.field) for n in updated.notices] == [
        ("milestone_date", None),
        ("schedule_mode_not_applied", "schedule_manually"),
        ("percentage_done_read_only", "percentage_done"),
    ]
    assert "Not kept: due_date 2026-12-28." in updated.notices[0].message


async def test_a_delete_publishes_what_went_with_it(call_tool):
    result = await call_tool("delete_work_package", {"work_package_id": 1}, tree())
    payload = result.structured_content
    assert payload["id"] == 1
    deleted = payload["deleted"]
    assert [ref["id"] for ref in deleted["descendants"]] == [2, 3, 4]
    assert [rel["id"] for rel in deleted["relations"]] == [20, 21, 22, 23]
    assert deleted["relations"][1] == {
        "id": 21,
        "type": "precedes",
        "from_work_package": {"id": 1, "name": "x"},
        "to_work_package": {"id": 10, "name": "y"},
    }
    assert (deleted["relations_within"], deleted["time_entries"]) == (1, 2)
    assert deleted["logged_hours"] == 3.5
    assert deleted["kept"] == [] and deleted["error"] is None
    moved = payload["rescheduled"]["work_packages"]
    assert [m["work_package"]["id"] for m in moved] == [9]


async def test_a_delete_publishes_the_descendants_kept():
    found = await deletion.collect(tree(build_project=2), 1)
    op = tree(build_project=2)
    await op.delete_work_package(1)
    await deletion.settle(op, found)
    deleted = deletion.outcome(found)
    assert [ref.id for ref in deleted.descendants] == [2]
    assert [(k.work_package.id, k.parent_removed) for k in deleted.kept] == [
        (3, True),
        (4, False),
    ]


async def test_a_comment_publishes_the_activity(call_tool):
    class Client:
        async def add_work_package_comment(self, **kwargs):
            return hal.comment_answer(
                {
                    "id": 77,
                    "comment": {"raw": "Done"},
                    "_links": {"user": {"href": "/api/v3/users/3"}},
                }
            )

        async def get_user(self, user_id):
            return {"id": user_id, "name": "Ada Lovelace"}

        async def test_connection(self):
            return {}

        async def get_api_spec(self):
            raise RuntimeError("no spec")

    result = await call_tool(
        "add_work_package_comment",
        {"work_package_id": 42, "comment": "Done", "internal": True},
        Client(),
    )
    payload = result.structured_content
    assert payload["work_package_id"] == 42
    assert (payload["id"], payload["kind"], payload["comment"]) == (
        77,
        "comment",
        "Done",
    )
    assert payload["user"] == {"id": 3, "name": "Ada Lovelace"}
    assert payload["internal"] is False
    assert [n["code"] for n in payload["notices"]] == ["internal_ignored"]


def test_a_notice_of_the_writes_is_printed_where_its_note_stood():
    """A notice code the writes publish has its place in the text; one they
    don't know is no notice of theirs."""
    created = wp_mapping.created_work_package(
        MILESTONE,
        {"startDate": "2026-12-14", "parent_id": 50},
        rescheduled=None,
        status_notice=Notice(code="status_not_set", field="status_id", message="M."),
    )
    text = render(created)
    assert text.index("ℹ️ This is a milestone") < text.index("⚠️ M.")


# --- strict reads after the write (#277, Q6 (a)) ---------------------------------


class _Answers:
    """Answers each write with ``answer``, and reads ``current``."""

    def __init__(self, answer, current=None):
        self.answer = answer
        self.current = hal.answered({"id": 5}) if current is None else current

    async def create_work_package(self, data):
        return self.answer

    async def update_work_package(self, wp_id, data, current=None):
        return self.answer

    async def get_work_package(self, wp_id):
        return self.current

    async def add_work_package_comment(self, **kwargs):
        return self.answer

    async def get_user(self, user_id):
        return {"id": user_id, "name": "Ada"}


@pytest.mark.parametrize(
    "tool, arguments, done, check",
    [
        (
            "create_work_package",
            {"project_id": 1, "subject": "S", "type_id": 1},
            "created work package #5",
            "Check it with get_work_package (work_package_id=5)",
        ),
        (
            "update_work_package",
            {"work_package_id": 5, "subject": "S"},
            "updated work package #5",
            "Check it with get_work_package (work_package_id=5)",
        ),
        (
            "add_work_package_comment",
            {"work_package_id": 5, "comment": "c"},
            "posted comment #5 on work package #5",
            "Look for it with list_work_package_activities (work_package_id=5)",
        ),
    ],
    ids=["create", "update", "comment"],
)
async def test_an_answer_op_mcp_cant_read_says_the_write_happened(
    tool_text, tool, arguments, done, check
):
    # Without a scheduling mode or a time: OpenProject 15-18 always send them.
    answer = {"id": 5, "subject": "S", "_type": "Activity::Comment"}
    with pytest.raises(ToolError) as raised:
        await tool_text(tool, _Answers(answer), **arguments)
    message = str(raised.value)
    assert message.startswith(f"Internal error: OpenProject {done}, but op-mcp ")
    assert message.endswith(f"{check} before retrying.")


async def test_a_delete_whose_report_cant_be_read_says_it_was_deleted(tool_text):
    op = tree()
    # A relation of the deleted work package without its type, which
    # OpenProject 15-18 always send.
    op.relations.append(
        {
            "id": 99,
            "_links": {
                "from": {"href": "/api/v3/work_packages/1"},
                "to": {"href": "/api/v3/work_packages/9"},
            },
        }
    )
    with pytest.raises(ToolError) as raised:
        await tool_text("delete_work_package", op, work_package_id=1)
    message = str(raised.value)
    assert message.startswith("Internal error: OpenProject deleted work package #1,")
    assert "get_work_package (work_package_id=1)" in message
    assert ("delete", 1) in op.requests
