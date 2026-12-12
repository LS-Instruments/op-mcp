"""Unit coverage for the get_work_package tool (issue #5). Network-free."""

import datetime as dt

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.mapping import page_of_list
from openproject_mcp.mapping.work_packages import is_milestone, listed_work_package
from openproject_mcp.presentation.work_packages import work_package_list
from openproject_mcp.tools import work_packages as wp

# A work package as GET /work_packages/{id} answers on OpenProject 15-18
# (work_package_representer.rb; the recorded
# tests/contract/fixtures/<major>/work_package*.json): its type, status,
# priority and project linked, titled with their names, and embedded; its
# scheduling mode, lock version, progress (null when unset) and timestamps
# in UTC with milliseconds.
WP = {
    "_type": "WorkPackage",
    "id": 4711,
    "subject": "Calibrate laser",
    "lockVersion": 7,
    "startDate": "2026-11-01",
    "dueDate": "2026-11-30",
    "percentageDone": 40,
    "scheduleManually": False,
    "createdAt": "2026-10-28T09:12:00.120Z",
    "updatedAt": "2026-11-18T13:06:23.457Z",
    "description": {"format": "markdown", "raw": "Full **description** text"},
    "_embedded": {
        "type": {"_type": "Type", "id": 1, "name": "Task"},
        "status": {
            "_type": "Status",
            "id": 7,
            "name": "In progress",
            "isClosed": False,
        },
        "priority": {"_type": "Priority", "id": 8, "name": "Normal"},
        "project": {
            "_type": "Project",
            "id": 98,
            "name": "CS Tasks",
            "identifier": "tasks",
        },
    },
    "_links": {
        "type": {"href": "/api/v3/types/1", "title": "Task"},
        "status": {"href": "/api/v3/statuses/7", "title": "In progress"},
        "priority": {"href": "/api/v3/priorities/8", "title": "Normal"},
        "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
        "assignee": {"href": "/api/v3/users/5", "title": "Ada Lovelace"},
        "parent": {"href": "/api/v3/work_packages/4700", "title": "Epic"},
        "version": {"href": "/api/v3/versions/3", "title": "Sprint 12"},
    },
}


def _work_package(**fields):
    """``WP`` with ``fields`` changed, and its links ``_links`` changed."""
    links = fields.pop("_links", {})
    return {**WP, **fields, "_links": {**WP["_links"], **links}}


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


async def test_get_work_package_returns_full_details(tool_text):
    fake = _FakeClient(WP)

    result = await tool_text("get_work_package", fake, work_package_id=4711)

    assert fake.requested == [4711]
    assert "Work Package #4711" in result
    assert "Full **description** text" in result
    assert "CS Tasks (ID: 98, identifier: tasks)" in result
    assert "**Parent**: #4700 Epic" in result
    assert "**Version**: Sprint 12 (ID: 3)" in result
    assert "**Assignee**: Ada Lovelace" in result
    assert "**Lock Version**: 7" in result


async def test_get_work_package_unset_links_are_not_shown(tool_text):
    bare = _work_package(
        id=1,
        subject="Bare",
        _links={
            "assignee": {"href": None},
            "parent": {"href": None},
            "version": {"href": None},
        },
    )

    result = await tool_text("get_work_package", _FakeClient(bare), work_package_id=1)

    assert "**Assignee**: Unassigned" in result
    # Said explicitly, like get_project's parent (#175). A parent the API key
    # can't see has a null href too (17.9.8), so the line allows for it.
    assert "**Parent**: none (top-level, or one you can't see)\n" in result
    assert "**Version**" not in result


async def test_get_work_package_without_a_parent_link(tool_text):
    links = {name: link for name, link in WP["_links"].items() if name != "parent"}
    fake = _FakeClient({**WP, "id": 2, "subject": "S", "_links": links})
    result = await tool_text("get_work_package", fake, work_package_id=2)
    assert "**Parent**: none (top-level, or one you can't see)\n" in result


async def test_get_work_package_missing_returns_clean_error(tool_text):
    # The real client's message for a 404 starts with "API Error 404: ".
    fake = _FakeClient(error=OpenProjectAPIError(404, "API Error 404: not found"))

    with pytest.raises(ToolError, match=r"^Not found: ") as caught:
        await tool_text("get_work_package", fake, work_package_id=999999)

    message = str(caught.value)
    assert "#999999" in message
    assert "404" in message


# --- milestones and the scheduling mode (#174) ----------------------------------

# A milestone has one date, ``date``, instead of startDate and dueDate.
MILESTONE = {
    "_type": "WorkPackage",
    "id": 8331,
    "subject": "MS1",
    "lockVersion": 2,
    "date": "2026-12-21",
    "percentageDone": None,
    "scheduleManually": False,
    "createdAt": "2026-11-02T10:00:00.000Z",
    "updatedAt": "2026-11-02T10:00:00.000Z",
    "_embedded": {
        "type": {"_type": "Type", "id": 2, "name": "Milestone", "isMilestone": True},
        "status": {"_type": "Status", "id": 6, "name": "Scheduled", "isClosed": False},
        "priority": {"_type": "Priority", "id": 8, "name": "Normal"},
        "project": {
            "_type": "Project",
            "id": 98,
            "name": "CS Tasks",
            "identifier": "tasks",
        },
    },
    "_links": {
        "type": {"href": "/api/v3/types/2", "title": "Milestone"},
        "status": {"href": "/api/v3/statuses/6", "title": "Scheduled"},
        "priority": {"href": "/api/v3/priorities/8", "title": "Normal"},
        "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
        "assignee": {"href": None},
        "parent": {"href": None},
    },
}


