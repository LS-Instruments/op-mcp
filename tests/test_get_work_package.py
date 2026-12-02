"""Unit coverage for the get_work_package tool (issue #5). Network-free."""

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.tools import work_packages as wp

WP = {
    "id": 4711,
    "subject": "Calibrate laser",
    "lockVersion": 7,
    "startDate": "2026-11-01",
    "dueDate": "2026-11-30",
    "percentageDone": 40,
    "description": {"format": "markdown", "raw": "Full **description** text"},
    "_embedded": {
        "type": {"name": "Task"},
        "status": {"name": "In progress"},
        "priority": {"name": "Normal"},
        "project": {"id": 98, "name": "CS Tasks", "identifier": "tasks"},
    },
    "_links": {
        "assignee": {"href": "/api/v3/users/5", "title": "Ada Lovelace"},
        "parent": {"href": "/api/v3/work_packages/4700", "title": "Epic"},
        "version": {"href": "/api/v3/versions/3", "title": "Sprint 12"},
    },
}


class _FakeClient:
    def __init__(self, wp_data=None, error=None):
        self.wp_data = wp_data
        self.error = error
        self.requested = []

    async def get_work_package(self, wp_id):
        self.requested.append(wp_id)
        if self.error:
            raise self.error
        return self.wp_data


async def test_get_work_package_returns_full_details(monkeypatch):
    fake = _FakeClient(WP)
    monkeypatch.setattr(wp, "get_client", lambda: fake)

    result = await wp.get_work_package.fn(work_package_id=4711)

    assert fake.requested == [4711]
    assert "Work Package #4711" in result
    assert "Full **description** text" in result
    assert "CS Tasks (ID: 98, identifier: tasks)" in result
    assert "**Parent**: #4700 Epic" in result
    assert "**Version**: Sprint 12 (ID: 3)" in result
    assert "**Assignee**: Ada Lovelace" in result
    assert "**Lock Version**: 7" in result


async def test_get_work_package_unset_links_are_not_shown(monkeypatch):
    bare = {
        "id": 1,
        "subject": "Bare",
        "_links": {
            "assignee": {"href": None},
            "parent": {"href": None},
            "version": {"href": None},
        },
    }
    monkeypatch.setattr(wp, "get_client", lambda: _FakeClient(bare))

    result = await wp.get_work_package.fn(work_package_id=1)

    assert "**Assignee**: Unassigned" in result
    assert "Parent" not in result
    assert "Version" not in result


async def test_get_work_package_missing_returns_clean_error(monkeypatch):
    # The real client's message for a 404 starts with "API Error 404: ".
    fake = _FakeClient(error=OpenProjectAPIError(404, "API Error 404: not found"))
    monkeypatch.setattr(wp, "get_client", lambda: fake)

    with pytest.raises(ToolError, match=r"^Not found: ") as caught:
        await wp.get_work_package.fn(work_package_id=999999)

    message = str(caught.value)
    assert "#999999" in message
    assert "404" in message
