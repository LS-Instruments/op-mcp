"""Write tools and reference listings in openproject_mcp/tools/work_packages.py. Network-free.

create/update/delete (update_work_package is the one write path: assigning,
unassigning, setting and removing the parent, and `clear`, #142; create's
status_id, #143), comments and activities, list_types / list_statuses /
list_priorities (also against real recorded responses), and the remaining
branches of get_work_package_allowed_values and the unrequested-change report.
"""

import json
from datetime import date
from pathlib import Path
from urllib.parse import unquote

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.api.work_packages import WorkPackagesGateway
from openproject_mcp.mapping import work_packages as wp_mapping
from openproject_mcp.results import Ref
from openproject_mcp.results.work_packages import FieldChange
from openproject_mcp.server import mcp
from openproject_mcp.tools import work_packages as wp

CONTRACT = Path(__file__).resolve().parent / "contract" / "fixtures"
VERSIONS = sorted((d.name for d in CONTRACT.iterdir() if d.is_dir()), key=int)


def _recorded(version, name):
    return json.loads(
        (CONTRACT / version / f"{name}.json").read_text(encoding="utf-8")
    )["body"]


EMBEDDED = {
    "project": {"id": 98, "name": "CS Tasks"},
    "type": {"id": 1, "name": "Task"},
    "status": {"id": 7, "name": "In progress", "isClosed": False},
    "priority": {"id": 9, "name": "High"},
    "assignee": {"id": 3, "name": "Ada Lovelace"},
}

USER_NAMES = {3: "Ada Lovelace"}

FULL_RESULT = {
    "id": 101,
    "subject": "Calibrate laser module",
    "startDate": "2026-11-02",
    "dueDate": "2026-11-20",
    "percentageDone": 40,
    "_embedded": EMBEDDED,
}


class _Client:
    """Fake client: records every call, returns canned results."""

    def __init__(
        self,
        result=None,
        current=None,
        fail_with=None,
        delete_ok=True,
        created=None,
        update_fails_with=None,
    ):
        self.result = FULL_RESULT if result is None else result
        # What create returns (default: result); update returns result.
        self.created = self.result if created is None else created
        # The work package as read before an update, as OpenProject reads it
        # (hal.answered): as given, or else as the update answers, so that
        # nothing reads as changed on its own.
        before = self.result if current is None else current
        self.current = hal.answered(before) if isinstance(before, dict) else before
        self.fail_with = fail_with
        self.update_fails_with = update_fails_with
        self.delete_ok = delete_ok
        self.calls = []
        self.reads = []  # work package/relation queries for rescheduling (#176)

    def _maybe_fail(self):
        if self.fail_with:
            raise self.fail_with

    # A write is answered as OpenProject 15-18 answer it (hal.answered).
    async def create_work_package(self, data):
        self.calls.append(("create", data))
        self._maybe_fail()
        return hal.answered(self.created)

    async def get_work_package(self, wp_id):
        self.calls.append(("get", wp_id))
        self._maybe_fail()
        return self.current

    # What the write tools read to report rescheduling (#176): a work package
    # asked for by ID is top-level and dateless; nothing has children or
    # relations.
    async def get_work_packages(self, filters=None, offset=None, page_size=None):
        self.reads.append(("work_packages", filters))
        self._maybe_fail()
        ids = [
            int(v)
            for f in json.loads(unquote(filters))
            for v in (f.get("id") or {}).get("values", [])
        ]
        parents = [
            {"id": i, "subject": f"Parent {i}", "_links": {"parent": {"href": None}}}
            for i in ids
        ]
        return {"total": len(parents), "_embedded": {"elements": parents}}

    async def list_work_package_relations(self, filters):
        self.reads.append(("relations", filters))
        self._maybe_fail()
        return {"_embedded": {"elements": []}}

    async def update_work_package(self, wp_id, data, current=None):
        self.calls.append(("update", wp_id, dict(data), current))
        self._maybe_fail()
        if self.update_fails_with:
            raise self.update_fails_with
        return hal.answered(self.result)

    async def delete_work_package(self, wp_id):
        self.calls.append(("delete", wp_id))
        self._maybe_fail()
        return self.delete_ok

    async def add_work_package_comment(self, **kwargs):
        self.calls.append(("comment", kwargs))
        self._maybe_fail()
        return hal.comment_answer(self.result)

    async def get_work_package_activities(self, wp_id):
        self.calls.append(("activities", wp_id))
        self._maybe_fail()
        return self.result

    async def get_user(self, user_id):
        # Who made an activity: OpenProject links the user by href alone (#355).
        return {"_type": "User", "id": user_id, "name": USER_NAMES[user_id]}

    async def get_types(self, project_id=None, scope="projects"):
        self.calls.append(("types", project_id, scope))
        self._maybe_fail()
        return self.result

    async def get_statuses(self):
        self._maybe_fail()
        return self.result

    async def get_priorities(self):
        self._maybe_fail()
        return self.result


# --- create_work_package ---------------------------------------------------------


def _in_status(work_package, status_id, title):
    return dict(
        work_package,
        _links={"status": {"href": f"/api/v3/statuses/{status_id}", "title": title}},
    )


async def test_create_sends_all_fields(tool_text):
    # Created already in the requested status: no follow-up update.
    created = _in_status(
        dict(
            FULL_RESULT,
            description={"raw": "Align the optics"},
            customField4="abc",
            scheduleManually=True,
        ),
        7,
        "In progress",
    )
    created["_links"].update(
        parent={"href": "/api/v3/work_packages/50", "title": "Optics"},
        version={"href": "/api/v3/versions/181", "title": "Release 2"},
        assignee={"href": "/api/v3/users/3", "title": "Ada Lovelace"},
    )
    fake = _Client(result=created)
    result = await tool_text(
        "create_work_package",
        fake,
        project_id=98,
        subject="Calibrate laser module",
        type_id=1,
        description="Align the optics",
        start_date="2026-11-02",
        due_date="2026-11-20",
        assignee_id=3,
        status_id=7,
        priority_id=9,
        version_id=181,
        parent_id=50,
        custom_fields={"customField4": "abc"},
    )
    assert fake.calls == [
        (
            "create",
            {
                "project": 98,
                "subject": "Calibrate laser module",
                "type": 1,
                "description": "Align the optics",
                "priority_id": 9,
                "assignee_id": 3,
                "version_id": 181,
                "startDate": "2026-11-02",
                "dueDate": "2026-11-20",
                "parent_id": 50,
                "customField4": "abc",
            },
        )
    ]
    # Every field is shown as stored, as get_work_package gives it, and
    # nothing is flagged.
    assert result == (
        "✅ Work package #101 created successfully!\n\n"
        "**Subject**: Calibrate laser module\n\n"
        "**Type**: Task (ID: 1)\n"
        "**Status**: In progress (ID: 7)\n"
        "**Priority**: High (ID: 9)\n"
        "**Project**: CS Tasks (ID: 98)\n"
        "**Assignee**: Ada Lovelace (ID: 3)\n"
        "**Parent**: #50 Optics\n"
        "**Version**: Release 2 (ID: 181)\n"
        "**Category**: none\n"
        "**Start Date**: 2026-11-02\n"
        "**Due Date**: 2026-11-20\n"
        "**Scheduling mode**: manual (its dates stay as set; OpenProject may switch it to automatic when it gets a predecessor)\n"
        "**Created**: 2026-11-02T08:15:00.000Z\n"
        "**Updated**: 2026-11-02T08:15:00.000Z\n\n"
        "**Description**:\nAlign the optics\n\n"
        "**Progress**: 40%\n"
        "**Lock Version**: 1\n\n"
        "Custom fields the call set, as OpenProject stored them:\n"
        "**customField4**: abc\n"
        # The parent (#50) was checked for rescheduling (#176).
        "\nNo other work package's schedule changed (1 related work package checked).\n"
    )


