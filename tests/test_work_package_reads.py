"""The work-package reads and hierarchy as result models (#277, area 5):
list_work_packages, search_work_packages, get_work_package and
list_work_package_children. Network-free.

- Byte-identity: each tool's text is the one it wrote before it returned a
  result model (utils/formatting.py's builders, which the area's parity text
  pull request moves these tests off: ADR 0006, Q8), for every answer shape
  the unit tests use: embedded and linked names, milestones, the days of the
  overdue and due-soon modes, an empty list, a page past the end, the
  progress note and a scan stopped at its safety limit.
- The structured content: what each tool publishes, the notices of
  list_work_packages, the hidden echo of search_work_packages, and the
  strict reads (#277, Q6 (a)).
"""

import copy
import datetime as dt

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal

from openproject_mcp.mapping import work_packages as wp_mapping
from openproject_mcp.tools import work_packages as wp
from openproject_mcp.utils import formatting
from openproject_mcp.utils.paging import fetch_matching_window, fetch_window

TODAY = dt.date(2026, 12, 1)


class _FrozenDate(dt.date):
    @classmethod
    def today(cls):
        return cls(TODAY.year, TODAY.month, TODAY.day)


@pytest.fixture(autouse=True)
def frozen_today(monkeypatch):
    monkeypatch.setattr(wp, "date", _FrozenDate)


class _Client:
    """Serves a fixed collection, a page at a time, for the list tools, and
    one work package for get_work_package."""

    def __init__(self, elements=(), total=None, single=None):
        self.elements = [copy.deepcopy(e) for e in elements]
        self.total = len(self.elements) if total is None else total
        self.single = single

    async def get_work_packages(self, **kwargs):
        page = kwargs.get("offset") or 1
        size = kwargs.get("page_size") or 20
        start = (page - 1) * size
        return {
            "total": self.total,
            "_embedded": {
                "elements": copy.deepcopy(self.elements[start : start + size])
            },
        }

    async def list_work_package_children(self, parent_id, offset=None, page_size=None):
        return await self.get_work_packages(offset=offset, page_size=page_size)

    async def get_work_package(self, wp_id):
        return copy.deepcopy(self.single)


# The answer shapes: linked names (as OpenProject's lists send them), embedded
# ones (as a single work package sends them; their names are read first, as
# 1.x's lists read them, but not an embedded status's isClosed: the embedded
# row's agrees with its name, and
# test_a_listed_status_is_closed_by_its_name_alone pins the difference),
# urgent, high, low and closed names, an assignee, a parent, a milestone,
# and no dates.
ROWS = [
    hal.listed_work_package(
        1,
        "Calibrate",
        startDate="2026-11-02",
        dueDate="2026-11-21",
        percentageDone=40,
        _links={
            "assignee": {"href": "/api/v3/users/5", "title": "Ada Lovelace"},
            "parent": {"href": "/api/v3/work_packages/9", "title": "Bench"},
            "priority": {"href": "/api/v3/priorities/7", "title": "Immediate"},
        },
    ),
    hal.listed_work_package(
        2,
        "Ship",
        dueDate="2026-11-30",
        percentageDone=0,
        _links={
            "status": {"href": "/api/v3/statuses/12", "title": "Done"},
            "priority": {"href": "/api/v3/priorities/9", "title": "High"},
        },
    ),
    hal.listed_work_package(
        3,
        "Beta",
        date="2026-12-02",
        _links={
            "type": {"href": "/api/v3/types/2", "title": "Milestone"},
            "status": {"href": "/api/v3/statuses/7", "title": "In progress"},
            "priority": {"href": "/api/v3/priorities/6", "title": "Low"},
        },
    ),
    {
        **hal.listed_work_package(4, "Embedded", dueDate="2026-12-06"),
        "_embedded": {
            "type": {"id": 4, "name": "Feature"},
            "status": {"id": 8, "name": "Blocked", "isClosed": False},
            "priority": {"id": 10, "name": "Normal"},
        },
    },
    hal.listed_work_package(5, "Undated"),
]
for _row in ROWS[2:3]:
    del _row["startDate"], _row["dueDate"]


