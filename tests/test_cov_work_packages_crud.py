"""Write tools and reference listings in openproject_mcp/tools/work_packages.py. Network-free.

create/update/delete, assign/unassign, comments and activities, list_types /
list_statuses / list_priorities (also against real recorded responses), and
the remaining branches of get_work_package_allowed_values and the
unrequested-change report.
"""

import json
from pathlib import Path

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.tools import work_packages as wp

CONTRACT = Path(__file__).resolve().parent / "contract" / "fixtures"
VERSIONS = sorted((d.name for d in CONTRACT.iterdir() if d.is_dir()), key=int)


def _recorded(version, name):
    return json.loads((CONTRACT / version / f"{name}.json").read_text())["body"]


EMBEDDED = {
    "project": {"id": 98, "name": "CS Tasks"},
    "type": {"id": 1, "name": "Task"},
    "status": {"id": 7, "name": "In progress"},
    "priority": {"id": 9, "name": "High"},
    "assignee": {"id": 3, "name": "Ada Lovelace"},
}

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

    def __init__(self, result=None, current=None, fail_with=None, delete_ok=True):
        self.result = FULL_RESULT if result is None else result
        self.current = current if current is not None else {"id": 101, "_links": {}}
        self.fail_with = fail_with
        self.delete_ok = delete_ok
        self.calls = []

    def _maybe_fail(self):
        if self.fail_with:
            raise self.fail_with

    async def create_work_package(self, data):
        self.calls.append(("create", data))
        self._maybe_fail()
        return self.result

    async def get_work_package(self, wp_id):
        self.calls.append(("get", wp_id))
        self._maybe_fail()
        return self.current

    async def update_work_package(self, wp_id, data, current=None):
        self.calls.append(("update", wp_id, dict(data), current))
        self._maybe_fail()
        return self.result

    async def delete_work_package(self, wp_id):
        self.calls.append(("delete", wp_id))
        self._maybe_fail()
        return self.delete_ok

    async def add_work_package_comment(self, **kwargs):
        self.calls.append(("comment", kwargs))
        self._maybe_fail()
        return self.result

    async def get_work_package_activities(self, wp_id):
        self.calls.append(("activities", wp_id))
        self._maybe_fail()
        return self.result

    async def get_types(self, project_id=None):
        self.calls.append(("types", project_id))
        self._maybe_fail()
        return self.result

    async def get_statuses(self):
        self._maybe_fail()
        return self.result

    async def get_priorities(self):
        self._maybe_fail()
        return self.result


def _use(monkeypatch, fake):
    monkeypatch.setattr(wp, "get_client", lambda: fake)
    return fake


# --- create_work_package ---------------------------------------------------------


async def test_create_sends_all_fields(monkeypatch):
    fake = _use(monkeypatch, _Client())
    result = await wp.create_work_package.fn(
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
                "customField4": "abc",
            },
        )
    ]
    assert result == (
        "✅ Work package #101 created successfully!\n\n"
        "**Subject**: Calibrate laser module\n"
        "**Type**: Task\n"
        "**Status**: In progress\n"
        "**Priority**: High\n"
        "**Assignee**: Ada Lovelace\n"
        "**Start Date**: 2026-11-02\n"
        "**Due Date**: 2026-11-20\n"
    )


async def test_create_minimal(monkeypatch):
    fake = _use(monkeypatch, _Client(result={"id": 5, "subject": "Bare"}))
    result = await wp.create_work_package.fn(project_id=1, subject="Bare", type_id=2)
    assert fake.calls == [("create", {"project": 1, "subject": "Bare", "type": 2})]
    assert result == "✅ Work package #5 created successfully!\n\n**Subject**: Bare\n"


@pytest.mark.parametrize("version", VERSIONS)
async def test_create_output_from_recorded_response(monkeypatch, version):
    body = _recorded(version, "work_package_created")
    _use(monkeypatch, _Client(result=body))
    result = await wp.create_work_package.fn(
        project_id=1, subject=body["subject"], type_id=1
    )
    assert result.startswith(f"✅ Work package #{body['id']} created successfully!")
    assert f"**Type**: {body['_embedded']['type']['name']}\n" in result
    assert f"**Status**: {body['_embedded']['status']['name']}\n" in result
    assert f"**Priority**: {body['_embedded']['priority']['name']}\n" in result


# --- update_work_package -------------------------------------------------------