async def test_create_shows_a_requested_field_openproject_did_not_store(tool_text):
    result = await tool_text(
        "create_work_package",
        _Client(result={"id": 6, "subject": "Child", "_links": {}}),
        project_id=1,
        subject="Child",
        type_id=2,
        parent_id=50,
    )
    # As it is now: the text states what the result publishes, not what the
    # call sent (ADR 0006, Q4).
    assert "**Parent**: none (top-level, or one you can't see)\n" in result


async def test_create_minimal(tool_text):
    fake = _Client(result={"id": 5, "subject": "Bare"})
    result = await tool_text(
        "create_work_package", fake, project_id=1, subject="Bare", type_id=2
    )
    assert fake.calls == [("create", {"project": 1, "subject": "Bare", "type": 2})]
    # Without a parent nothing else can move: no rescheduling check (#176).
    assert fake.reads == []
    assert result == (
        "✅ Work package #5 created successfully!\n\n"
        "**Subject**: Bare\n\n"
        "**Type**: Task (ID: 1)\n"
        "**Status**: New (ID: 1)\n"
        "**Priority**: Normal (ID: 8)\n"
        "**Project**: CS Tasks (ID: 98, identifier: tasks)\n"
        "**Assignee**: Unassigned\n"
        "**Parent**: none (top-level, or one you can't see)\n"
        "**Version**: none\n"
        "**Category**: none\n"
        "**Start Date**: not set\n"
        "**Due Date**: not set\n"
        "**Scheduling mode**: automatic (its dates follow its predecessors and "
        "children)\n"
        "**Created**: 2026-11-02T08:15:00.000Z\n"
        "**Updated**: 2026-11-02T08:15:00.000Z\n\n"
        "**Description**: none\n\n"
        "**Progress**: not set\n"
        "**Lock Version**: 1\n"
    )


# --- what OpenProject set on its own on create (#175) --------------------------


def _created_child(**fields):
    return {
        "id": 8328,
        "subject": "A2 - Write spec",
        "startDate": None,
        "dueDate": None,
        "scheduleManually": True,
        "_links": {
            "parent": {"href": "/api/v3/work_packages/8325", "title": "Phase A"}
        },
        **fields,
    }


async def test_create_flags_dates_inherited_from_the_parent(tool_text):
    created = _created_child(startDate="2026-12-07", dueDate="2026-12-10")
    result = await tool_text(
        "create_work_package",
        _Client(result=created),
        project_id=489,
        subject="A2 - Write spec",
        type_id=1,
        parent_id=8325,
    )
    assert "**Start Date**: 2026-12-07\n**Due Date**: 2026-12-10\n" in result
    assert result.endswith(
        "**Lock Version**: 1\n"
        "\n⚠️ Set by OpenProject (not requested):\n"
        "  - start_date: 2026-12-07\n"
        "  - due_date: 2026-12-10\n"
        "A new child without dates gets its parent's dates; change them with "
        "update_work_package if they don't fit.\n"
        "\nNo other work package's schedule changed (1 related work package checked).\n"
    )


async def test_create_flags_only_the_date_not_requested(tool_text):
    created = _created_child(startDate="2026-12-07", dueDate="2026-12-20")
    result = await tool_text(
        "create_work_package",
        _Client(result=created),
        project_id=489,
        subject="S",
        type_id=1,
        parent_id=8325,
        due_date="2026-12-20",
    )
    assert "  - start_date: 2026-12-07\n" in result
    assert "  - due_date" not in result


async def test_create_flags_links_and_a_template_description(tool_text):
    created = _created_child(
        description={"raw": "## Goal\n\nDescribe the goal here."},
        _links={
            "assignee": {"href": "/api/v3/users/3", "title": "Ada"},
            "responsible": {"href": "/api/v3/users/4", "title": "Bob"},
            "category": {"href": None},
            "targetVersions": [{"href": "/api/v3/versions/9", "title": "R1"}],
        },
    )
    result = await tool_text(
        "create_work_package",
        _Client(result=created),
        project_id=1,
        subject="S",
        type_id=1,
    )
    # The template's description is the work package's, given whole above.
    assert "**Description**:\n## Goal\n\nDescribe the goal here.\n" in result
    assert result.endswith(
        "\n⚠️ Set by OpenProject (not requested):\n"
        "  - assignee: Ada (ID: 3)\n"
        "  - responsible: Bob (ID: 4)\n"
        "  - versions: R1 (ID: 9)\n"
        "  - description: filled in, shown whole under **Description** above\n"
    )


async def test_create_flags_nothing_that_was_requested(tool_text):
    created = _created_child(
        startDate="2026-12-07",
        dueDate="2026-12-10",
        description={"raw": "Mine"},
        _links={"assignee": {"href": "/api/v3/users/3", "title": "Ada"}},
    )
    result = await tool_text(
        "create_work_package",
        _Client(result=created),
        project_id=1,
        subject="S",
        type_id=1,
        start_date="2026-12-07",
        due_date="2026-12-10",
        description="Mine",
        assignee_id=3,
    )
    assert "⚠️" not in result


# --- milestones: one date instead of start and due (#174) -----------------------


def _milestone(date, **fields):
    return {
        "id": 8331,
        "subject": "MS1",
        "date": date,
        "scheduleManually": True,
        **fields,
    }


@pytest.mark.parametrize(
    "kwargs, stored, note",
    [
        (
            {"start_date": "2026-12-21"},
            "2026-12-21",
            "From start_date 2026-12-21, OpenProject stored the date 2026-12-21.\n",
        ),
        (
            {"due_date": "2026-12-21"},
            "2026-12-21",
            "From due_date 2026-12-21, OpenProject stored the date 2026-12-21.\n",
        ),
        (
            {"start_date": "2026-12-18", "due_date": "2026-12-21"},
            "2026-12-21",
            "From start_date 2026-12-18, due_date 2026-12-21, OpenProject stored "
            "the date 2026-12-21. Not kept: start_date 2026-12-18.\n",
        ),
    ],
)
async def test_create_milestone_says_what_became_of_the_dates(
    kwargs,
    stored,
    note,
    tool_text,
):
    result = await tool_text(
        "create_work_package",
        _Client(result=_milestone(stored)),
        project_id=1,
        subject="MS1",
        type_id=2,
        **kwargs,
    )
    assert f"**Date**: {stored}\n" in result
    assert "**Start Date**" not in result and "**Due Date**" not in result
    assert (
        "\nℹ️ This is a milestone: it has a single date, not a start and a due "
        "date. " + note
    ) in result
    assert "⚠️" not in result  # the date was requested, not set on its own