async def _old_listed(client, **arguments):
    """What list_work_packages wrote before it returned a result model."""
    offset, page_size = arguments.get("offset", 0), arguments.get("page_size", 20)

    async def fetch(page, size):
        return await client.get_work_packages(offset=page, page_size=size)

    if arguments.get("no_parent_only"):
        from openproject_mcp.services import work_packages as wp_queries

        window = await fetch_matching_window(
            fetch, wp_queries.is_top_level, offset, page_size
        )
        elements, total, at_least = window.elements, window.total, not window.complete
        note = ""
        if window.capped:
            note = formatting.scan_note(
                scanned=window.scanned,
                server_total=window.server_total,
                total=total,
                no_parent_only=True,
                percentage_range=False,
            )
    else:
        result = await fetch_window(fetch, offset, page_size)
        elements = result["_embedded"]["elements"]
        total, at_least, note = result["total"], False, ""
    return formatting.format_listed_work_packages(
        elements,
        offset=offset,
        total=total,
        at_least=at_least,
        today=TODAY,
        overdue_only=bool(arguments.get("overdue_only")),
        due_within_days=arguments.get("due_within_days"),
        percentage_filtered=arguments.get("percentage_done_min") is not None,
        scan_warning=note,
    )


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"overdue_only": True},
        {"due_within_days": 7},
        {"percentage_done_min": 10},
        {"page_size": 2},
        {"offset": 3, "page_size": 2},
        {"offset": 40},
    ],
    ids=["plain", "overdue", "due soon", "progress", "first page", "later", "past"],
)
async def test_list_work_packages_writes_todays_text(arguments, tool_text):
    client = _Client(ROWS)
    text = await tool_text("list_work_packages", client, **arguments)
    assert text == await _old_listed(client, **arguments)


@pytest.mark.parametrize("total", [0, 3])
async def test_an_empty_list_writes_todays_text(total, tool_text):
    client = _Client([], total=total)
    text = await tool_text("list_work_packages", client, offset=20)
    assert text == await _old_listed(client, offset=20)


async def test_a_scan_cut_at_the_safety_limit_writes_todays_text(tool_text):
    rows = [
        hal.listed_work_package(
            i,
            f"WP {i}",
            _links={}
            if i % 500 == 0
            else {"parent": {"href": "/api/v3/work_packages/7"}},
        )
        for i in range(1, 2501)
    ]
    client = _Client(rows)
    text = await tool_text(
        "list_work_packages", client, no_parent_only=True, page_size=5
    )
    assert text == await _old_listed(client, no_parent_only=True, page_size=5)


@pytest.mark.parametrize(
    ("arguments", "total"),
    [
        ({"query": "Cal"}, None),
        ({"query": "Cal", "offset": 40}, None),
        ({"query": "none", "project_id": 3}, 0),
        ({"query": "none", "active_only": False}, 0),
    ],
)
async def test_search_writes_todays_text(arguments, total, tool_text):
    client = _Client(ROWS if total is None else [], total=total)
    text = await tool_text("search_work_packages", client, **arguments)
    result = await fetch_window(
        lambda page, size: client.get_work_packages(offset=page, page_size=size),
        arguments.get("offset", 0),
        20,
    )
    assert text == formatting.format_work_package_search(
        result["_embedded"]["elements"],
        query=arguments["query"],
        project_id=arguments.get("project_id"),
        active_only=arguments.get("active_only", True),
        offset=arguments.get("offset", 0),
        total=result["total"],
    )


