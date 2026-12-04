"""Unit coverage for the get_work_package tool (issue #5). Network-free."""

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.tools import hierarchy
from openproject_mcp.tools import work_packages as wp
from openproject_mcp.utils.formatting import format_work_package_list, is_milestone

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
    # Said explicitly, like get_project's parent (#175). A parent the API key
    # can't see has a null href too (17.9.8), so the line allows for it.
    assert "**Parent**: none (top-level, or one you can't see)\n" in result
    assert "Version" not in result


async def test_get_work_package_without_a_parent_link(monkeypatch):
    monkeypatch.setattr(
        wp, "get_client", lambda: _FakeClient({"id": 2, "subject": "S", "_links": {}})
    )
    result = await wp.get_work_package.fn(work_package_id=2)
    assert "**Parent**: none (top-level, or one you can't see)\n" in result


async def test_get_work_package_missing_returns_clean_error(monkeypatch):
    # The real client's message for a 404 starts with "API Error 404: ".
    fake = _FakeClient(error=OpenProjectAPIError(404, "API Error 404: not found"))
    monkeypatch.setattr(wp, "get_client", lambda: fake)

    with pytest.raises(ToolError, match=r"^Not found: ") as caught:
        await wp.get_work_package.fn(work_package_id=999999)

    message = str(caught.value)
    assert "#999999" in message
    assert "404" in message


# --- milestones and the scheduling mode (#174) ----------------------------------

MILESTONE = {
    "id": 8331,
    "subject": "MS1",
    "date": "2026-12-21",
    "scheduleManually": False,
    "_embedded": {"type": {"name": "Milestone", "isMilestone": True}},
    "_links": {},
}


async def test_get_work_package_shows_a_milestones_date(monkeypatch):
    monkeypatch.setattr(wp, "get_client", lambda: _FakeClient(MILESTONE))
    result = await wp.get_work_package.fn(work_package_id=8331)
    assert "**Date**: 2026-12-21\n" in result
    assert "Start Date" not in result and "Due Date" not in result
    assert (
        "**Scheduling mode**: automatic (its dates follow its predecessors and "
        "children)\n"
    ) in result


async def test_get_work_package_shows_manual_scheduling(monkeypatch):
    monkeypatch.setattr(
        wp, "get_client", lambda: _FakeClient(dict(WP, scheduleManually=True))
    )
    result = await wp.get_work_package.fn(work_package_id=4711)
    assert "**Start Date**: 2026-11-01\n**Due Date**: 2026-11-30\n" in result
    assert (
        "**Scheduling mode**: manual (its dates stay as set; OpenProject may switch it to automatic when it gets a predecessor)\n"
        in result
    )


async def test_get_work_package_without_a_scheduling_mode_shows_none(monkeypatch):
    monkeypatch.setattr(wp, "get_client", lambda: _FakeClient(WP))
    assert "Scheduling mode" not in await wp.get_work_package.fn(work_package_id=1)


def test_list_rows_show_a_milestones_date():
    text = format_work_package_list([MILESTONE, dict(MILESTONE, id=8332, date=None)])
    assert "### ⚪ #8331: MS1\n" in text
    assert "  Date: 2026-12-21\n" in text
    assert text.count("Date:") == 1  # no date: no line


@pytest.mark.parametrize(
    "flags, line",
    [
        ({"show_days_overdue": True}, "  Date: 2026-12-21 ⚠️ **3 days overdue**\n"),
        ({"show_days_until": True}, "  Date: 2026-12-21 🟠 **Due tomorrow**\n"),
    ],
)
def test_list_rows_count_days_for_a_milestone(flags, line):
    row = dict(MILESTONE, _days_overdue=3, _days_until=1)
    assert line in format_work_package_list([row], **flags)


def test_milestone_detection():
    assert is_milestone({"date": None})
    assert is_milestone({"_embedded": {"type": {"isMilestone": True}}})
    assert not is_milestone({"startDate": None, "dueDate": None, "date": None})
    assert not is_milestone({"startDate": "2026-12-01"})
    assert not is_milestone({})


async def test_overdue_listing_counts_days_from_a_milestones_date(monkeypatch):
    import datetime as dt

    class _Today(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 24)

    class _List:
        async def get_work_packages(self, **kwargs):
            return {"total": 1, "_embedded": {"elements": [MILESTONE]}}

    monkeypatch.setattr(wp, "date", _Today)
    monkeypatch.setattr(wp, "get_client", lambda: _List())
    result = await wp.list_work_packages.fn(overdue_only=True)
    assert "  Date: 2026-12-21 ⚠️ **3 days overdue**\n" in result


@pytest.mark.parametrize(
    ("done", "line"),
    [
        (None, "**Progress**: not set"),
        (0, "**Progress**: 0%"),
        (40, "**Progress**: 40%"),
    ],
)
def test_progress_line_says_not_set_for_null(done, line):
    """OpenProject 15+ sends percentageDone null when nobody set progress:
    say "not set", never "None%" (found in the 1.0.1 re-test)."""
    from openproject_mcp.utils.formatting import format_work_package_detail

    text = format_work_package_detail({"id": 1, "subject": "S", "percentageDone": done})
    assert line in text
    assert "None%" not in text


@pytest.mark.parametrize(
    ("done", "line"),
    [
        (None, "  Progress: not set\n"),
        (0, "  Progress: 0%\n"),
        (40, "  Progress: 40%\n"),
    ],
)
def test_list_entries_show_progress(done, line):
    """Every list entry shows % complete, so a list filtered or sorted by
    progress shows the values that matched (#237); null is "not set"."""
    text = format_work_package_list([dict(WP, percentageDone=done)])
    assert "  Assignee: Ada Lovelace\n" + line in text
    assert text.count("Progress:") == 1
    assert "None%" not in text


def test_list_entry_without_progress_says_not_set():
    """A row without percentageDone (OpenProject 14-17 always send it, null
    when unset) still gets the line, like every other entry."""
    text = format_work_package_list([{"id": 1, "subject": "S"}])
    assert "  Progress: not set\n" in text


class _Lists:
    """Answers the collection requests of the work-package list tools."""

    ELEMENTS = [
        dict(WP, id=1, percentageDone=60),
        dict(WP, id=2, percentageDone=0),
        dict(WP, id=3, percentageDone=None),
    ]

    def _collection(self):
        return {"total": 3, "_embedded": {"elements": self.ELEMENTS}}

    async def get_work_packages(self, **kwargs):
        return self._collection()

    async def list_work_package_children(self, parent_id, offset=None, page_size=None):
        return self._collection()


@pytest.mark.parametrize(
    "call",
    [
        lambda: wp.list_work_packages.fn(),
        lambda: wp.list_work_packages.fn(percentage_done_min=0),
        lambda: wp.list_work_packages.fn(sort_by="-percentage_done"),
        lambda: wp.search_work_packages.fn(query="laser"),
        lambda: hierarchy.list_work_package_children.fn(work_package_id=4700),
    ],
)
async def test_list_tools_show_progress_per_entry(monkeypatch, call):
    """All work-package lists share the list format, and so the line (#237)."""
    for module in (wp, hierarchy):
        monkeypatch.setattr(module, "get_client", lambda: _Lists())
    text = await call()
    for wp_id, progress in ((1, "60%"), (2, "0%"), (3, "not set")):
        entry = text.split(f"#{wp_id}: ", 1)[1].split("\n### ", 1)[0]
        assert f"  Progress: {progress}\n" in entry, text