async def test_create_milestone_without_dates_has_no_note(tool_text):
    result = await tool_text(
        "create_work_package",
        _Client(result=_milestone(None)),
        project_id=1,
        subject="MS1",
        type_id=2,
    )
    # A milestone without its date says so (#277 area 8).
    assert "ℹ️" not in result and "**Date**: not set (milestone)\n" in result


async def test_create_flags_a_milestone_date_set_by_openproject(tool_text):
    result = await tool_text(
        "create_work_package",
        _Client(result=_milestone("2026-12-10")),
        project_id=1,
        subject="MS1",
        type_id=2,
        parent_id=8325,
    )
    assert "  - date: 2026-12-10\n" in result


async def test_update_milestone_with_equal_dates_reports_the_date(tool_text):
    before = _milestone("2026-12-21")
    result = await tool_text(
        "update_work_package",
        _Client(current=before, result=_milestone("2027-01-04")),
        work_package_id=8331,
        start_date="2027-01-04",
        due_date="2027-01-04",
    )
    assert "**Date**: 2027-01-04\n" in result
    assert "OpenProject stored the date 2027-01-04.\n" in result
    assert "Also changed" not in result  # the date was requested


async def test_update_milestone_dates_rejected_explains_the_single_date(tool_text):
    from openproject_mcp.api.errors import ValidationError

    refusal = ValidationError(
        422,
        "Finish date is not on start date, although this is required for milestones.",
    )
    fake = _Client(current=_milestone("2026-12-21"), update_fails_with=refusal)
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text(
            "update_work_package", fake, work_package_id=8331, start_date="2026-12-29"
        )
    assert str(caught.value) == (
        "Invalid input: Failed to update work package: Finish date is not on start "
        "date, although this is required for milestones. Work package #8331 is a "
        "milestone, which has a single date: to change it, pass start_date and "
        "due_date as the same day."
    )


async def test_update_milestone_dates_hint_needs_a_date_error(tool_text):
    # A milestone update refused for something else (here its new parent is
    # a milestone) gets no date hint, although it passed dates (17.9.8).
    from openproject_mcp.api.errors import ErrorDetail, ValidationError

    refusal = ValidationError(
        422,
        "Parent cannot be a milestone.",
        [ErrorDetail("PropertyConstraintViolation", "parent", "Parent cannot ...")],
    )
    fake = _Client(current=_milestone("2026-12-10"), update_fails_with=refusal)
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text(
            "update_work_package",
            fake,
            work_package_id=8331,
            start_date="2026-12-10",
            due_date="2026-12-10",
            parent_id=8332,
        )
    assert "Parent cannot be a milestone" in str(caught.value)
    assert "same day" not in str(caught.value)


async def test_update_milestone_dates_hint_on_a_due_date_error(tool_text):
    from openproject_mcp.api.errors import ErrorDetail, ValidationError

    refusal = ValidationError(
        422,
        "Multiple field constraints have been violated.",
        [
            ErrorDetail("PropertyConstraintViolation", "dueDate", "Finish date ..."),
            ErrorDetail("PropertyConstraintViolation", "duration", "Duration ..."),
        ],
    )
    fake = _Client(current=_milestone("2026-12-10"), update_fails_with=refusal)
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text(
            "update_work_package",
            fake,
            work_package_id=8331,
            start_date="2026-12-10",
            due_date="2026-12-12",
        )
    assert "pass start_date and due_date as the same day." in str(caught.value)


async def test_update_rejection_on_a_task_has_no_milestone_hint(tool_text):
    from openproject_mcp.api.errors import ValidationError

    task = {"id": 5, "startDate": None, "dueDate": None, "_links": {}}
    refusal = ValidationError(422, "Start date is invalid.")
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "update_work_package",
            _Client(current=task, update_fails_with=refusal),
            work_package_id=5,
            start_date="2026-12-29",
        )
    assert "milestone" not in str(caught.value)


async def test_create_with_parent_sends_it_in_the_create(tool_text):
    fake = _Client(result={"id": 6, "subject": "Child"})
    await tool_text(
        "create_work_package",
        fake,
        project_id=1,
        subject="Child",
        type_id=2,
        parent_id=101,
    )
    assert fake.calls == [
        ("create", {"project": 1, "subject": "Child", "type": 2, "parent_id": 101})
    ]
    # The parent and its relations are read before the create, and the parent
    # again after it, to report its rescheduling (#176).
    assert [kind for kind, _ in fake.reads] == [
        "work_packages",
        "relations",
        "work_packages",
    ]


# create's status_id (#143): OpenProject creates in the type's default status,
# so a different requested status is set with an update right after.

CREATED_NEW = _in_status(dict(FULL_RESULT, _embedded={}), 1, "New")


async def test_create_status_equal_to_the_created_one_is_not_sent(tool_text):
    fake = _Client(result=CREATED_NEW)
    result = await tool_text(
        "create_work_package", fake, project_id=98, subject="S", type_id=1, status_id=1
    )
    assert [call[0] for call in fake.calls] == ["create"]
    assert "status_id" not in fake.calls[0][1]
    assert "status could not be set" not in result


async def test_create_without_status_does_not_update(tool_text):
    fake = _Client(result=CREATED_NEW)
    await tool_text("create_work_package", fake, project_id=98, subject="S", type_id=1)
    assert [call[0] for call in fake.calls] == ["create"]


async def test_create_with_another_status_updates_it_with_current(tool_text):
    updated = _in_status(FULL_RESULT, 7, "In progress")
    fake = _Client(created=CREATED_NEW, result=updated)
    result = await tool_text(
        "create_work_package", fake, project_id=98, subject="S", type_id=1, status_id=7
    )
    assert fake.calls[0] == ("create", {"project": 98, "subject": "S", "type": 1})
    _, wp_id, data, current = fake.calls[1]
    assert (wp_id, data) == (101, {"status_id": 7})
    # No second read of what was just created: the create's answer.
    assert current == hal.answered(CREATED_NEW)
    assert len(fake.calls) == 2
    # The answer shows the work package after the status update.
    assert result.startswith("✅ Work package #101 created successfully!")
    assert "**Status**: In progress (ID: 7)\n" in result
    assert "status could not be set" not in result


async def test_create_status_update_refused_still_succeeds_with_a_warning(
    tool_text,
):
    refusal = OpenProjectAPIError(422, "Status is invalid.")
    created = _in_status(
        dict(
            FULL_RESULT,
            _embedded={"status": {"id": 1, "name": "New", "isClosed": False}},
        ),
        1,
        "New",
    )
    fake = _Client(created=created, update_fails_with=refusal)
    result = await tool_text(
        "create_work_package", fake, project_id=98, subject="S", type_id=1, status_id=7
    )
    assert [call[0] for call in fake.calls] == ["create", "update"]
    # The created work package is reported (no error: a retry would duplicate it)
    assert result.startswith("✅ Work package #101 created successfully!")
    assert "**Status**: New (ID: 1)\n" in result
    assert result.endswith(
        "\n⚠️ Created, but the status could not be set to #7: Status is invalid.\n"
    )


