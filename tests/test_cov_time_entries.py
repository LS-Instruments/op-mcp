"""Time entry write tools and failure paths. Network-free.

Complements tests/test_time_entry_hours.py (listing, duration parsing) and
tests/test_create_time_entry_user.py (user attribution).
"""

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError

# A write's answer, as OpenProject 16-18 send it (15 has no entity): the
# work package, user and activity both linked, the link's title naming them,
# and embedded (tests/contract/fixtures/*/time_entry_created.json).
WORK_PACKAGE_LINK = {
    "href": "/api/v3/work_packages/101",
    "title": "Calibrate laser module",
}
ENTRY = {
    "_type": "TimeEntry",
    "id": 501,
    "ongoing": False,
    "hours": "PT1H30M",
    "spentOn": "2026-11-03",
    "comment": {"format": "plain", "raw": "Alignment", "html": "<p>Alignment</p>"},
    "_embedded": {
        "workPackage": {"id": 101, "subject": "Calibrate laser module"},
        "activity": {"id": 3, "name": "Development"},
        "user": {"id": 3, "name": "Ada Lovelace"},
    },
    "_links": {
        "self": {"href": "/api/v3/time_entries/501"},
        "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
        "entity": {**WORK_PACKAGE_LINK, "displayId": "101"},
        "workPackage": WORK_PACKAGE_LINK,
        "user": {"href": "/api/v3/users/3", "title": "Ada Lovelace"},
        "activity": {
            "href": "/api/v3/time_entries/activities/3",
            "title": "Development",
        },
    },
}


class _Client:
    def __init__(self, result=ENTRY, fail_with=None, delete_ok=True):
        self.result = result
        self.fail_with = fail_with
        self.delete_ok = delete_ok
        self.calls = []

    def _maybe_fail(self):
        if self.fail_with:
            raise self.fail_with

    async def get_time_entries(self, filters=None):
        self.calls.append(("list", filters))
        self._maybe_fail()
        return {"_embedded": {"elements": []}}

    async def create_time_entry(self, data):
        self.calls.append(("create", dict(data)))
        self._maybe_fail()
        return self.result

    async def update_time_entry(self, time_entry_id, data):
        self.calls.append(("update", time_entry_id, dict(data)))
        self._maybe_fail()
        return self.result

    async def delete_time_entry(self, time_entry_id):
        self.calls.append(("delete", time_entry_id))
        self._maybe_fail()
        return self.delete_ok

    async def get_time_entry_activities(self, work_package_id=None, project_id=None):
        self.calls.append(("activities", work_package_id, project_id))
        self._maybe_fail()
        return []


async def test_create_sends_payload_and_reports_details(tool_text):
    fake = _Client()
    result = await tool_text(
        "create_time_entry",
        fake,
        work_package_id=101,
        hours=1.5,
        spent_on="2026-11-03",
        activity_id=3,
        comment="Alignment",
    )
    assert fake.calls == [
        (
            "create",
            {
                "work_package_id": 101,
                "hours": "1.5",
                "spent_on": "2026-11-03",
                "activity_id": 3,
                "comment": "Alignment",
            },
        )
    ]
    assert result.startswith("✅ Time entry created successfully!\n\n**ID**: #501\n")
    assert "**Date**: 2026-11-03\n" in result
    assert result.endswith(
        "**Work Package**: Calibrate laser module\n"
        "**Activity**: Development\n"
        "**User**: Ada Lovelace\n"
        "**Comment**: Alignment\n"
    )


async def test_create_minimal_result(tool_text):
    result = await tool_text(
        "create_time_entry",
        _Client(result={"id": 4}),
        work_package_id=1,
        hours=2,
        spent_on="2026-11-03",
        activity_id=3,
    )
    assert result == (
        "✅ Time entry created successfully!\n\n**ID**: #4\n**Hours**: 0.0\n**Date**: N/A\n"
    )


@pytest.mark.parametrize("tool", ["create", "update"])
async def test_write_tools_show_hours_as_a_number(tool_text, tool):
    if tool == "create":
        result = await tool_text(
            "create_time_entry",
            _Client(),
            work_package_id=101,
            hours=1.5,
            spent_on="2026-11-03",
            activity_id=3,
        )
    else:
        result = await tool_text(
            "update_time_entry", _Client(), time_entry_id=501, hours=1.5
        )
    assert "**Hours**: 1.5\n" in result  # not OpenProject's "PT1H30M" (#94)


async def test_update_sends_only_given_fields(tool_text):
    fake = _Client()
    result = await tool_text(
        "update_time_entry",
        fake,
        time_entry_id=501,
        hours=2.25,
        spent_on="2026-11-04",
        activity_id=4,
        comment="",
    )
    assert fake.calls == [
        (
            "update",
            501,
            {
                "hours": "2.25",
                "spent_on": "2026-11-04",
                "activity_id": 4,
                "comment": "",
            },
        )
    ]
    assert result.startswith("✅ Time entry #501 updated successfully!\n\n")
    assert "**Date**: 2026-11-03\n" in result
    assert result.endswith("**Activity**: Development\n**Comment**: Alignment\n")


async def test_update_minimal_result(tool_text):
    result = await tool_text(
        "update_time_entry",
        _Client(result={"id": 7}),
        time_entry_id=7,
        spent_on="2026-11-04",
    )
    assert (
        result
        == "✅ Time entry #7 updated successfully!\n\n**Hours**: 0.0\n**Date**: N/A\n"
    )


async def test_update_without_fields(tool_text):
    fake = _Client()
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text("update_time_entry", fake, time_entry_id=7)
    assert str(caught.value) == (
        "Invalid input: Failed to update time entry: no field to update: pass at "
        "least one of hours, spent_on, activity_id, comment"
    )
    assert fake.calls == []


async def test_delete(tool_text):
    fake = _Client()
    assert (
        await tool_text("delete_time_entry", fake, time_entry_id=7)
        == "✅ Time entry #7 deleted successfully"
    )
    assert fake.calls == [("delete", 7)]


# The refused delete is reported once, not wrapped a second time.
async def test_delete_refused(tool_text):
    fake = _Client(delete_ok=False)
    with pytest.raises(ToolError, match=r"^OpenProject error: ") as caught:
        await tool_text("delete_time_entry", fake, time_entry_id=7)
    assert str(caught.value) == "OpenProject error: Failed to delete time entry #7"
    assert fake.calls == [("delete", 7)]


@pytest.mark.parametrize(
    "tool, arguments, prefix",
    [
        ("list_time_entries", {}, "Failed to list time entries"),
        (
            "create_time_entry",
            {
                "work_package_id": 1,
                "hours": 1,
                "spent_on": "2026-11-03",
                "activity_id": 3,
            },
            "Failed to create time entry",
        ),
        (
            "update_time_entry",
            {"time_entry_id": 1, "hours": 1},
            "Failed to update time entry",
        ),
        ("delete_time_entry", {"time_entry_id": 1}, "Failed to delete time entry"),
        (
            "list_time_entry_activities",
            {"project_id": 3},
            "Failed to list time entry activities",
        ),
    ],
)
async def test_api_failure_is_reported(tool_text, tool, arguments, prefix):
    fake = _Client(fail_with=OpenProjectAPIError(422, "422 Unprocessable"))
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text(tool, fake, **arguments)
    assert str(caught.value) == f"Invalid input: {prefix}: 422 Unprocessable"
