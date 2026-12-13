"""The work-package reads and hierarchy as result models (#277, area 5):
list_work_packages, search_work_packages, get_work_package and
list_work_package_children. Network-free.

- The text states every fact the structured content carries (ADR 0006; the
  area's parity text change): what the parity check guards, spelled out for
  the answer shapes the unit tests use (embedded and linked names,
  milestones, the days of the overdue and due-soon modes, an empty list, a
  page past the end, the progress note and a scan stopped at its safety
  limit), and what it can't see: a parent the API key can't see (null
  leaves are skipped), and where the lines go.
- The structured content: what each tool publishes, the notices of
  list_work_packages, what search_work_packages searched, and the strict
  reads (#277, Q6 (a)).
"""

import copy
import datetime as dt

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal

from openproject_mcp.mapping import work_packages as wp_mapping
from openproject_mcp.tools import work_packages as wp

TODAY = dt.date(2026, 12, 1)


class _FrozenDate(dt.date):
    @classmethod
    def today(cls):
        return cls(TODAY.year, TODAY.month, TODAY.day)


@pytest.fixture(autouse=True)
def frozen_today(monkeypatch):
    monkeypatch.setattr(wp, "date", _FrozenDate)


# The statuses the rows link, as GET /statuses sends them: "Done" is a
# closed one (#569).
STATUSES = [
    *hal.STATUSES,
    {"id": 12, "name": "Done", "position": 12, "isClosed": True, "isDefault": False},
]


class _Client:
    """Serves a fixed collection, a page at a time, for the list tools, and
    one work package for get_work_package."""

    def __init__(self, elements=(), total=None, single=None):
        self.elements = [copy.deepcopy(e) for e in elements]
        self.total = len(self.elements) if total is None else total
        self.single = single

    async def get_statuses(self):
        return hal.collection(copy.deepcopy(STATUSES))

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


# --- the text: every fact the structured content carries (ADR 0006, #277 area 5) ---


# The list of ROWS, as list_work_packages prints it: each reference with its
# ID, the parent, a closed status by its name, a milestone's one date, and
# the footer saying the list is whole (#368).
LISTED = (
    "✅ Found 5 work packages:\n\n"
    "### 📋 #1: Calibrate\n"
    "**Status**: New (ID: 1)\n"
    "  Type: Task (ID: 1)\n"
    "  Priority: 🔴 Immediate (ID: 7)\n"
    "  Assignee: Ada Lovelace (ID: 5)\n"
    "  Parent: #9 Bench\n"
    "  Progress: 40%\n"
    "  Start: 2026-11-02\n"
    "  Due: 2026-11-21\n\n"
    "### ✅ #2: Ship\n"
    "**Status**: Done (ID: 12) (CLOSED)\n"
    "  Type: Task (ID: 1)\n"
    "  Priority: 🟠 High (ID: 9)\n"
    "  Assignee: Unassigned\n"
    "  Progress: 0%\n"
    "  Due: 2026-11-30\n\n"
    "### 🔄 #3: Beta\n"
    "**Status**: In progress (ID: 7)\n"
    "  Type: Milestone (ID: 2)\n"
    "  Priority: 🟢 Low (ID: 6)\n"
    "  Assignee: Unassigned\n"
    "  Progress: not set\n"
    "  Date: 2026-12-02\n\n"
    "### 🚫 #4: Embedded\n"
    "**Status**: Blocked (ID: 8)\n"
    "  Type: Feature (ID: 4)\n"
    "  Priority: Normal (ID: 10)\n"
    "  Assignee: Unassigned\n"
    "  Progress: not set\n"
    "  Due: 2026-12-06\n\n"
    "### 📋 #5: Undated\n"
    "**Status**: New (ID: 1)\n"
    "  Type: Task (ID: 1)\n"
    "  Priority: Normal (ID: 8)\n"
    "  Assignee: Unassigned\n"
    "  Progress: not set\n\n"
    "\n📄 **Pagination**: Showing 1-5 of 5 work packages total: the whole list\n"
)


async def test_list_work_packages_states_every_fact_of_each_item(tool_text):
    assert await tool_text("list_work_packages", _Client(ROWS)) == LISTED