@pytest.mark.parametrize("version", VERSIONS)
async def test_create_output_from_recorded_response(version, tool_text):
    body = _recorded(version, "work_package_created")
    result = await tool_text(
        "create_work_package",
        _Client(result=body),
        project_id=1,
        subject=body["subject"],
        type_id=1,
    )
    assert result.startswith(f"✅ Work package #{body['id']} created successfully!")
    for name in ("type", "status", "priority"):
        ref = body["_embedded"][name]
        label = name.title()
        assert f"**{label}**: {ref['name']} (ID: {ref['id']})\n" in result


# --- update_work_package -------------------------------------------------------


async def test_update_sends_every_provided_field(tool_text):
    fake = _Client()
    await tool_text(
        "update_work_package",
        fake,
        work_package_id=101,
        subject="S",
        description="D",
        type_id=1,
        status_id=7,
        priority_id=9,
        assignee_id=3,
        start_date="2026-11-02",
        due_date="2026-11-20",
        percentage_done=40,
        version_id=181,
        schedule_manually=True,
        project_id=98,
        custom_fields={"customField2": {"href": "/api/v3/users/3"}},
    )
    assert fake.calls[0] == ("get", 101)
    _, wp_id, data, current = fake.calls[1]
    assert wp_id == 101 and current is fake.current
    assert data == {
        "subject": "S",
        "description": "D",
        "type_id": 1,
        "status_id": 7,
        "priority_id": 9,
        "assignee_id": 3,
        "percentage_done": 40,
        "version_id": 181,
        "schedule_manually": True,
        "project_id": 98,
        "startDate": "2026-11-02",
        "dueDate": "2026-11-20",
        "customField2": {"href": "/api/v3/users/3"},
    }


async def test_update_output_lists_resulting_fields(tool_text):
    result = await tool_text(
        "update_work_package",
        _Client(current=dict(FULL_RESULT, subject="Old subject")),
        work_package_id=101,
        subject="Calibrate laser module",
    )
    assert result == (
        "✅ Work package #101 updated successfully!\n\n"
        "**Subject**: Calibrate laser module\n\n"
        "**Type**: Task (ID: 1)\n"
        "**Status**: In progress (ID: 7)\n"
        "**Priority**: High (ID: 9)\n"
        "**Project**: CS Tasks (ID: 98)\n"
        "**Assignee**: Ada Lovelace (ID: 3)\n"
        "**Parent**: none (top-level, or one you can't see)\n"
        "**Version**: none\n"
        "**Category**: none\n"
        "**Start Date**: 2026-11-02\n"
        "**Due Date**: 2026-11-20\n"
        "**Scheduling mode**: automatic (its dates follow its predecessors and "
        "children)\n"
        "**Created**: 2026-11-02T08:15:00.000Z\n"
        "**Updated**: 2026-11-02T08:15:00.000Z\n\n"
        "**Description**: none\n\n"
        "**Progress**: 40%\n"
        "**Lock Version**: 1\n"
    )


NOTHING_TO_UPDATE = (
    "Invalid input: Failed to update work package: no field to update: pass at "
    "least one of subject, description, type_id, status_id, priority_id, "
    "assignee_id, start_date, due_date, percentage_done, version_id, "
    "category_id, schedule_manually, parent_id, project_id, custom_fields, clear"
)


async def test_update_without_fields_does_not_call_api(tool_text):
    fake = _Client()
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text("update_work_package", fake, work_package_id=101)
    assert str(caught.value) == NOTHING_TO_UPDATE
    assert fake.calls == []


@pytest.mark.parametrize("version", VERSIONS)
async def test_update_reports_unrequested_status_change(version, tool_text):
    before = _recorded(version, "work_package")
    after = json.loads(json.dumps(before))
    after["_links"]["status"] = {"href": "/api/v3/statuses/999", "title": "Rejected"}
    result = await tool_text(
        "update_work_package",
        _Client(current=before, result=after),
        work_package_id=before["id"],
        subject="Renamed",
    )
    status = before["_links"]["status"]
    old_id = status["href"].rstrip("/").split("/")[-1]
    assert "⚠️ Also changed by OpenProject (not requested):\n" in result
    assert (
        f"  - status: {status['title']} (ID: {old_id}) → Rejected (ID: 999)\n" in result
    )


async def test_update_requested_fields_are_not_reported_as_side_effects(tool_text):
    before = {
        "_links": {"status": {"href": "/api/v3/statuses/1", "title": "New"}},
        "dueDate": None,
    }
    after = {
        "id": 1,
        "subject": "x",
        "_links": {"status": {"href": "/api/v3/statuses/7", "title": "In progress"}},
        "dueDate": "2026-12-10",
        "startDate": "2026-12-01",
    }
    result = await tool_text(
        "update_work_package",
        _Client(current=before, result=after),
        work_package_id=1,
        status_id=7,
    )
    assert "status:" not in result
    assert "  - due_date: none → 2026-12-10\n" in result
    assert "  - start_date: none → 2026-12-01\n" in result


@pytest.mark.parametrize("before, after", [(None, {}), ({}, None), ("x", {})])
def test_unrequested_changes_ignores_non_dicts(before, after):
    assert wp_mapping.updated_changes(before, after, set()) == []


def test_unrequested_changes_link_cleared_and_plain_value_removed():
    before = {
        "_links": {"assignee": {"href": "/api/v3/users/3", "title": "Ada"}},
        "percentageDone": 40,
    }
    after = {"_links": {"assignee": {"href": None}}, "percentageDone": None}
    assert wp_mapping.updated_changes(before, after, set()) == [
        FieldChange(field="assignee", before=Ref(id=3, name="Ada"), after=None),
        FieldChange(field="percentage_done", before=40, after=None),
    ]


async def test_update_failure_is_reported(tool_text):
    with pytest.raises(ToolError, match=r"^Conflict: ") as caught:
        await tool_text(
            "update_work_package",
            _Client(fail_with=OpenProjectAPIError(409, "409 Conflict")),
            work_package_id=1,
            subject="x",
        )
    assert str(caught.value) == "Conflict: Failed to update work package: 409 Conflict"


# --- delete ----------------------------------------------------------------------


async def test_delete(tool_text):
    fake = _Client(delete_ok=True)
    result = await tool_text("delete_work_package", fake, work_package_id=42)
    assert result.startswith("✅ Work package #42 deleted successfully\n")
    assert fake.calls[-1] == ("delete", 42)


async def test_delete_not_confirmed_is_reported(tool_text):
    fake = _Client(delete_ok=False)
    with pytest.raises(ToolError, match=r"^OpenProject error: ") as caught:
        await tool_text("delete_work_package", fake, work_package_id=42)
    assert str(caught.value) == "OpenProject error: Failed to delete work package #42"
    assert fake.calls[-1] == ("delete", 42)