@pytest.mark.parametrize(("offset", "rows"), [(0, ROWS), (40, ROWS), (0, [])])
async def test_children_write_todays_text(offset, rows, tool_text):
    client = _Client(rows)
    text = await tool_text(
        "list_work_package_children", client, work_package_id=9, offset=offset
    )
    result = await fetch_window(
        lambda page, size: client.get_work_packages(offset=page, page_size=size),
        offset,
        20,
    )
    assert text == formatting.format_work_package_children(
        result["_embedded"]["elements"], wp_id=9, offset=offset, total=result["total"]
    )


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"displayId": "OPT-4711"},
        {"displayId": "4711", "scheduleManually": True},
        {"description": {"format": "markdown", "raw": ""}, "percentageDone": None},
        {
            "startDate": None,
            "dueDate": None,
            "_links": {
                "assignee": {"href": "/api/v3/users/5"},
                "parent": {"href": "/api/v3/work_packages/9", "title": "Bench"},
                "version": {"href": "/api/v3/versions/3", "title": "Sprint 12"},
                "targetVersions": [
                    {"href": "/api/v3/versions/3", "title": "Sprint 12"},
                    {"href": "/api/v3/versions/4", "title": "Release 3"},
                ],
            },
        },
    ],
    ids=["plain", "project-based ID", "manual", "unset", "links"],
)
async def test_get_work_package_writes_todays_text(fields, tool_text):
    single = hal.work_package(4711, "Calibrate", **fields)
    text = await tool_text(
        "get_work_package", _Client(single=single), work_package_id=4711
    )
    assert text == formatting.format_work_package_detail(single)


async def test_get_work_package_writes_a_milestones_text(tool_text):
    single = hal.work_package(4712, "Beta", date="2026-12-21")
    del single["startDate"], single["dueDate"]
    single["_embedded"]["type"] = {"id": 2, "name": "Milestone", "isMilestone": True}
    text = await tool_text(
        "get_work_package", _Client(single=single), work_package_id=4712
    )
    assert text == formatting.format_work_package_detail(single)
    assert "**Date**: 2026-12-21\n" in text


@pytest.mark.parametrize(
    ("status", "line"),
    [
        ({"id": 8, "name": "Rejected", "isClosed": True}, "### ⚪ #1: S\n"),
        (
            {"id": 9, "name": "Done (review)", "isClosed": False},
            "### ✅ #1: S\n",
        ),
    ],
    ids=["closed, by its flag only", "open, named done"],
)
async def test_a_listed_status_is_closed_by_its_name_alone(status, line, tool_text):
    """A deliberate departure from 1.x: its lists took an embedded status's
    isClosed, the result model keeps only the status's name, and the text
    reads closed-ness from it. No list collection of OpenProject 15-18
    embeds a status, so no real answer changes; the sprint lists (area 6)
    reuse the renderer with this reading."""
    row = {**hal.listed_work_package(1, "S"), "_embedded": {"status": status}}
    text = await tool_text("list_work_packages", _Client([row]))
    assert line in text
    assert ("(CLOSED)" in text) is (status["name"] == "Done (review)")


# --- the structured content -----------------------------------------------------


async def test_list_work_packages_publishes_each_item(call_tool):
    data = (await call_tool("list_work_packages", {}, _Client(ROWS))).structured_content
    first, _, milestone, embedded, undated = data["items"]
    assert first == {
        "id": 1,
        "display_id": None,
        "subject": "Calibrate",
        "type": {"id": 1, "name": "Task"},
        "status": {"id": 1, "name": "New"},
        "priority": {"id": 7, "name": "Immediate"},
        "assignee": {"id": 5, "name": "Ada Lovelace"},
        "parent": {"id": 9, "name": "Bench"},
        "start_date": "2026-11-02",
        "due_date": "2026-11-21",
        "is_milestone": False,
        "percentage_done": 40,
        "days_overdue": None,
        "days_left": None,
    }
    assert milestone["is_milestone"] is True
    assert milestone["start_date"] == milestone["due_date"] == "2026-12-02"
    assert embedded["status"] == {"id": 8, "name": "Blocked"}
    assert undated["start_date"] is None and undated["due_date"] is None
    assert data["page"] == {
        "offset": 0,
        "count": 5,
        "total": 5,
        "total_exact": True,
        "next_offset": None,
        "truncated": False,
    }
    assert data["notices"] == []