async def test_get_work_package_shows_a_milestones_date(tool_text):
    result = await tool_text(
        "get_work_package", _FakeClient(MILESTONE), work_package_id=8331
    )
    assert "**Date**: 2026-12-21\n" in result
    assert "Start Date" not in result and "Due Date" not in result
    assert (
        "**Scheduling mode**: automatic (its dates follow its predecessors and "
        "children)\n"
    ) in result


async def test_get_work_package_shows_manual_scheduling(tool_text):
    fake = _FakeClient(dict(WP, scheduleManually=True))
    result = await tool_text("get_work_package", fake, work_package_id=4711)
    assert "**Start Date**: 2026-11-01\n**Due Date**: 2026-11-30\n" in result
    assert (
        "**Scheduling mode**: manual (its dates stay as set; OpenProject may switch it to automatic when it gets a predecessor)\n"
        in result
    )


@pytest.mark.parametrize(
    "field", ["scheduleManually", "lockVersion", "createdAt", "updatedAt", "subject"]
)
async def test_get_work_package_without_what_openproject_always_sends(field, tool_text):
    """OpenProject 15-18 always send a work package's scheduling mode, lock
    version, timestamps and subject: the strict mapping (#277, Q6 (a))
    refuses an answer without one, where 1.x left its line out."""
    partial = {k: v for k, v in WP.items() if k != field}
    with pytest.raises(ToolError, match=r"^Internal error: Failed to get work package"):
        await tool_text("get_work_package", _FakeClient(partial), work_package_id=1)


# Whether each status of the rows is closed, as the statuses list says.
CLOSED = {6: False, 7: False}


def _listed(rows, **days):
    """``rows`` as a list of work packages prints them
    (presentation/work_packages.py's work_package_list); ``days``, as
    list_work_packages counts them (mapping.work_packages.listed_work_package)."""
    items = [listed_work_package(row, closed=CLOSED, **days) for row in rows]
    return work_package_list(items, page_of_list(items))


def test_list_rows_show_a_milestones_date():
    text = _listed([MILESTONE, dict(MILESTONE, id=8332, date=None)])
    assert "### ⚪ #8331: MS1\n" in text
    assert "  Date: 2026-12-21\n" in text
    # No date: it says so, as a milestone (#277 area 5).
    assert text.count("Date:") == 2
    assert "  Date: not set (milestone)\n" in text


@pytest.mark.parametrize(
    "days, today, line",
    [
        ("overdue", dt.date(2026, 12, 24), "  Date: 2026-12-21 ⚠️ **3 days overdue**\n"),
        ("left", dt.date(2026, 12, 20), "  Date: 2026-12-21 🟠 **Due tomorrow**\n"),
    ],
)
def test_list_rows_count_days_for_a_milestone(days, today, line):
    assert line in _listed([MILESTONE], days=days, today=today)


def test_milestone_detection():
    assert is_milestone({"date": None})
    assert is_milestone({"_embedded": {"type": {"isMilestone": True}}})
    assert not is_milestone({"startDate": None, "dueDate": None, "date": None})
    assert not is_milestone({"startDate": "2026-12-01"})
    assert not is_milestone({})


async def test_overdue_listing_counts_days_from_a_milestones_date(
    monkeypatch, tool_text
):
    import datetime as dt

    class _Today(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 24)

    class _List:
        async def get_work_packages(self, **kwargs):
            return {"total": 1, "_embedded": {"elements": [MILESTONE]}}

    monkeypatch.setattr(wp, "date", _Today)
    result = await tool_text("list_work_packages", _List(), overdue_only=True)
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
    from fixtures import hal

    from openproject_mcp.mapping.work_packages import work_package
    from openproject_mcp.presentation import render

    text = render(work_package(hal.work_package(1, "S", percentageDone=done)))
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
    text = _listed([dict(WP, percentageDone=done)])
    assert "  Parent: #4700 Epic\n" + line in text
    assert text.count("Progress:") == 1
    assert "None%" not in text


def test_list_entry_without_progress_says_not_set():
    """A row without percentageDone (OpenProject 15-18 always send it, null
    when unset) still gets the line, like every other entry."""
    row = {k: v for k, v in WP.items() if k != "percentageDone"}
    assert "  Progress: not set\n" in _listed([row])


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
    "tool, arguments",
    [
        ("list_work_packages", {}),
        ("list_work_packages", {"percentage_done_min": 0}),
        ("list_work_packages", {"sort_by": "-percentage_done"}),
        ("search_work_packages", {"query": "laser"}),
        ("list_work_package_children", {"work_package_id": 4700}),
    ],
)
async def test_list_tools_show_progress_per_entry(tool_text, tool, arguments):
    """All work-package lists share the list format, and so the line (#237)."""
    text = await tool_text(tool, _Lists(), **arguments)
    for wp_id, progress in ((1, "60%"), (2, "0%"), (3, "not set")):
        entry = text.split(f"#{wp_id}: ", 1)[1].split("\n### ", 1)[0]
        assert f"  Progress: {progress}\n" in entry, text