@pytest.mark.parametrize(
    ("arguments", "lines"),
    [
        (
            {"overdue_only": True},
            [
                "  Due: 2026-11-21 ⚠️ **10 days overdue**\n",
                "  Due: 2026-11-30 ⚠️ **1 day overdue**\n",
            ],
        ),
        (
            {"due_within_days": 7},
            [
                "  Date: 2026-12-02 🟠 **Due tomorrow**\n",
                "  Due: 2026-12-06 ⏰ **Due in 5 days**\n",
            ],
        ),
    ],
    ids=["overdue", "due soon"],
)
async def test_the_days_overdue_or_left_follow_the_due_date(
    arguments, lines, tool_text
):
    text = await tool_text("list_work_packages", _Client(ROWS), **arguments)
    for line in lines:
        assert line in text, (line, text)


async def test_a_work_package_due_today_says_so(tool_text):
    row = hal.listed_work_package(1, "Ship", dueDate=TODAY.isoformat())
    text = await tool_text("list_work_packages", _Client([row]), due_within_days=0)
    assert "  Due: 2026-12-01 🔴 **Due today!**\n" in text


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("list_work_packages", {}),
        ("search_work_packages", {"query": "Cal"}),
        ("list_work_package_children", {"work_package_id": 9}),
    ],
)
@pytest.mark.parametrize(
    ("display_id", "heading"),
    [
        ("OPT-1", "### 📋 OPT-1 (#1): Calibrate\n"),
        ("1", "### 📋 #1: Calibrate\n"),
        (None, "### 📋 #1: Calibrate\n"),
    ],
    ids=["project-based", "the number", "before 17.4"],
)
async def test_a_listed_work_package_leads_with_the_id_openproject_shows(
    tool, arguments, display_id, heading, tool_text
):
    """The ID OpenProject shows leads where it differs from the number
    (project-based IDs, 17.4+), as in get_work_package."""
    row = {**ROWS[0], "displayId": display_id}
    text = await tool_text(tool, _Client([row]), **arguments)
    assert heading in text, text


# A parent link as OpenProject sends one the API key can't see: the
# undisclosed URN, titled with an explanation, not the parent's subject.
UNDISCLOSED = {
    "href": "urn:openproject-org:api:v3:undisclosed",
    "title": "Undisclosed - The selected parent is invisible because of "
    "lacking permissions.",
}


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("list_work_packages", {}),
        ("search_work_packages", {"query": "Cal"}),
        ("list_work_package_children", {"work_package_id": 9}),
    ],
)
@pytest.mark.parametrize(
    ("parent", "line"),
    [
        (UNDISCLOSED, "  Parent: hidden (a work package you can't see)\n"),
        ({"href": "/api/v3/work_packages/9"}, "  Parent: #9\n"),
        ({"href": None}, None),
    ],
    ids=["hidden", "untitled", "none"],
)
async def test_a_listed_work_package_names_its_parent(
    tool, arguments, parent, line, tool_text
):
    """A parent the API key can't see, where OpenProject says so, reads as
    hidden, not as the link's title and not like a top-level work package,
    which gets no line: the parity check skips null leaves, so this is
    tested by hand."""
    row = hal.listed_work_package(1, "Calibrate", _links={"parent": parent})
    text = await tool_text(tool, _Client([row]), **arguments)
    if line is None:
        assert "Parent:" not in text, text
    else:
        assert line in text, text
    assert "Undisclosed" not in text


@pytest.mark.parametrize(
    ("parent", "line"),
    [
        (UNDISCLOSED, "**Parent**: hidden (a work package you can't see)\n"),
        ({"href": None}, "**Parent**: none (top-level, or one you can't see)\n"),
    ],
    ids=["hidden", "none"],
)
async def test_get_work_package_tells_a_hidden_parent_from_none(
    parent, line, tool_text
):
    single = hal.work_package(4711, "Calibrate", _links={"parent": parent})
    text = await tool_text(
        "get_work_package", _Client(single=single), work_package_id=4711
    )
    assert line in text, text
    assert "Undisclosed" not in text