async def test_list_work_packages_notices(call_tool):
    """The note on unset progress, then the scan's safety limit, in the
    order the text printed them, with their codes."""
    rows = [
        hal.listed_work_package(i, f"WP {i}", percentageDone=50) for i in range(1, 2101)
    ]
    data = (
        await call_tool(
            "list_work_packages",
            {"percentage_done_min": 20, "percentage_done_max": 40},
            _Client(rows),
        )
    ).structured_content
    assert [n["code"] for n in data["notices"]] == ["progress_unset", "scan_capped"]
    assert data["notices"][0] == wp_mapping.UNSET_PROGRESS.model_dump()
    assert data["notices"][1]["message"] == formatting.scan_note(
        scanned=2000,
        server_total=2100,
        total=0,
        no_parent_only=False,
        percentage_range=True,
    ).strip().removeprefix("⚠️ ")
    assert data["page"]["truncated"] is True and data["page"]["total_exact"] is False


async def test_search_keeps_the_calls_echo_out_of_the_payload(call_tool):
    """The text echoes the query, project and open-only flag; the payload
    doesn't publish them (#277, Q1 (a); ADR 0004's echoed kind)."""
    result = await call_tool(
        "search_work_packages",
        {"query": "none", "project_id": 3, "active_only": True},
        _Client([]),
    )
    assert result.content[0].text == (
        "🔍 No work packages found matching 'none' in project #3 (active only)"
    )
    assert set(result.structured_content) == {"items", "page", "notices"}


async def test_children_publish_their_parents_id(call_tool):
    data = (
        await call_tool(
            "list_work_package_children", {"work_package_id": 9}, _Client(ROWS[:1])
        )
    ).structured_content
    assert data["work_package_id"] == 9
    assert [item["id"] for item in data["items"]] == [1]


async def test_get_work_package_publishes_the_work_package(call_tool):
    single = hal.work_package(
        4711,
        "Calibrate",
        displayId="OPT-4711",
        startDate="2026-11-01",
        dueDate="2026-11-30",
        percentageDone=40,
        description={"format": "markdown", "raw": "Full text"},
        _links={
            "version": {"href": "/api/v3/versions/3", "title": "Sprint 12"},
            "targetVersions": [{"href": "/api/v3/versions/4", "title": "Release 3"}],
        },
    )
    data = (
        await call_tool(
            "get_work_package", {"work_package_id": 4711}, _Client(single=single)
        )
    ).structured_content
    assert data == {
        "id": 4711,
        "display_id": "OPT-4711",
        "subject": "Calibrate",
        "description": "Full text",
        "type": {"id": 1, "name": "Task"},
        "status": {"id": 1, "name": "New"},
        "priority": {"id": 8, "name": "Normal"},
        "project": {"id": 98, "name": "CS Tasks", "identifier": "tasks"},
        "assignee": None,
        "parent": None,
        "versions": [
            {"id": 3, "name": "Sprint 12"},
            {"id": 4, "name": "Release 3"},
        ],
        "start_date": "2026-11-01",
        "due_date": "2026-11-30",
        "is_milestone": False,
        "schedule_manually": False,
        "percentage_done": 40,
        "lock_version": 1,
        "created_at": "2026-10-28T09:12:00.120000Z",
        "updated_at": "2026-11-18T13:06:23.457000Z",
    }


@pytest.mark.parametrize("link", ["type", "status", "priority"])
@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("list_work_packages", {}),
        ("search_work_packages", {"query": "x"}),
        ("list_work_package_children", {"work_package_id": 9}),
    ],
)
async def test_a_listed_work_package_without_a_type_status_or_priority(
    link, tool, arguments, tool_text
):
    """OpenProject 15-18 link every work package's type, status and
    priority: the strict mapping (#277, Q6 (a)) refuses a row without one,
    where 1.x left its line out or printed "Unknown"."""
    row = hal.listed_work_package(1, "S")
    del row["_links"][link]
    with pytest.raises(ToolError, match=r"^Internal error: Failed to "):
        await tool_text(tool, _Client([row]), **arguments)


async def test_get_work_package_without_its_project(tool_text):
    single = hal.work_package(1, "S")
    del single["_embedded"]["project"], single["_links"]["project"]
    with pytest.raises(ToolError, match=r"^Internal error: Failed to get work package"):
        await tool_text("get_work_package", _Client(single=single), work_package_id=1)