# --- assigning, the parent, and `clear` through update_work_package (#142) --------
#
# The former assign/unassign and set/remove parent tools are update_work_package
# calls now; fields are emptied only through `clear`.

# clear value -> (update data key, API request body that empties it)
CLEARS = {
    "assignee": ("assignee_id", {"_links": {"assignee": {"href": None}}}),
    "parent": ("parent_id", {"_links": {"parent": {"href": None}}}),
    "version": ("version_id", {"_links": {"version": {"href": None}}}),
    "category": ("category_id", {"_links": {"category": {"href": None}}}),
    "start_date": ("startDate", {"startDate": None}),
    "due_date": ("dueDate", {"dueDate": None}),
    "description": ("description", {"description": {"raw": ""}}),
}

# clear value -> the update_work_package argument that sets the same field
SETS = {
    "assignee": {"assignee_id": 3},
    "parent": {"parent_id": 50},
    "version": {"version_id": 181},
    "category": {"category_id": 2},
    "start_date": {"start_date": "2026-11-02"},
    "due_date": {"due_date": "2026-11-20"},
    "description": {"description": "D"},
}


def _sent(fake):
    """The data of the one update call, after the read for the lock version."""
    assert [call[0] for call in fake.calls] == ["get", "update"]
    _, _, data, current = fake.calls[1]
    assert current is fake.current
    return data


def test_every_clear_value_has_a_payload_case():
    assert set(CLEARS) == set(SETS) == set(wp._CLEARED_KEYS)
    assert {name: key for name, (key, _) in CLEARS.items()} == wp._CLEARED_KEYS


@pytest.mark.parametrize("name", list(CLEARS))
def test_cleared_key_payload(name):
    key, body = CLEARS[name]
    assert WorkPackagesGateway._build_wp_payload({key: None}) == body


@pytest.mark.parametrize("name", list(CLEARS))
async def test_clear_sends_none_for_the_field(name, tool_text):
    key, body = CLEARS[name]
    fake = _Client()
    await tool_text("update_work_package", fake, work_package_id=101, clear=[name])
    data = _sent(fake)
    assert data == {key: None}
    assert WorkPackagesGateway._build_wp_payload(data) == body


async def test_clear_everything_at_once(tool_text):
    fake = _Client()
    await tool_text(
        "update_work_package", fake, work_package_id=101, clear=list(CLEARS)
    )
    assert WorkPackagesGateway._build_wp_payload(_sent(fake)) == {
        "_links": {
            "assignee": {"href": None},
            "version": {"href": None},
            "category": {"href": None},
            "parent": {"href": None},
        },
        "description": {"raw": ""},
        "startDate": None,
        "dueDate": None,
    }


async def test_clear_combines_with_other_fields(tool_text):
    fake = _Client()
    await tool_text(
        "update_work_package",
        fake,
        work_package_id=101,
        subject="S",
        assignee_id=3,
        clear=["parent", "due_date"],
    )
    assert _sent(fake) == {
        "subject": "S",
        "assignee_id": 3,
        "parent_id": None,
        "dueDate": None,
    }


@pytest.mark.parametrize("name", list(CLEARS))
async def test_field_both_set_and_cleared_is_invalid_input(name, tool_text):
    fake = _Client()
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text(
            "update_work_package", fake, work_package_id=101, **SETS[name], clear=[name]
        )
    assert str(caught.value) == (
        f"Invalid input: Failed to update work package: '{name}' is both set and "
        "in clear: pass a new value or clear it, not both"
    )
    assert fake.calls == []


@pytest.mark.parametrize("clear", [[], None])
async def test_empty_or_null_clear_changes_nothing(clear, tool_text):
    fake = _Client()
    await tool_text(
        "update_work_package", fake, work_package_id=101, subject="S", clear=clear
    )
    assert _sent(fake) == {"subject": "S"}


@pytest.mark.parametrize("clear", [[], None])
async def test_empty_or_null_clear_alone_is_no_update(clear, tool_text):
    fake = _Client()
    with pytest.raises(ToolError) as caught:
        await tool_text("update_work_package", fake, work_package_id=101, clear=clear)
    assert str(caught.value) == NOTHING_TO_UPDATE
    assert fake.calls == []


async def test_update_assigns_and_reports_the_assignee(tool_text):
    fake = _Client()
    result = await tool_text(
        "update_work_package", fake, work_package_id=101, assignee_id=3
    )
    data = _sent(fake)
    assert data == {"assignee_id": 3}
    assert WorkPackagesGateway._build_wp_payload(data) == {
        "_links": {"assignee": {"href": "/api/v3/users/3"}}
    }
    assert result.startswith("✅ Work package #101 updated successfully!")
    assert "**Assignee**: Ada Lovelace (ID: 3)\n" in result


async def test_update_unassigns_with_clear(tool_text):
    unassigned = dict(
        FULL_RESULT,
        _embedded={k: v for k, v in EMBEDDED.items() if k != "assignee"},
    )
    fake = _Client(result=unassigned)
    result = await tool_text(
        "update_work_package", fake, work_package_id=101, clear=["assignee"]
    )
    assert _sent(fake) == {"assignee_id": None}
    assert result.startswith("✅ Work package #101 updated successfully!")
    assert "**Assignee**: Unassigned\n" in result


async def test_update_sets_the_parent(tool_text):
    fake = _Client()
    result = await tool_text(
        "update_work_package", fake, work_package_id=102, parent_id=101
    )
    data = _sent(fake)
    assert data == {"parent_id": 101}
    assert fake.calls[1][1] == 102
    assert WorkPackagesGateway._build_wp_payload(data) == {
        "_links": {"parent": {"href": "/api/v3/work_packages/101"}}
    }
    assert result.startswith("✅ Work package #101 updated successfully!")


async def test_update_removes_the_parent_with_clear(tool_text):
    fake = _Client()
    await tool_text("update_work_package", fake, work_package_id=102, clear=["parent"])
    assert _sent(fake) == {"parent_id": None}


def _with_parent(work_package, parent_id):
    links = dict(work_package["_links"])
    links["parent"] = (
        {"href": f"/api/v3/work_packages/{parent_id}", "title": "Epic"}
        if parent_id
        else {"href": None}
    )
    return dict(work_package, _links=links)


@pytest.mark.parametrize(
    "kwargs, before_parent, after_parent",
    [({"parent_id": 50}, None, 50), ({"clear": ["parent"]}, 50, None)],
)
async def test_requested_parent_change_is_not_reported_as_side_effect(
    kwargs,
    before_parent,
    after_parent,
    tool_text,
):
    recorded = _recorded(VERSIONS[-1], "work_package")
    before = _with_parent(recorded, before_parent)
    after = _with_parent(recorded, after_parent)
    result = await tool_text(
        "update_work_package",
        _Client(current=before, result=after),
        work_package_id=recorded["id"],
        **kwargs,
    )
    assert "not requested" not in result


# --- the tool schema and the removed tools ---------------------------------------