def _dateless_milestone(wp_id):
    row = hal.listed_work_package(
        wp_id,
        "Launch",
        date=None,
        _links={"type": {"href": "/api/v3/types/2", "title": "Milestone"}},
    )
    del row["startDate"], row["dueDate"]
    return row


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("list_work_packages", {}),
        ("search_work_packages", {"query": "Launch"}),
        ("list_work_package_children", {"work_package_id": 9}),
    ],
)
async def test_a_listed_milestone_without_its_date_says_so(tool, arguments, tool_text):
    """A milestone without its date doesn't read like any work package
    without dates (is_milestone is a fact: ADR 0006, Q2)."""
    rows = [_dateless_milestone(1), hal.listed_work_package(2, "Undated")]
    text = await tool_text(tool, _Client(rows), **arguments)
    assert text.count("  Date: not set (milestone)\n") == 1, text
    assert "  Date: not set (milestone)\n\n### 📋 #2: Undated\n" in text, text


async def test_get_work_package_says_a_milestone_has_no_date(tool_text):
    single = hal.work_package(4712, "Launch", date=None)
    del single["startDate"], single["dueDate"]
    single["_embedded"]["type"] = {"id": 2, "name": "Milestone", "isMilestone": True}
    text = await tool_text(
        "get_work_package", _Client(single=single), work_package_id=4712
    )
    assert "**Date**: not set (milestone)\n" in text
    assert "Start Date" not in text and "Due Date" not in text


@pytest.mark.parametrize(
    ("tool", "arguments", "empty"),
    [
        ("list_work_packages", {}, "No work packages found."),
        (
            "search_work_packages",
            {"query": "Cal"},
            "🔍 No work packages found matching 'Cal' (active only)",
        ),
        (
            "list_work_package_children",
            {"work_package_id": 9},
            "Work package #9 has no children.",
        ),
    ],
)
async def test_each_list_says_where_its_page_is(tool, arguments, empty, tool_text):
    """The footer says when the first page holds the whole list (#368), in
    the singular for one (#418), as the heading does; it gives a page past
    the end the total; an empty list says so alone, and an offset past it
    gives the 0."""
    text = await tool_text(tool, _Client(ROWS[:1]), **arguments)
    assert "Found 1 work package\n" in text or "Found 1 work package:\n" in text
    assert text.endswith(
        "\n📄 **Pagination**: Showing 1-1 of 1 work package total: the whole list\n"
    ), text
    text = await tool_text(tool, _Client(ROWS, total=45), page_size=5, **arguments)
    assert text.endswith(
        "\n📄 **Pagination**: Showing 1-5 of 45 work packages total\n"
        "   Use `offset=5` to see the next page\n"
    ), text
    text = await tool_text(tool, _Client(ROWS), offset=40, **arguments)
    assert text.endswith(
        "\n\n📄 **Pagination**: offset 40 is past the end (5 work packages total)\n"
    ), text
    assert "Found 5 work packages\n" in text
    assert await tool_text(tool, _Client([]), **arguments) == empty
    text = await tool_text(tool, _Client([]), offset=20, **arguments)
    assert text == (
        f"{empty}\n📄 **Pagination**: offset 20 is past the end (0 work packages "
        "total)\n"
    )


def _top_level_every_500th():
    """2500 work packages, every 500th without a parent: the scan for
    top-level ones stops at its safety limit (2000) before the page is full."""
    return [
        hal.listed_work_package(
            i,
            f"WP {i}",
            _links={}
            if i % 500 == 0
            else {"parent": {"href": "/api/v3/work_packages/7"}},
        )
        for i in range(1, 2501)
    ]


async def test_a_cut_scan_gives_its_total_as_a_lower_bound_and_says_why(tool_text):
    """The scan for top-level work packages stopped at its safety limit: the
    header, the footer and the safety limit's warning give the total as a
    lower bound, and the warning comes right before the scan_capped notice,
    which says why (#277 area 5, decision 4 (d))."""
    text = await tool_text(
        "list_work_packages",
        _Client(_top_level_every_500th()),
        no_parent_only=True,
        page_size=5,
    )
    assert text.startswith("✅ Found at least 4 work packages:\n\n### 📋 #500"), text
    # A first page with a lower bound gets no footer: it can't vouch for a
    # whole list (pagination_footer).
    assert text.endswith(
        "  Progress: not set\n\n"
        "\n⚠️ Showing 4 of at least 4 work packages: the list was cut at the "
        "safety limit.\n"
        "\n⚠️ Only the first 2000 of 2500 matching work packages were checked for "
        "a parent (safety limit), so there are at least 4 top-level ones. Narrow "
        "the other filters (project_id, type_ids, ...) to see them all.\n"
    ), text


