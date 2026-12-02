"""Time entry write tools and failure paths. Network-free.

Complements tests/test_time_entry_hours.py (listing, duration parsing) and
tests/test_create_time_entry_user.py (user attribution).
"""

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.tools import time_entries as te

ENTRY = {
    "id": 501,
    "hours": "PT1H30M",
    "spentOn": "2026-11-03",
    "comment": {"format": "plain", "raw": "Alignment"},
    "_embedded": {
        "workPackage": {"id": 101, "subject": "Calibrate laser module"},
        "activity": {"id": 3, "name": "Development"},
        "user": {"id": 3, "name": "Ada Lovelace"},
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


def _use(monkeypatch, fake):
    monkeypatch.setattr(te, "get_client", lambda: fake)
    return fake


async def test_create_sends_payload_and_reports_details(monkeypatch):
    fake = _use(monkeypatch, _Client())
    result = await te.create_time_entry.fn(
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


async def test_create_minimal_result(monkeypatch):
    _use(monkeypatch, _Client(result={}))
    result = await te.create_time_entry.fn(
        work_package_id=1, hours=2, spent_on="2026-11-03", activity_id=3
    )
    assert result == (
        "✅ Time entry created successfully!\n\n**ID**: #N/A\n**Hours**: 0.0\n**Date**: N/A\n"
    )


@pytest.mark.parametrize("tool", ["create", "update"])
async def test_write_tools_show_hours_as_a_number(monkeypatch, tool):
    _use(monkeypatch, _Client())
    if tool == "create":
        result = await te.create_time_entry.fn(
            work_package_id=101, hours=1.5, spent_on="2026-11-03", activity_id=3
        )
    else:
        result = await te.update_time_entry.fn(time_entry_id=501, hours=1.5)
    assert "**Hours**: 1.5\n" in result  # not OpenProject's "PT1H30M" (#94)


async def test_update_sends_only_given_fields(monkeypatch):
    fake = _use(monkeypatch, _Client())
    result = await te.update_time_entry.fn(
        time_entry_id=501, hours=2.25, spent_on="2026-11-04", activity_id=4, comment=""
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


async def test_update_minimal_result(monkeypatch):
    _use(monkeypatch, _Client(result={}))
    result = await te.update_time_entry.fn(time_entry_id=7, spent_on="2026-11-04")
    assert (
        result
        == "✅ Time entry #7 updated successfully!\n\n**Hours**: 0.0\n**Date**: N/A\n"
    )


async def test_update_without_fields(monkeypatch):
    fake = _use(monkeypatch, _Client())
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await te.update_time_entry.fn(time_entry_id=7)
    assert str(caught.value) == "Invalid input: No fields provided to update"
    assert fake.calls == []


async def test_delete(monkeypatch):
    fake = _use(monkeypatch, _Client())
    assert (
        await te.delete_time_entry.fn(time_entry_id=7)
        == "✅ Time entry #7 deleted successfully"
    )
    assert fake.calls == [("delete", 7)]


# NOTE: fails against the #139 production change. delete_time_entry raises the
# "Failed to delete time entry #7" ToolError inside its try block, and its
# `except Exception` wraps it a second time, so the client gets
# "OpenProject error: Failed to delete time entry: OpenProject error: Failed to
# delete time entry #7". Left failing on purpose; production must not double-wrap.
async def test_delete_refused(monkeypatch):
    fake = _use(monkeypatch, _Client(delete_ok=False))
    with pytest.raises(ToolError, match=r"^OpenProject error: ") as caught:
        await te.delete_time_entry.fn(time_entry_id=7)
    assert str(caught.value) == "OpenProject error: Failed to delete time entry #7"
    assert fake.calls == [("delete", 7)]


# NOTE: the delete_time_entry case fails against the #139 production change:
# its `except` always uses the "OpenProject error" category instead of
# tool_error(), so a 422 (or a 404/403) from OpenProject is not reported as
# "Invalid input" ("Not found", "Access denied") like every other tool does.
# Left failing on purpose.
@pytest.mark.parametrize(
    "call, prefix",
    [
        (lambda: te.list_time_entries.fn(), "Failed to list time entries"),
        (
            lambda: te.create_time_entry.fn(
                work_package_id=1, hours=1, spent_on="2026-11-03", activity_id=3
            ),
            "Failed to create time entry",
        ),
        (
            lambda: te.update_time_entry.fn(time_entry_id=1, hours=1),
            "Failed to update time entry",
        ),
        (
            lambda: te.delete_time_entry.fn(time_entry_id=1),
            "Failed to delete time entry",
        ),
        (
            lambda: te.list_time_entry_activities.fn(project_id=3),
            "Failed to list time entry activities",
        ),
    ],
)
async def test_api_failure_is_reported(monkeypatch, call, prefix):
    _use(monkeypatch, _Client(fail_with=OpenProjectAPIError(422, "422 Unprocessable")))
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await call()
    assert str(caught.value) == f"Invalid input: {prefix}: 422 Unprocessable"