async def test_clear_schema_lists_the_clearable_fields():
    tools = {t.name: t for t in await mcp.list_tools()}
    clear = tools["update_work_package"].parameters["properties"]["clear"]
    array = next(o for o in clear["anyOf"] if o.get("type") == "array")
    assert array["items"]["enum"] == [
        "assignee",
        "parent",
        "version",
        "category",
        "start_date",
        "due_date",
        "description",
    ]
    assert {"type": "null"} in clear["anyOf"]
    assert clear.get("default") is None
    assert "clear" not in tools["update_work_package"].parameters.get("required", [])


@pytest.mark.parametrize("tool", ["update_work_package", "create_work_package"])
async def test_parent_id_schema(tool):
    tools = {t.name: t for t in await mcp.list_tools()}
    parent = tools[tool].parameters["properties"]["parent_id"]
    assert {"type": "integer", "exclusiveMinimum": 0} in parent["anyOf"]
    assert "parent_id" not in tools[tool].parameters.get("required", [])


@pytest.mark.parametrize("name", ["assign_work_package", "unassign_work_package"])
async def test_removed_assign_tools_are_gone(name):
    assert await mcp.get_tool(name) is None
    assert not hasattr(wp, name)


# --- comments and activities -------------------------------------------------------


async def test_add_comment_passes_arguments_and_reports(tool_text):
    activity = {
        "id": 77,
        "comment": {"raw": "Done with alignment"},
        "internal": True,  # as OpenProject 16.1+ answer what they stored (#349)
        "createdAt": "2026-11-30T10:00:00.000Z",
        "_links": {"user": {"href": "/api/v3/users/3"}},
    }
    fake = _Client(result=activity)
    result = await tool_text(
        "add_work_package_comment",
        fake,
        work_package_id=101,
        comment="Done with alignment",
        internal=True,
    )
    assert fake.calls == [
        (
            "comment",
            {
                "work_package_id": 101,
                "comment": "Done with alignment",
                "internal": True,
            },
        )
    ]
    assert result == (
        "✅ Comment added to work package #101 successfully!\n\n"
        "**Activity ID**: 77\n"
        "**Kind**: comment\n"
        "**Internal**: Yes\n"
        "**Comment**: Done with alignment\n"
        "**Posted by**: Ada Lovelace (ID: 3)\n"
        "**Created**: 2026-11-30T10:00:00.000Z\n"
    )


async def test_add_comment_falls_back_to_input_whole(tool_text):
    long = "x" * 250
    result = await tool_text(
        "add_work_package_comment",
        _Client(result={"id": 31}),
        work_package_id=5,
        comment=long,
    )
    assert result == (
        "✅ Comment added to work package #5 successfully!\n\n"
        "**Activity ID**: 31\n"
        "**Kind**: comment\n"
        "**Internal**: No\n"
        f"**Comment**: {long}\n"
        "**Posted by**: Unknown\n"
        "**Created**: 2026-11-30T08:00:00.000Z\n"
    )


async def test_activities_empty(tool_text):
    assert (
        await tool_text(
            "list_work_package_activities",
            _Client(result={"_embedded": {"elements": []}}),
            work_package_id=5,
        )
        == "No activities found for work package #5."
    )


async def test_activities_listing(tool_text):
    activities = [
        {
            "id": 1,
            "_type": "Activity::Comment",
            "createdAt": "2026-11-29T09:00:00.000Z",
            "comment": {"raw": "y" * 160},
            "internal": True,
            "_links": {"user": {"href": "/api/v3/users/3"}},
        },
        {
            "id": 2,
            "_type": "Activity",
            "createdAt": "2026-11-30T09:00:00.000Z",
            "comment": {"raw": ""},
            "details": ["a", "b", "c", "d"],
        },
    ]
    result = await tool_text(
        "list_work_package_activities",
        _Client(result={"_embedded": {"elements": activities}}),
        work_package_id=5,
    )
    assert result == (
        "✅ Work Package #5 Activities (2):\n\n"
        "**Activity #1** - comment\n"
        "  By: Ada Lovelace (ID: 3)\n"
        "  Date: 2026-11-29T09:00:00.000Z\n"
        f"  Comment: {'y' * 160}\n"
        "  🔒 Internal comment\n"
        "\n"
        "**Activity #2** - changes\n"
        "  By: Unknown\n"
        "  Date: 2026-11-30T09:00:00.000Z\n"
        "  Changes:\n"
        "    - a\n"
        "    - b\n"
        "    - c\n"
        "    - d\n"
        "\n"
        "\n📄 **Pagination**: Showing 1-2 of 2 activities total: the whole list\n"
    )


async def test_activity_details_show_their_text(tool_text):
    """Details are Formattable objects in API v3; the tool shows their text (#93)."""
    activity = {
        "id": 3,
        "_type": "Activity",
        "createdAt": "2026-11-30T09:00:00.000Z",
        "details": [
            {
                "format": "custom",
                "raw": "Status changed from New to In progress",
                "html": "<strong>Status</strong> changed from <i>New</i> to <i>In progress</i>",
            }
        ],
    }
    result = await tool_text(
        "list_work_package_activities",
        _Client(result={"_embedded": {"elements": [activity]}}),
        work_package_id=5,
    )
    assert "    - Status changed from New to In progress\n" in result
    assert "'format'" not in result


def _formattable(raw):
    return {"format": "custom", "raw": raw, "html": f"<p>{raw}</p>"}


async def test_every_activity_detail_is_shown(tool_text):
    """Every change, not the first three (#277 area 7); a blank one has no
    text to give."""
    activity = {
        "id": 4,
        "_type": "Activity",
        "createdAt": "2026-11-30T09:00:00.000Z",
        "details": [_formattable(f"Change {i}") for i in range(1, 6)]
        + [_formattable("")],
    }
    result = await tool_text(
        "list_work_package_activities",
        _Client(result={"_embedded": {"elements": [activity]}}),
        work_package_id=5,
    )
    assert [line for line in result.splitlines() if line.startswith("    - ")] == [
        "    - Change 1",
        "    - Change 2",
        "    - Change 3",
        "    - Change 4",
        "    - Change 5",
    ]


async def test_plain_string_details_are_still_shown(tool_text):
    activity = {
        "id": 5,
        "_type": "Activity",
        "createdAt": "2026-11-30T09:00:00.000Z",
        "details": ["Subject changed"],
    }
    result = await tool_text(
        "list_work_package_activities",
        _Client(result={"_embedded": {"elements": [activity]}}),
        work_package_id=5,
    )
    assert "    - Subject changed\n" in result


# --- types / statuses / priorities ----------------------------------------------------


@pytest.mark.parametrize(
    "tool, expected",
    [
        ("list_types", "No work package types found."),
        ("list_statuses", "No statuses found."),
        ("list_priorities", "No priorities found."),
    ],
)
async def test_reference_lists_empty(tool_text, tool, expected):
    fake = _Client(result={"_embedded": {"elements": []}})
    assert await tool_text(tool, fake) == expected