async def test_the_progress_note_stays_apart_from_the_cut(tool_text):
    """With a percentage filter, the note on unset progress comes first; the
    safety limit's warning stays next to the notice that says why the list
    was cut."""
    rows = [
        hal.listed_work_package(i, f"WP {i}", percentageDone=50) for i in range(1, 2101)
    ]
    text = await tool_text(
        "list_work_packages",
        _Client(rows),
        percentage_done_min=20,
        percentage_done_max=40,
    )
    assert text.endswith(
        "No work packages found."
        "\nℹ️ Work packages whose progress is not set are not included: "
        "OpenProject's filter leaves them out. List without percentage_done_min "
        "and percentage_done_max to see them too.\n"
        "\n⚠️ Showing 0 of at least 0 work packages: the list was cut at the "
        "safety limit.\n"
        "\n⚠️ Only the first 2000 of 2100 matching work packages were checked "
        "against percentage_done_max (safety limit), so there are at least 0 in "
        "the percentage range. Narrow the other filters (project_id, type_ids, "
        "...) to see them all.\n"
    ), text


@pytest.mark.parametrize(
    ("arguments", "heading"),
    [
        (
            {"query": "Cal"},
            "🔍 **Search Results for 'Cal'** (active only): Found 5 work packages",
        ),
        (
            {"query": "Cal", "project_id": 3, "active_only": False},
            "🔍 **Search Results for 'Cal'** in project #3: Found 5 work packages",
        ),
    ],
)
async def test_search_states_what_it_searched(arguments, heading, tool_text):
    """The query, the project and whether open work packages only, which
    the result publishes (#277 area 5, decision 4 (a))."""
    text = await tool_text("search_work_packages", _Client(ROWS), **arguments)
    assert text.startswith(f"{heading}\n\n### 📋 #1: Calibrate\n"), text


@pytest.mark.parametrize(
    ("arguments", "text"),
    [
        (
            {"query": "none", "project_id": 3},
            "🔍 No work packages found matching 'none' in project #3 (active only)",
        ),
        (
            {"query": "none", "active_only": False},
            "🔍 No work packages found matching 'none'",
        ),
    ],
)
async def test_an_empty_search_states_what_it_searched(arguments, text, tool_text):
    assert await tool_text("search_work_packages", _Client([]), **arguments) == text


async def test_children_name_their_parent_in_the_heading(tool_text):
    text = await tool_text(
        "list_work_package_children", _Client(ROWS[:2]), work_package_id=9
    )
    assert text.startswith(
        "✅ **Children of Work Package #9**: Found 2 work packages\n\n"
        "### 📋 #1: Calibrate\n"
    ), text


# get_work_package's text of a work package with every reference set: each
# with its ID, the project-based ID leading, both versions.
DETAIL = (
    "✅ Work Package OPT-4711 (#4711)\n\n"
    "**Subject**: Calibrate\n\n"
    "**Type**: Task (ID: 1)\n"
    "**Status**: New (ID: 1)\n"
    "**Priority**: Normal (ID: 8)\n"
    "**Project**: CS Tasks (ID: 98, identifier: tasks)\n"
    "**Assignee**: Ada Lovelace (ID: 5)\n"
    "**Parent**: #9 Bench\n"
    "**Version**: Sprint 12 (ID: 3)\n"
    "**Version**: Release 3 (ID: 4)\n"
    "**Start Date**: 2026-11-02\n"
    "**Due Date**: 2026-11-21\n"
    "**Scheduling mode**: manual (its dates stay as set; OpenProject may switch "
    "it to automatic when it gets a predecessor)\n"
    "**Created**: 2026-10-28T09:12:00.120Z\n"
    "**Updated**: 2026-11-18T13:06:23.457Z\n\n"
    "**Description**:\nMeasure twice.\n\n"
    "**Progress**: 40%\n"
    "**Lock Version**: 1\n"
)