async def test_update_sends_every_provided_field(monkeypatch):
    fake = _use(monkeypatch, _Client())
    await wp.update_work_package.fn(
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


async def test_update_output_lists_resulting_fields(monkeypatch):
    _use(monkeypatch, _Client(current=dict(FULL_RESULT, subject="Old subject")))
    result = await wp.update_work_package.fn(
        work_package_id=101, subject="Calibrate laser module"
    )
    assert result == (
        "✅ Work package #101 updated successfully!\n\n"
        "**Subject**: Calibrate laser module\n"
        "**Project**: CS Tasks (ID: 98)\n"
        "**Type**: Task\n"
        "**Status**: In progress\n"
        "**Priority**: High\n"
        "**Assignee**: Ada Lovelace\n"
        "**Start Date**: 2026-11-02\n"
        "**Due Date**: 2026-11-20\n"
        "**Progress**: 40%\n"
    )


async def test_update_without_fields_does_not_call_api(monkeypatch):
    fake = _use(monkeypatch, _Client())
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await wp.update_work_package.fn(work_package_id=101)
    assert str(caught.value) == "Invalid input: No fields provided to update"
    assert fake.calls == []


@pytest.mark.parametrize("version", VERSIONS)
async def test_update_reports_unrequested_status_change(monkeypatch, version):
    before = _recorded(version, "work_package")
    after = json.loads(json.dumps(before))
    after["_links"]["status"] = {"href": "/api/v3/statuses/999", "title": "Rejected"}
    _use(monkeypatch, _Client(current=before, result=after))
    result = await wp.update_work_package.fn(
        work_package_id=before["id"], subject="Renamed"
    )
    status = before["_links"]["status"]
    old_id = status["href"].rstrip("/").split("/")[-1]
    assert "⚠️ Also changed by OpenProject (not requested):\n" in result
    assert (
        f"  - status: {status['title']} (ID: {old_id}) → Rejected (ID: 999)\n" in result
    )


async def test_update_requested_fields_are_not_reported_as_side_effects(monkeypatch):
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
    _use(monkeypatch, _Client(current=before, result=after))
    result = await wp.update_work_package.fn(work_package_id=1, status_id=7)
    assert "status:" not in result
    assert "  - dueDate: none → 2026-12-10\n" in result
    assert "  - startDate: none → 2026-12-01\n" in result


@pytest.mark.parametrize("before, after", [(None, {}), ({}, None), ("x", {})])
def test_unrequested_changes_ignores_non_dicts(before, after):
    assert wp._unrequested_changes(before, after, set()) == []


def test_unrequested_changes_link_cleared_and_plain_value_removed():
    before = {
        "_links": {"assignee": {"href": "/api/v3/users/3", "title": "Ada"}},
        "percentageDone": 40,
    }
    after = {"_links": {"assignee": {"href": None}}, "percentageDone": None}
    assert wp._unrequested_changes(before, after, set()) == [
        "assignee: Ada (ID: 3) → none",
        "percentageDone: 40 → none",
    ]


async def test_update_failure_is_reported(monkeypatch):
    _use(monkeypatch, _Client(fail_with=OpenProjectAPIError(409, "409 Conflict")))
    with pytest.raises(ToolError, match=r"^Conflict: ") as caught:
        await wp.update_work_package.fn(work_package_id=1, subject="x")
    assert str(caught.value) == "Conflict: Failed to update work package: 409 Conflict"


# --- delete ----------------------------------------------------------------------


async def test_delete(monkeypatch):
    fake = _use(monkeypatch, _Client(delete_ok=True))
    result = await wp.delete_work_package.fn(work_package_id=42)
    assert result == "✅ Work package #42 deleted successfully"
    assert fake.calls == [("delete", 42)]


async def test_delete_not_confirmed_is_reported(monkeypatch):
    # FAILS against the #139 production code (left failing on purpose): the
    # ToolError raised for a falsy delete result is caught by the tool's own
    # `except Exception` and wrapped a second time, giving
    # "OpenProject error: Failed to delete work package: OpenProject error:
    # Failed to delete work package #42".
    fake = _use(monkeypatch, _Client(delete_ok=False))
    with pytest.raises(ToolError, match=r"^OpenProject error: ") as caught:
        await wp.delete_work_package.fn(work_package_id=42)
    assert str(caught.value) == "OpenProject error: Failed to delete work package #42"
    assert fake.calls == [("delete", 42)]


# --- assign / unassign -----------------------------------------------------------


async def test_assign_sends_assignee_and_reports(monkeypatch):
    fake = _use(monkeypatch, _Client())
    result = await wp.assign_work_package.fn(work_package_id=101, assignee_id=3)
    assert fake.calls == [("update", 101, {"assignee_id": 3}, None)]
    assert result == (
        "✅ Work package #101 assigned successfully!\n\n"
        "**Subject**: Calibrate laser module\n"
        "**Assigned to**: Ada Lovelace\n"
        "**Type**: Task\n"
        "**Status**: In progress\n"
        "**Priority**: High\n"
        "**Due Date**: 2026-11-20\n"
    )


async def test_assign_minimal_result(monkeypatch):
    _use(monkeypatch, _Client(result={"id": 9, "subject": "S"}))
    result = await wp.assign_work_package.fn(work_package_id=9, assignee_id=3)
    assert result == "✅ Work package #9 assigned successfully!\n\n**Subject**: S\n"


async def test_unassign_sends_null_assignee(monkeypatch):
    fake = _use(monkeypatch, _Client())
    result = await wp.unassign_work_package.fn(work_package_id=101)
    assert fake.calls == [("update", 101, {"assignee_id": None}, None)]
    assert result == (
        "✅ Work package #101 unassigned successfully!\n\n"
        "**Subject**: Calibrate laser module\n"
        "**Assigned to**: Unassigned\n"
        "**Type**: Task\n"
        "**Status**: In progress\n"
    )


# --- comments and activities -------------------------------------------------------


async def test_add_comment_passes_arguments_and_reports(monkeypatch):
    activity = {
        "id": 77,
        "comment": {"raw": "Done with alignment"},
        "createdAt": "2026-11-30T10:00:00Z",
        "_links": {"user": {"href": "/api/v3/users/3", "title": "Ada Lovelace"}},
    }
    fake = _use(monkeypatch, _Client(result=activity))
    result = await wp.add_work_package_comment.fn(
        work_package_id=101, comment="Done with alignment", internal=True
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
        "**Internal**: Yes\n"
        "**Comment**: Done with alignment\n"
        "**Posted by**: Ada Lovelace\n"
        "**Created**: 2026-11-30T10:00:00Z\n"
    )


async def test_add_comment_falls_back_to_input_and_truncates(monkeypatch):
    _use(monkeypatch, _Client(result={}))
    long = "x" * 250
    result = await wp.add_work_package_comment.fn(work_package_id=5, comment=long)
    assert result == (
        "✅ Comment added to work package #5 successfully!\n\n"
        "**Activity ID**: N/A\n"
        "**Internal**: No\n"
        f"**Comment**: {'x' * 200}...\n"
    )


async def test_activities_empty(monkeypatch):
    _use(monkeypatch, _Client(result={"_embedded": {"elements": []}}))
    assert (
        await wp.list_work_package_activities.fn(work_package_id=5)
        == "No activities found for work package #5."
    )


async def test_activities_listing(monkeypatch):
    activities = [
        {
            "id": 1,
            "_type": "Activity::Comment",
            "createdAt": "2026-11-29T09:00:00Z",
            "comment": {"raw": "y" * 160},
            "internal": True,
            "_links": {"user": {"title": "Ada Lovelace"}},
        },
        {
            "id": 2,
            "_type": "Activity",
            "createdAt": "2026-11-30T09:00:00Z",
            "comment": {"raw": ""},
            "details": ["a", "b", "c", "d"],
        },
    ]
    _use(monkeypatch, _Client(result={"_embedded": {"elements": activities}}))
    result = await wp.list_work_package_activities.fn(work_package_id=5)
    assert result == (
        "✅ Work Package #5 Activities (2):\n\n"
        "**Activity #1** - Activity::Comment\n"
        "  By: Ada Lovelace\n"
        "  Date: 2026-11-29T09:00:00Z\n"
        f"  Comment: {'y' * 150}...\n"
        "  🔒 Internal comment\n"
        "\n"
        "**Activity #2** - Activity\n"
        "  By: Unknown\n"
        "  Date: 2026-11-30T09:00:00Z\n"
        "  Changes:\n"
        "    - a\n"
        "    - b\n"
        "    - c\n"
        "    - ... and 1 more\n"
        "\n"
    )


async def test_activity_details_show_their_text(monkeypatch):
    """Details are Formattable objects in API v3; the tool shows their text (#93)."""
    activity = {
        "id": 3,
        "_type": "Activity",
        "createdAt": "2026-11-30T09:00:00Z",
        "details": [
            {
                "format": "custom",
                "raw": "Status changed from New to In progress",
                "html": "<strong>Status</strong> changed from <i>New</i> to <i>In progress</i>",
            }
        ],
    }
    _use(monkeypatch, _Client(result={"_embedded": {"elements": [activity]}}))
    result = await wp.list_work_package_activities.fn(work_package_id=5)
    assert "    - Status changed from New to In progress\n" in result
    assert "'format'" not in result


def _formattable(raw):
    return {"format": "custom", "raw": raw, "html": f"<p>{raw}</p>"}


async def test_activity_details_beyond_three_are_counted(monkeypatch):
    activity = {
        "id": 4,
        "_type": "Activity",
        "createdAt": "2026-11-30T09:00:00Z",
        "details": [_formattable(f"Change {i}") for i in range(1, 6)]
        + [_formattable("")],
    }
    _use(monkeypatch, _Client(result={"_embedded": {"elements": [activity]}}))
    result = await wp.list_work_package_activities.fn(work_package_id=5)
    assert [line for line in result.splitlines() if line.startswith("    - ")] == [
        "    - Change 1",
        "    - Change 2",
        "    - Change 3",
        "    - ... and 3 more",
    ]


async def test_plain_string_details_are_still_shown(monkeypatch):
    activity = {"id": 5, "_type": "Activity", "details": ["Subject changed"]}
    _use(monkeypatch, _Client(result={"_embedded": {"elements": [activity]}}))
    result = await wp.list_work_package_activities.fn(work_package_id=5)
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
async def test_reference_lists_empty(monkeypatch, tool, expected):
    _use(monkeypatch, _Client(result={"_embedded": {"elements": []}}))
    assert await getattr(wp, tool).fn() == expected


async def test_list_types_passes_project(monkeypatch):
    fake = _use(monkeypatch, _Client(result={"_embedded": {"elements": []}}))
    await wp.list_types.fn(project_id=98)
    assert fake.calls == [("types", 98)]


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize(
    "tool, fixture, default_mark",
    [
        ("list_types", "types_collection", "  ✓ Default type\n"),
        ("list_statuses", "statuses_collection", "  ✓ Default status\n"),
        ("list_priorities", "priorities_collection", "  ✓ Default priority\n"),
    ],
)
async def test_reference_lists_from_recorded_responses(
    monkeypatch, version, tool, fixture, default_mark
):
    body = _recorded(version, fixture)
    _use(monkeypatch, _Client(result=body))
    result = await getattr(wp, tool).fn()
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


async def test_allowed_values_requires_a_target(monkeypatch):
    _use(monkeypatch, _FormClient({}))
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await wp.get_work_package_allowed_values.fn()
    assert str(caught.value) == (
        "Invalid input: Provide work_package_id, or project_id for a new work package"
    )


async def test_allowed_values_status_preview_plain_values_and_bare_errors(monkeypatch):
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
    fake = _use(monkeypatch, _FormClient(form))
    result = await wp.get_work_package_allowed_values.fn(
        work_package_id=5, status_id=7, fields="status,scheduleMode"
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


async def test_allowed_values_failure_is_reported(monkeypatch):
    _use(monkeypatch, _FormClient({}, fail=True))
    with pytest.raises(ToolError, match=r"^Not found: ") as caught:
        await wp.get_work_package_allowed_values.fn(work_package_id=5)
    assert str(caught.value) == (
        "Not found: Failed to get allowed values: 404 Not Found"
    )


# --- every tool here reports unexpected failures as an error ----------------------
#
# The delete_work_package case FAILS against the #139 production code (left
# failing on purpose): delete_work_package hard-codes the "OpenProject error"
# category in its `except Exception`, so a RuntimeError comes out as
# "OpenProject error" instead of "Internal error" (and a NotFound / AuthError
# from the API would likewise lose its "Not found" / "Access denied" category).


@pytest.mark.parametrize(
    "call, prefix",
    [
        (
            lambda: wp.create_work_package.fn(project_id=1, subject="s", type_id=1),
            "Failed to create work package",
        ),
        (
            lambda: wp.delete_work_package.fn(work_package_id=1),
            "Failed to delete work package",
        ),
        (lambda: wp.list_types.fn(), "Failed to list work package types"),
        (lambda: wp.list_statuses.fn(), "Failed to list work package statuses"),
        (lambda: wp.list_priorities.fn(), "Failed to list work package priorities"),
        (
            lambda: wp.assign_work_package.fn(work_package_id=1, assignee_id=2),
            "Failed to assign work package",
        ),
        (
            lambda: wp.unassign_work_package.fn(work_package_id=1),
            "Failed to unassign work package",
        ),
        (
            lambda: wp.add_work_package_comment.fn(work_package_id=1, comment="c"),
            "Failed to add comment",
        ),
        (
            lambda: wp.list_work_package_activities.fn(work_package_id=1),
            "Failed to list activities",
        ),
    ],
)
async def test_api_failure_is_reported(monkeypatch, call, prefix):
    _use(monkeypatch, _Client(fail_with=RuntimeError("boom")))
    with pytest.raises(ToolError, match=r"^Internal error: ") as caught:
        await call()
    assert str(caught.value) == f"Internal error: {prefix}: boom"