async def test_list_types_passes_project(tool_text):
    fake = _Client(result={"_embedded": {"elements": []}})
    await tool_text("list_types", fake, project_id=98)
    assert fake.calls == [("types", 98, "projects")]  # the fake has no spec


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize(
    "tool, fixture, default_mark",
    [
        ("list_types", "types_collection", "  ✓ Enabled by default in new projects\n"),
        ("list_statuses", "statuses_collection", "  ✓ Default status\n"),
        ("list_priorities", "priorities_collection", "  ✓ Default priority\n"),
    ],
)
async def test_reference_lists_from_recorded_responses(
    tool_text, version, tool, fixture, default_mark
):
    body = _recorded(version, fixture)
    result = await tool_text(tool, _Client(result=body))
    elements = body["_embedded"]["elements"]
    assert result.count("- **") == len(elements)
    for element in elements:
        assert f"- **{element['name']}** (ID: {element['id']})\n" in result
    assert result.count(default_mark) == sum(1 for e in elements if e.get("isDefault"))
    if tool == "list_statuses":
        assert result.count("  ✓ Closed status\n") == sum(
            1 for e in elements if e.get("isClosed")
        )
    if tool == "list_types":
        assert result.count("  ✓ Milestone\n") == sum(
            1 for e in elements if e.get("isMilestone")
        )


# --- get_work_package_allowed_values: remaining branches ---------------------------


class _FormClient:
    def __init__(self, form, fail=False):
        self.form = form
        self.fail = fail
        self.form_calls = []

    async def get_work_package(self, wp_id):
        if self.fail:
            raise OpenProjectAPIError(404, "404 Not Found")
        return {"_links": {"status": {"href": "/api/v3/statuses/1", "title": "New"}}}

    async def get_work_package_form(self, wp_id, changes, current=None):
        self.form_calls.append(dict(changes))
        return self.form


async def test_allowed_values_requires_a_target(tool_text):
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text("get_work_package_allowed_values", _FormClient({}))
    assert str(caught.value) == (
        "Invalid input: Failed to get allowed values: pass work_package_id, or "
        "project_id for a new work package"
    )


async def test_allowed_values_status_preview_plain_values_and_bare_errors(tool_text):
    form = {
        "_embedded": {
            "payload": {
                "_links": {
                    "status": {"href": "/api/v3/statuses/7", "title": "In progress"}
                }
            },
            "schema": {
                "status": {"type": "Status", "name": "Status", "writable": True},
                "scheduleMode": {
                    "type": "String",
                    "name": "Schedule mode",
                    "writable": True,
                    "allowedValues": ["manual", "automatic"],
                },
            },
            "validationErrors": {
                "status": {
                    "_embedded": {
                        "errors": [
                            {"message": "Status is invalid."},
                            {"_embedded": {"details": {"attribute": "status"}}},
                        ]
                    }
                },
                "base": "not an object",
            },
        }
    }
    fake = _FormClient(form)
    result = await tool_text(
        "get_work_package_allowed_values",
        fake,
        work_package_id=5,
        status_id=7,
        fields="status,scheduleMode",
    )
    assert fake.form_calls == [{"status_id": 7}]
    assert "with proposed changes: status_id=7" in result
    assert (
        "New (ID: 1) → **In progress (ID: 7)** after the change (allowed statuses below"
        in result
    )
    assert "  Allowed (2): manual, automatic\n" in result
    assert "  - status: Status is invalid.\n" in result
    assert "  - status: Invalid value (attribute: status)\n" in result
    assert "  - base: Invalid value\n" in result


async def test_allowed_values_failure_is_reported(tool_text):
    with pytest.raises(ToolError, match=r"^Not found: ") as caught:
        await tool_text(
            "get_work_package_allowed_values",
            _FormClient({}, fail=True),
            work_package_id=5,
        )
    assert str(caught.value) == (
        "Not found: Failed to get allowed values: 404 Not Found"
    )


# --- every tool here reports unexpected failures as an error ----------------------
#


@pytest.mark.parametrize(
    "tool, arguments, prefix",
    [
        (
            "create_work_package",
            {"project_id": 1, "subject": "s", "type_id": 1},
            "Failed to create work package",
        ),
        (
            "delete_work_package",
            {"work_package_id": 1},
            "Failed to delete work package",
        ),
        ("list_types", {}, "Failed to list work package types"),
        ("list_statuses", {}, "Failed to list work package statuses"),
        ("list_priorities", {}, "Failed to list work package priorities"),
        (
            "update_work_package",
            {"work_package_id": 1, "clear": ["assignee"]},
            "Failed to update work package",
        ),
        (
            "add_work_package_comment",
            {"work_package_id": 1, "comment": "c"},
            "Failed to add comment",
        ),
        (
            "list_work_package_activities",
            {"work_package_id": 1},
            "Failed to list activities",
        ),
    ],
)
async def test_api_failure_is_reported(tool_text, tool, arguments, prefix):
    fake = _Client(fail_with=RuntimeError("boom"))
    with pytest.raises(ToolError, match=r"^Internal error: ") as caught:
        await tool_text(tool, fake, **arguments)
    assert str(caught.value) == f"Internal error: {prefix}: boom"


# --- the update answer shows every field, set or cleared, as it is now (#175) ----
#
# Every field has a line, an empty one too, so a field the call cleared or
# that OpenProject didn't store reads as it is now, as the result publishes
# it (#277 area 8: the text no longer echoes what the call sent).


def _stored(**fields):
    """A work package as OpenProject returns it after an update."""
    return {
        "id": 8328,
        "subject": "A2",
        "startDate": None,
        "dueDate": None,
        "scheduleManually": True,
        "_links": {"parent": {"href": None}, "assignee": {"href": None}},
        **fields,
    }


async def test_update_shows_the_new_parent(tool_text):
    after = _stored(
        _links={"parent": {"href": "/api/v3/work_packages/8325", "title": "Phase A"}}
    )
    result = await tool_text(
        "update_work_package",
        _Client(current=_stored(), result=after),
        work_package_id=8328,
        parent_id=8325,
    )
    assert "**Parent**: #8325 Phase A\n" in result
    assert "parent:" not in result  # requested: not a side effect


async def test_update_shows_a_removed_parent_as_none(tool_text):
    before = _stored(
        _links={"parent": {"href": "/api/v3/work_packages/8325", "title": "Phase A"}}
    )
    result = await tool_text(
        "update_work_package",
        _Client(current=before, result=_stored()),
        work_package_id=8328,
        clear=["parent"],
    )
    assert "**Parent**: none (top-level, or one you can't see)\n" in result


async def test_update_gives_the_description_whole(tool_text):
    long_text = "First line.\n\n" + "word " * 100
    after = _stored(description={"raw": long_text})
    result = await tool_text(
        "update_work_package",
        _Client(current=_stored(), result=after),
        work_package_id=8328,
        description=long_text,
    )
    assert f"\n**Description**:\n{long_text}\n\n**Progress**" in result


async def test_update_shows_a_cleared_description_as_none(tool_text):
    before = _stored(description={"raw": "Old text"})
    after = _stored(description={"format": "markdown", "raw": ""})
    result = await tool_text(
        "update_work_package",
        _Client(current=before, result=after),
        work_package_id=8328,
        clear=["description"],
    )
    assert "**Description**: none\n" in result