async def test_get_work_package_states_every_fact(tool_text):
    single = hal.work_package(
        4711,
        "Calibrate",
        displayId="OPT-4711",
        startDate="2026-11-02",
        dueDate="2026-11-21",
        percentageDone=40,
        scheduleManually=True,
        description={"format": "markdown", "raw": "Measure twice."},
        _links={
            "assignee": {"href": "/api/v3/users/5", "title": "Ada Lovelace"},
            "parent": {"href": "/api/v3/work_packages/9", "title": "Bench"},
            "version": {"href": "/api/v3/versions/3", "title": "Sprint 12"},
            "targetVersions": [
                {"href": "/api/v3/versions/3", "title": "Sprint 12"},
                {"href": "/api/v3/versions/4", "title": "Release 3"},
            ],
        },
    )
    text = await tool_text(
        "get_work_package", _Client(single=single), work_package_id=4711
    )
    assert text == DETAIL


async def test_get_work_package_without_names_or_a_project_based_id(tool_text):
    """Names OpenProject doesn't send read "Unknown", with the ID; the
    number leads when displayId is the number as text."""
    single = hal.work_package(4711, "Calibrate", displayId="4711")
    single["_embedded"] = {
        **single["_embedded"],
        "type": {"id": 1},
        "status": {"id": 1, "isClosed": False},
        "priority": {"id": 8},
    }
    for link in ("type", "status", "priority"):
        single["_links"][link] = {"href": single["_links"][link]["href"]}
    text = await tool_text(
        "get_work_package", _Client(single=single), work_package_id=4711
    )
    assert text.startswith(
        "✅ Work Package #4711\n\n**Subject**: Calibrate\n\n"
        "**Type**: Unknown (ID: 1)\n"
        "**Status**: Unknown (ID: 1)\n"
        "**Priority**: Unknown (ID: 8)\n"
    ), text


@pytest.mark.parametrize(
    ("status", "line"),
    [
        ({"id": 8, "name": "Rejected", "isClosed": True}, "### ✅ #1: S\n"),
        (
            {"id": 9, "name": "Done (review)", "isClosed": False},
            "### ⚪ #1: S\n",
        ),
    ],
    ids=["closed, by its flag only", "open, named done"],
)
async def test_an_embedded_status_is_closed_by_its_flag_not_its_name(
    status, line, tool_text
):
    """An embedded status's isClosed decides, as 1.x's lists read it, not
    its name, as 2.0's did until #569: a status's name says nothing about
    whether it is closed."""
    row = {**hal.listed_work_package(1, "S"), "_embedded": {"status": status}}
    text = await tool_text("list_work_packages", _Client([row]))
    assert line in text
    assert ("(CLOSED)" in text) is status["isClosed"]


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
        "is_closed": False,
        "priority": {"id": 7, "name": "Immediate"},
        "assignee": {"id": 5, "name": "Ada Lovelace"},
        "parent": {"id": 9, "name": "Bench", "display_id": None},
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
    assert data["notices"][1]["message"] == (
        "Only the first 2000 of 2100 matching work packages were checked "
        "against percentage_done_max (safety limit), so there are at least 0 in "
        "the percentage range. Narrow the other filters (project_id, type_ids, "
        "...) to see them all."
    )
    assert data["page"]["truncated"] is True and data["page"]["total_exact"] is False


async def test_search_publishes_what_it_searched(call_tool):
    """The query, project and open-only flag the text states are published
    too (#277 area 5, decision 4 (a))."""
    result = await call_tool(
        "search_work_packages",
        {"query": "none", "project_id": 3, "active_only": True},
        _Client([]),
    )
    data = result.structured_content
    assert set(data) == {
        "items",
        "page",
        "notices",
        "query",
        "project_id",
        "active_only",
    }
    assert (data["query"], data["project_id"], data["active_only"]) == (
        "none",
        3,
        True,
    )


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
        "is_closed": False,
        "priority": {"id": 8, "name": "Normal"},
        "project": {"id": 98, "name": "CS Tasks", "identifier": "tasks"},
        "assignee": None,
        "parent": None,
        "versions": [
            {"id": 3, "name": "Sprint 12"},
            {"id": 4, "name": "Release 3"},
        ],
        "category": None,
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