async def test_update_shows_an_untouched_description_too(tool_text):
    after = _stored(description={"raw": "Kept"})
    result = await tool_text(
        "update_work_package",
        _Client(current=after, result=after),
        work_package_id=8328,
        subject="A2",
    )
    assert "\n**Description**:\nKept\n" in result


async def test_update_shows_cleared_dates_and_version_as_unset(tool_text):
    before = _stored(
        startDate="2026-12-01",
        dueDate="2026-12-04",
        _links={"version": {"href": "/api/v3/versions/3", "title": "R1"}},
    )
    after = _stored(_links={"version": {"href": None}})
    result = await tool_text(
        "update_work_package",
        _Client(current=before, result=after),
        work_package_id=8328,
        clear=["start_date", "due_date", "version"],
    )
    assert "**Version**: none\n" in result
    assert "**Start Date**: not set\n**Due Date**: not set\n" in result
    assert "Also changed" not in result


async def test_update_shows_only_the_date_that_was_cleared(tool_text):
    before = _stored(startDate="2026-12-01", dueDate="2026-12-04")
    after = _stored(startDate="2026-12-01")
    result = await tool_text(
        "update_work_package",
        _Client(current=before, result=after),
        work_package_id=8328,
        clear=["due_date"],
    )
    assert "**Start Date**: 2026-12-01\n**Due Date**: not set\n" in result


async def test_update_shows_custom_fields(tool_text):
    after = _stored(
        customField4="abc",
        _links={"customField2": {"href": "/api/v3/users/3", "title": "Ada"}},
    )
    result = await tool_text(
        "update_work_package",
        _Client(current=_stored(), result=after),
        work_package_id=8328,
        custom_fields={
            "customField4": "abc",
            "customField2": {"href": "/api/v3/users/3"},
        },
    )
    assert "**customField2**: Ada (ID: 3)\n**customField4**: abc\n" in result


async def test_update_shows_boolean_custom_fields_as_yes_no(tool_text):
    after = _stored(customField5=True, customField6=False)
    result = await tool_text(
        "update_work_package",
        _Client(current=_stored(), result=after),
        work_package_id=8328,
        custom_fields={"customField5": True, "customField6": False},
    )
    # Not Python's True/False (#194); False is a value, not "cleared".
    assert "**customField5**: Yes\n**customField6**: No\n" in result


async def test_update_shows_long_text_and_multi_value_custom_fields(tool_text):
    # A long-text custom field comes back formattable, a multi-value one as
    # a list of links (seen on 17.9.8; 15, 16 and 18 not checked).
    after = _stored(
        customField7={"format": "markdown", "raw": "hello", "html": "<p>hello</p>"},
        _links={
            "customField8": [
                {"href": "/api/v3/custom_options/3", "title": "Alpha"},
                {"href": "/api/v3/custom_options/4", "title": "Beta"},
            ]
        },
    )
    result = await tool_text(
        "update_work_package",
        _Client(current=_stored(), result=after),
        work_package_id=8328,
        custom_fields={
            "customField7": {"raw": "hello"},
            "customField8": [
                {"href": "/api/v3/custom_options/3"},
                {"href": "/api/v3/custom_options/4"},
            ],
        },
    )
    assert "**customField7**: hello\n" in result
    assert "**customField8**: Alpha (ID: 3), Beta (ID: 4)\n" in result
    assert "didn't store it" not in result


async def test_update_shows_cleared_custom_fields_as_none(tool_text):
    after = _stored(
        customField7={"format": "markdown", "raw": "", "html": ""},
        _links={"customField8": [], "customField2": {"href": None}},
    )
    result = await tool_text(
        "update_work_package",
        _Client(current=_stored(), result=after),
        work_package_id=8328,
        custom_fields={
            "customField2": {"href": None},
            "customField7": {"raw": ""},
            "customField8": [],
        },
    )
    assert (
        "**customField2**: none\n**customField7**: none\n**customField8**: none\n"
    ) in result


async def test_update_shows_a_custom_field_not_stored_as_empty(tool_text):
    result = await tool_text(
        "update_work_package",
        _Client(current=_stored(), result=_stored()),
        work_package_id=8328,
        custom_fields={"customField7": {"raw": "hello"}},
    )
    assert "**customField7**: none\n" in result


async def test_create_shows_multi_value_custom_fields(tool_text):
    created = _stored(
        _links={
            "customField8": [{"href": "/api/v3/users/5", "title": "Ada"}],
        }
    )
    result = await tool_text(
        "create_work_package",
        _Client(result=created),
        project_id=1,
        subject="A2",
        type_id=1,
        custom_fields={"customField8": [{"href": "/api/v3/users/5"}]},
    )
    assert "**customField8**: Ada (ID: 5)\n" in result


async def test_update_reports_a_scheduling_mode_change_it_did_not_ask_for(
    tool_text,
):
    after = _stored(
        scheduleManually=False,
        _links={"parent": {"href": "/api/v3/work_packages/8325", "title": "Phase A"}},
    )
    result = await tool_text(
        "update_work_package",
        _Client(current=_stored(), result=after),
        work_package_id=8328,
        parent_id=8325,
    )
    # As the rescheduling report gives the scheduling mode (#277 areas 8, 9).
    assert "  - schedule_manually: true → false\n" in result
    assert "**Scheduling mode**: automatic" in result


async def test_update_requested_scheduling_mode_is_not_a_side_effect(tool_text):
    after = _stored(scheduleManually=False)
    result = await tool_text(
        "update_work_package",
        _Client(current=_stored(), result=after),
        work_package_id=8328,
        schedule_manually=False,
    )
    assert "Also changed" not in result
    assert "not applied" not in result


async def test_update_says_when_automatic_scheduling_was_not_applied(tool_text):
    # OpenProject 15+: 200, but a work package without predecessors or
    # children stays in manual scheduling.
    result = await tool_text(
        "update_work_package",
        _Client(current=_stored(), result=_stored()),
        work_package_id=8328,
        schedule_manually=False,
    )
    assert "**Scheduling mode**: manual" in result
    assert (
        "\n⚠️ schedule_manually=false was not applied: OpenProject kept manual "
        "scheduling. On OpenProject 15 and later, only a work package with "
        "predecessors or children is scheduled automatically.\n"
    ) in result


async def test_update_says_when_manual_scheduling_was_not_applied(tool_text):
    after = _stored(scheduleManually=False)
    result = await tool_text(
        "update_work_package",
        _Client(current=after, result=after),
        work_package_id=8328,
        schedule_manually=True,
    )
    assert "schedule_manually=true was not applied" in result


def test_unrequested_changes_report_a_milestone_date():
    before = {"date": "2026-12-21", "_links": {}}
    after = {"date": "2026-12-28", "_links": {}}
    assert wp_mapping.updated_changes(before, after, set()) == [
        FieldChange(field="date", before=date(2026, 12, 21), after=date(2026, 12, 28))
    ]
    assert wp_mapping.updated_changes(before, after, {"dueDate"}) == []
