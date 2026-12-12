"""Filter JSON, validation and output of the work package listing tools. Network-free.

Covers list_work_packages and search_work_packages: the exact OpenProject
filters and sort order each one sends, the page number it asks for, the
validation errors it returns without calling the API, and the text it renders.
list_work_packages also covers the use cases of the shortcut listings it
replaced (#140): overdue_only, due_within_days, unassigned_only,
created_within_days, priority_ids and percentage_done_min + sort_by.
"""

import datetime as dt
import json
import re

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal
from pydantic import ValidationError
from tool_args import validate_args

from openproject_mcp.services import work_packages as wp_queries
from openproject_mcp.tools import work_packages as wp

TODAY = dt.date(2026, 12, 1)
OPEN = {"status": {"operator": "o", "values": []}}
ANY_STATUS = {"status": {"operator": "*", "values": []}}
OVERDUE = {"dueDate": {"operator": "<t-", "values": ["1"]}}
DUE_TODAY_TO_WEEK = {
    "dueDate": {"operator": "<>d", "values": ["2026-12-01", "2026-12-08"]}
}
ASSIGNEE_3 = {"assignee": {"operator": "=", "values": ["3"]}}
UNASSIGNED = {"assignee": {"operator": "!*", "values": []}}
PRIO_3_4 = {"priority": {"operator": "=", "values": ["3", "4"]}}
TYPE_1_2 = {"type": {"operator": "=", "values": ["1", "2"]}}
DUE_DATE_FIRST = [["dueDate", "asc"]]


class _FrozenDate(dt.date):
    """datetime.date whose today() is fixed, so date filters are deterministic."""

    @classmethod
    def today(cls):
        return cls(TODAY.year, TODAY.month, TODAY.day)


@pytest.fixture(autouse=True)
def frozen_today(monkeypatch):
    # The tool module does `from datetime import date`; patching its name
    # freezes the "today" list_work_packages computes and passes on.
    monkeypatch.setattr(wp, "date", _FrozenDate)


class _Client:
    """Records get_work_packages calls and serves a fixed collection."""

    def __init__(self, elements=(), total=None):
        self.elements = [dict(e) for e in elements]
        self.total = len(self.elements) if total is None else total
        self.calls = []

    async def get_statuses(self):
        return hal.statuses_collection()

    async def get_work_packages(self, **kwargs):
        self.calls.append(kwargs)
        page = kwargs.get("offset") or 1
        size = kwargs.get("page_size") or 20
        start = (page - 1) * size
        return {
            "total": self.total,
            "_embedded": {
                "elements": [dict(e) for e in self.elements[start : start + size]]
            },
        }


class _Failing:
    async def get_work_packages(self, **kwargs):
        raise RuntimeError("boom")


@pytest.fixture
def client():
    return _Client()


def _filters(fake, call=0):
    raw = fake.calls[call]["filters"]
    return None if raw is None else json.loads(raw)


def _sort(fake, call=0):
    raw = fake.calls[call]["sort_by"]
    return None if raw is None else json.loads(raw)


# A listed work package's links, as OpenProject 15-18 send them: a list
# embeds nothing, and links the type, status and priority, titled with their
# names (the recorded tests/contract/fixtures/<major>/work_packages_*.json).
LISTED_LINKS = {
    "type": {"href": "/api/v3/types/1", "title": "Task"},
    "status": {"href": "/api/v3/statuses/1", "title": "New"},
    "priority": {"href": "/api/v3/priorities/8", "title": "Normal"},
    "assignee": {"href": None},
    "parent": {"href": None},
}


def _wp(wp_id, subject, due=None, pct=None, created=None):
    item = {
        "_type": "WorkPackage",
        "id": wp_id,
        "subject": subject,
        "startDate": None,
        "dueDate": due,
        "percentageDone": pct,
        "_links": dict(LISTED_LINKS),
    }
    if created is not None:
        item["createdAt"] = created
    return item


# --- list_work_packages: filters ---------------------------------------------


async def test_default_lists_open_work_packages_first_page(client, tool_text):
    await tool_text("list_work_packages", client)
    assert client.calls == [
        {
            "project_id": None,
            "filters": json.dumps([OPEN]),
            "offset": 1,
            "page_size": 20,
            "sort_by": None,
            "scope": "projects",  # no project: nothing to scope
        }
    ]


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({"active_only": False}, [ANY_STATUS]),
        (
            {"status_ids": " 1, 7,,"},
            [{"status": {"operator": "=", "values": ["1", "7"]}}],
        ),
        (
            {"status_ids": "13", "active_only": False, "overdue_only": False},
            [{"status": {"operator": "=", "values": ["13"]}}],
        ),
        ({"assignee_id": 3}, [OPEN, {"assignee": {"operator": "=", "values": ["3"]}}]),
        (
            {"assignee_id": 3, "unassigned_only": True},
            [OPEN, {"assignee": {"operator": "!*", "values": []}}],
        ),
        (
            {"priority_ids": "3, 4", "type_ids": "1", "version_ids": "12,13"},
            [
                OPEN,
                {"priority": {"operator": "=", "values": ["3", "4"]}},
                {"type": {"operator": "=", "values": ["1"]}},
                {"version": {"operator": "=", "values": ["12", "13"]}},
            ],
        ),
        ({"priority_ids": ",", "type_ids": " ", "version_ids": ",,"}, [OPEN]),
        (
            {"due_after": "2026-12-01", "due_before": "2026-12-31"},
            [
                OPEN,
                {
                    "dueDate": {
                        "operator": "<>d",
                        "values": ["2026-12-01", "2026-12-31"],
                    }
                },
            ],
        ),
        (
            {"due_before": "2026-12-31"},
            [OPEN, {"dueDate": {"operator": "<>d", "values": ["", "2026-12-31"]}}],
        ),
        (
            {"due_after": "2026-12-01"},
            [OPEN, {"dueDate": {"operator": "<>d", "values": ["2026-12-01", ""]}}],
        ),
        (
            {"created_after": "2026-11-01", "updated_after": "2026-11-15"},
            [
                OPEN,
                {"createdAt": {"operator": "<>d", "values": ["2026-11-01", ""]}},
                {"updatedAt": {"operator": "<>d", "values": ["2026-11-15", ""]}},
            ],
        ),
        (
            # One percentageDone filter only (#228): the max is applied here.
            {"percentage_done_min": 20, "percentage_done_max": 80},
            [OPEN, {"percentageDone": {"operator": ">=", "values": ["20"]}}],
        ),
        (
            {"percentage_done_min": 50, "percentage_done_max": 50},
            [OPEN, {"percentageDone": {"operator": "=", "values": ["50"]}}],
        ),
        (
            {"percentage_done_min": 0, "percentage_done_max": 30},
            [OPEN, {"percentageDone": {"operator": "<=", "values": ["30"]}}],
        ),
        (
            {"percentage_done_min": 70, "percentage_done_max": 100},
            [OPEN, {"percentageDone": {"operator": ">=", "values": ["70"]}}],
        ),
        (
            {"percentage_done_min": 0},
            [OPEN, {"percentageDone": {"operator": ">=", "values": ["0"]}}],
        ),
        (
            {"percentage_done_max": 100},
            [OPEN, {"percentageDone": {"operator": "<=", "values": ["100"]}}],
        ),
        ({"author_id": 4}, [OPEN, {"author": {"operator": "=", "values": ["4"]}}]),
        ({"parent_id": 101}, [OPEN, {"parent": {"operator": "=", "values": ["101"]}}]),
        (
            {"parent_id": 101, "no_parent_only": True},
            [OPEN],  # no server filter: is_top_level (#173)
        ),
        # The use cases of the shortcut listings removed in #140.
        # overdue: open work due before today, with the other filters
        (
            {"overdue_only": True, "assignee_id": 3},
            [OPEN, ASSIGNEE_3, OVERDUE],
        ),
        (
            {
                "overdue_only": True,
                "assignee_id": 3,
                "priority_ids": "3, 4",
                "type_ids": "1,2",
            },
            [OPEN, ASSIGNEE_3, PRIO_3_4, TYPE_1_2, OVERDUE],
        ),
        ({"overdue_only": True, "priority_ids": ",", "type_ids": " "}, [OPEN, OVERDUE]),
        # due soon: from today to today + N, both included
        ({"due_within_days": 7}, [OPEN, DUE_TODAY_TO_WEEK]),
        (
            {"due_within_days": 0},
            [OPEN, {"dueDate": {"operator": "<>d", "values": ["2026-12-01"] * 2}}],
        ),
        (
            {"due_within_days": 30, "assignee_id": 3, "priority_ids": "3,4"},
            [
                OPEN,
                ASSIGNEE_3,
                PRIO_3_4,
                {
                    "dueDate": {
                        "operator": "<>d",
                        "values": ["2026-12-01", "2026-12-31"],
                    }
                },
            ],
        ),
        (
            {"due_within_days": 7, "active_only": False},
            [ANY_STATUS, DUE_TODAY_TO_WEEK],
        ),
        # unassigned
        ({"unassigned_only": True}, [OPEN, UNASSIGNED]),
        (
            {
                "unassigned_only": True,
                "active_only": False,
                "priority_ids": "3,4",
                "type_ids": "1, 2",
            },
            [ANY_STATUS, UNASSIGNED, PRIO_3_4, TYPE_1_2],
        ),
        # created recently: createdAt "less than N days ago"
        (
            {"created_within_days": 7},
            [OPEN, {"createdAt": {"operator": ">t-", "values": ["7"]}}],
        ),
        (
            {
                "created_within_days": 3,
                "active_only": False,
                "assignee_id": 3,
                "type_ids": "1,2",
            },
            [
                ANY_STATUS,
                ASSIGNEE_3,
                TYPE_1_2,
                {"createdAt": {"operator": ">t-", "values": ["3"]}},
            ],
        ),
        # high priority: the caller names the priority IDs (see list_priorities)
        (
            {"priority_ids": "8", "active_only": False, "assignee_id": 3},
            [ANY_STATUS, ASSIGNEE_3, {"priority": {"operator": "=", "values": ["8"]}}],
        ),
        # nearly complete
        (
            {"percentage_done_min": 95, "active_only": False, "assignee_id": 3},
            [
                ANY_STATUS,
                ASSIGNEE_3,
                {"percentageDone": {"operator": ">=", "values": ["95"]}},
            ],
        ),
    ],
)
async def test_list_filters(client, kwargs, expected, tool_text):
    await tool_text("list_work_packages", client, project_id=5, **kwargs)
    assert client.calls[0]["project_id"] == 5
    assert _filters(client) == expected


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"active_only": False},
        {"due_before": "2030-01-01", "due_after": "2029-01-01"},
        {"due_within_days": 7},
        {"due_within_days": 7, "due_before": "2030-01-01"},
    ],
)
async def test_overdue_only_forces_open_status_and_due_before_today(
    client, extra, tool_text
):
    """overdue_only wins over active_only, due_within_days and due_before/after."""
    await tool_text("list_work_packages", client, overdue_only=True, **extra)
    # due one or more days ago, relative to the server's today (#95)
    assert _filters(client) == [OPEN, OVERDUE]


async def test_status_ids_win_over_overdue_only_status_but_keep_its_due_filter(
    client,
    tool_text,
):
    await tool_text("list_work_packages", client, overdue_only=True, status_ids="13")
    assert _filters(client) == [
        {"status": {"operator": "=", "values": ["13"]}},
        OVERDUE,
    ]


@pytest.mark.parametrize(
    "extra",
    [
        {"due_before": "2030-01-01"},
        {"due_after": "2029-01-01"},
        {"due_before": "2030-01-01", "due_after": "2029-01-01"},
    ],
)
async def test_due_within_days_wins_over_due_before_and_after(client, extra, tool_text):
    await tool_text("list_work_packages", client, due_within_days=7, **extra)
    assert _filters(client) == [OPEN, DUE_TODAY_TO_WEEK]


async def test_created_within_days_wins_over_created_after(client, tool_text):
    await tool_text(
        "list_work_packages", client, created_within_days=3, created_after="2020-01-01"
    )
    assert _filters(client) == [
        OPEN,
        {"createdAt": {"operator": ">t-", "values": ["3"]}},
    ]


async def test_blank_status_ids_send_no_filter_at_all(client):
    # Called directly: over MCP the schema turns " , " into [] first.
    await wp.list_work_packages(status_ids=" , ", client=client)
    assert client.calls[0]["filters"] is None


@pytest.mark.parametrize("blank", [[], " , ", ""])
async def test_blank_status_ids_over_mcp_send_no_filter_at_all(call_tool, blank):
    """Over MCP a blank status_ids arrives as [] (params.as_id_list), and still
    means every status, not the default open-only one (#314)."""
    fake = _Client()
    result = await call_tool("list_work_packages", {"status_ids": blank}, fake)
    assert not result.is_error, result.content
    assert fake.calls[0]["filters"] is None


async def test_blank_status_ids_over_mcp_win_over_overdue_only(call_tool):
    fake = _Client()
    arguments = {"status_ids": [], "overdue_only": True}
    result = await call_tool("list_work_packages", arguments, fake)
    assert not result.is_error, result.content
    assert json.loads(fake.calls[0]["filters"]) == [OVERDUE]


async def test_omitted_status_ids_over_mcp_keep_open_only(call_tool):
    fake = _Client()
    result = await call_tool("list_work_packages", {}, fake)
    assert not result.is_error, result.content
    assert json.loads(fake.calls[0]["filters"]) == [OPEN]


def test_empty_status_ids_send_no_status_filter():
    assert wp_queries.list_filters(status_ids=[]) == []
    assert wp_queries.list_filters(status_ids=None) == [OPEN]


async def test_all_filters_combined(client, tool_text):
    await tool_text(
        "list_work_packages",
        client,
        project_id=5,
        status_ids="1,7",
        assignee_id=3,
        type_ids="1",
        due_before="2026-12-31",
        percentage_done_min=10,
        author_id=4,
        parent_id=101,
    )
    names = [next(iter(f)) for f in _filters(client)]
    assert names == [
        "status",
        "assignee",
        "type",
        "dueDate",
        "percentageDone",
        "author",
        "parent",
    ]


# --- list_work_packages: validation ------------------------------------------


async def test_percentage_min_above_max_is_rejected_without_calling_api(
    client, tool_text
):
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text(
            "list_work_packages", client, percentage_done_min=80, percentage_done_max=20
        )
    assert str(caught.value) == (
        "Invalid input: Failed to list work packages: "
        "percentage_done_min cannot be greater than percentage_done_max"
    )
    assert client.calls == []


# An argument error reaches the registration as InvalidArgument, from a
# service or from the shared paging check, so each tool words them one way
# (#429): "Failed to list work packages: ...", "Failed to search work packages: ...".
FAILED_TO_LIST = "Failed to list work packages: "
FAILED_TO_SEARCH = "Failed to search work packages: "


@pytest.mark.parametrize(
    "kwargs, message",
    [
        (
            {"percentage_done_min": -1},
            FAILED_TO_LIST + "percentage_done_min must be between 0 and 100",
        ),
        (
            {"percentage_done_min": 101},
            FAILED_TO_LIST + "percentage_done_min must be between 0 and 100",
        ),
        (
            {"percentage_done_max": -1},
            FAILED_TO_LIST + "percentage_done_max must be between 0 and 100",
        ),
        (
            {"percentage_done_max": 101},
            FAILED_TO_LIST + "percentage_done_max must be between 0 and 100",
        ),
        ({"offset": -1}, FAILED_TO_LIST + "offset must be >= 0"),
        ({"page_size": 0}, FAILED_TO_LIST + "page_size must be between 1 and 100"),
        ({"page_size": 101}, FAILED_TO_LIST + "page_size must be between 1 and 100"),
    ],
)
async def test_list_validation_errors_do_not_call_api(client, kwargs, message):
    # Called directly: over MCP the schema rejects these values first.
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await wp.list_work_packages(**kwargs, client=client)
    assert str(caught.value) == f"Invalid input: {message}"
    assert client.calls == []


@pytest.mark.parametrize(
    "bounds,named",
    [
        ((-10, 50), "percentage_done_min"),
        ((20, 150), "percentage_done_max"),
        ((-5, 101), "percentage_done_min"),
    ],
)
async def test_percentage_range_out_of_bounds_is_rejected(client, bounds, named):
    """Both bounds are checked against 0-100 when both are given (#92).

    Called directly: over MCP the schema rejects these values first."""
    low, high = bounds
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await wp.list_work_packages(
            percentage_done_min=low, percentage_done_max=high, client=client
        )
    assert f"{named} must be between 0 and 100" in str(caught.value)
    assert client.calls == []


# --- list_work_packages: paging and output ------------------------------------


async def test_offset_is_translated_to_page_number_and_footer(tool_text):
    fake = _Client([_wp(i, f"Task {i}") for i in range(1, 46)])
    result = await tool_text("list_work_packages", fake, offset=20, page_size=10)
    assert [(c["offset"], c["page_size"]) for c in fake.calls] == [(3, 10)]
    # The header counts the whole result, not the page of 10 (#233).
    assert result.startswith("✅ Found 45 work packages:\n\n### 📋 #21: Task 21")
    assert "#31:" not in result
    assert "Showing 21-30 of 45 work packages total" in result
    assert "Use `offset=30` to see the next page" in result


async def test_list_output_says_the_list_is_whole_when_everything_fits(tool_text):
    """No next page: the footer says the list is whole (#368)."""
    result = await tool_text("list_work_packages", _Client(hal.WORK_PACKAGES))
    assert result.startswith("✅ Found 2 work packages:")
    assert result.endswith(
        "\n📄 **Pagination**: Showing 1-2 of 2 work packages total: the whole list\n"
    )
    assert "offset=" not in result


async def test_list_empty(client, tool_text):
    assert await tool_text("list_work_packages", client) == "No work packages found."


async def test_list_page_past_the_end_keeps_the_total(tool_text):
    """45 work packages, asked for offset 60: not "none found", but the 45
    and where the page is (#233)."""
    fake = _Client([_wp(i, f"Task {i}") for i in range(1, 46)])
    result = await tool_text("list_work_packages", fake, offset=60)
    assert result == (
        "✅ Found 45 work packages\n"
        "\n📄 **Pagination**: offset 60 is past the end (45 work packages total)\n"
    )


UNSET_NOTE = (
    "Work packages whose progress is not set are not included: "
    "OpenProject's filter leaves them out."
)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"percentage_done_min": 0},
        {"percentage_done_max": 100},
        {"percentage_done_min": 0, "percentage_done_max": 100},
        {"percentage_done_min": 50, "percentage_done_max": 50},
    ],
)
async def test_percentage_filters_say_unset_progress_is_left_out(
    client, kwargs, tool_text
):
    """OpenProject's percentageDone filter drops null progress, even for 0-100
    (#192), so an empty answer says why instead of looking like "none"."""
    result = await tool_text("list_work_packages", client, **kwargs)
    assert result.startswith("No work packages found.")
    assert UNSET_NOTE in result
    assert "List without percentage_done_min and percentage_done_max" in result


async def test_unset_progress_note_follows_the_listing_and_footer(tool_text):
    result = await tool_text(
        "list_work_packages",
        _Client([_wp(i, f"T{i}", pct=90) for i in range(1, 4)]),
        percentage_done_min=80,
        page_size=2,
    )
    assert result.index("Showing 1-2 of 3 work packages total") < result.index(
        UNSET_NOTE
    )
    assert result.endswith(
        "\nℹ️ Work packages whose progress is not set are not included: "
        "OpenProject's filter leaves them out. List without percentage_done_min "
        "and percentage_done_max to see them too.\n"
    )


@pytest.mark.parametrize(
    "kwargs", [{}, {"active_only": False}, {"sort_by": "-percentage_done"}]
)
async def test_no_unset_progress_note_without_percentage_filters(kwargs, tool_text):
    result = await tool_text(
        "list_work_packages",
        _Client([_wp(1, "T1", pct=None), _wp(2, "T2", pct=0)]),
        **kwargs,
    )
    assert UNSET_NOTE not in result


# --- search_work_packages ------------------------------------------------------


async def test_search_rejects_a_blank_query(client, tool_text):
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text("search_work_packages", client, query="   ")
    assert (
        str(caught.value)
        == f"Invalid input: {FAILED_TO_SEARCH}Search query cannot be empty"
    )
    assert client.calls == []


async def test_search_rejects_an_empty_query(client):
    # Called directly: over MCP the schema (min_length=1) rejects "" first.
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await wp.search_work_packages(query="", client=client)
    assert (
        str(caught.value)
        == f"Invalid input: {FAILED_TO_SEARCH}Search query cannot be empty"
    )
    assert client.calls == []


@pytest.mark.parametrize("active_only, status", [(True, OPEN), (False, ANY_STATUS)])
async def test_search_filters(client, active_only, status, tool_text):
    await tool_text(
        "search_work_packages",
        client,
        query="  laser ",
        project_id=98,
        active_only=active_only,
    )
    assert client.calls[0]["project_id"] == 98
    assert client.calls[0]["offset"] == 1
    assert _filters(client) == [
        {"subjectOrId": {"operator": "**", "values": ["laser"]}},
        status,
    ]


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        (
            {"project_id": 5},
            "🔍 No work packages found matching 'nope' in project #5 (active only)",
        ),
        ({"active_only": False}, "🔍 No work packages found matching 'nope'"),
    ],
)
async def test_search_no_results(client, kwargs, expected, tool_text):
    assert (
        await tool_text("search_work_packages", client, query="nope", **kwargs)
        == expected
    )


async def test_search_results(tool_text):
    result = await tool_text(
        "search_work_packages", _Client(hal.WORK_PACKAGES, total=2), query="laser"
    )
    assert result.startswith(
        "🔍 **Search Results for 'laser'** (active only): Found 2 work packages\n\n### "
    )
    assert result.count("Found") == 1  # one header, not two (#194)
    assert "#101: Calibrate laser module" in result


async def test_search_paging(tool_text):
    fake = _Client([_wp(i, f"Hit {i}") for i in range(1, 31)])
    result = await tool_text(
        "search_work_packages", fake, query="Hit", offset=10, page_size=10
    )
    assert fake.calls[0]["offset"] == 2
    assert "Showing 11-20 of 30 work packages total" in result


async def test_search_page_past_the_end_keeps_the_total(tool_text):
    """30 hits, asked for offset 40: not "no match", but the 30 and where the
    page is (#233)."""
    fake = _Client([_wp(i, f"Hit {i}") for i in range(1, 31)])
    result = await tool_text("search_work_packages", fake, query="Hit", offset=40)
    assert result == (
        "🔍 **Search Results for 'Hit'** (active only): Found 30 work packages\n"
        "\n📄 **Pagination**: offset 40 is past the end (30 work packages total)\n"
    )


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"offset": -5}, "offset must be >= 0"),
        ({"page_size": 0}, "page_size must be between 1 and 100"),
        ({"page_size": 500}, "page_size must be between 1 and 100"),
    ],
)
async def test_search_paging_validation(client, kwargs, message):
    # Called directly: over MCP the schema rejects these values first.
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await wp.search_work_packages(query="x", **kwargs, client=client)
    # Worded like search's other argument errors (#429).
    assert str(caught.value) == f"Invalid input: {FAILED_TO_SEARCH}{message}"
    assert client.calls == []


# --- list_work_packages: sort order -------------------------------------------


@pytest.mark.parametrize(
    "sort_by, order",
    [
        ("due_date", [["dueDate", "asc"]]),
        ("-due_date", [["dueDate", "desc"]]),
        ("created_at", [["createdAt", "asc"]]),
        ("-created_at", [["createdAt", "desc"]]),
        ("updated_at", [["updatedAt", "asc"]]),
        ("-updated_at", [["updatedAt", "desc"]]),
        ("priority", [["priority", "asc"]]),
        ("-priority", [["priority", "desc"]]),
        ("percentage_done", [["percentageDone", "asc"]]),
        ("-percentage_done", [["percentageDone", "desc"]]),
    ],
)
async def test_sort_by_is_sent_as_openproject_sort_order(
    client, sort_by, order, tool_text
):
    """The server sorts before paging, so the page holds the first items (#124)."""
    await tool_text("list_work_packages", client, sort_by=sort_by)
    assert _sort(client) == order


@pytest.mark.parametrize("sort_by", [None, ""])
def test_sort_order_without_sort_by_is_none(sort_by):
    assert wp_queries.sort_order(sort_by) is None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"overdue_only": True},
        {"due_within_days": 7},
        {"due_within_days": 0},  # 0 is falsy, still a due-soon listing
        {"overdue_only": True, "due_within_days": 7},
    ],
)
async def test_overdue_and_due_soon_default_to_earliest_due_first(
    client, kwargs, tool_text
):
    """Most overdue / soonest due first, as the shortcut listings did (#124)."""
    await tool_text("list_work_packages", client, **kwargs)
    assert _sort(client) == DUE_DATE_FIRST


@pytest.mark.parametrize("kwargs", [{"overdue_only": True}, {"due_within_days": 7}])
async def test_explicit_sort_by_overrides_the_due_date_default(
    client, kwargs, tool_text
):
    await tool_text("list_work_packages", client, sort_by="-priority", **kwargs)
    assert _sort(client) == [["priority", "desc"]]


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"due_before": "2026-12-31"},
        {"created_within_days": 7},
        {"unassigned_only": True},
        {"percentage_done_min": 80},
    ],
)
async def test_other_listings_leave_the_order_to_openproject(client, kwargs, tool_text):
    await tool_text("list_work_packages", client, **kwargs)
    assert client.calls[0]["sort_by"] is None


async def test_nearly_complete_is_most_complete_first(client, tool_text):
    await tool_text(
        "list_work_packages", client, percentage_done_min=80, sort_by="-percentage_done"
    )
    assert _filters(client) == [
        OPEN,
        {"percentageDone": {"operator": ">=", "values": ["80"]}},
    ]
    assert _sort(client) == [["percentageDone", "desc"]]


async def test_sort_order_is_sent_with_every_page_fetched(tool_text):
    """An offset that spans two server pages keeps the order on both."""
    fake = _Client([_wp(i, f"T{i}") for i in range(1, 31)])
    await tool_text(
        "list_work_packages", fake, offset=5, page_size=10, sort_by="-created_at"
    )
    assert [c["offset"] for c in fake.calls] == [1, 2]
    assert [_sort(fake, i) for i in (0, 1)] == [[["createdAt", "desc"]]] * 2


@pytest.mark.parametrize("sort_by", ["name", "due", "-", "+due_date", "dueDate"])
async def test_invalid_sort_by_is_rejected_without_calling_api(client, sort_by):
    # A direct call skips FastMCP's schema check, so this reaches the service's own.
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await wp.list_work_packages(sort_by=sort_by, client=client)
    assert str(caught.value) == (
        "Invalid input: Failed to list work packages: sort_by must be one of "
        "due_date, created_at, updated_at, priority, percentage_done "
        "(prefix - to reverse)"
    )
    assert client.calls == []


# --- list_work_packages: parameter schema --------------------------------------


@pytest.mark.parametrize(
    "arguments",
    [
        {"sort_by": "-percentage_done"},
        {"sort_by": "due_date"},
        {"due_within_days": 0},
        {"due_within_days": 365},
        {"created_within_days": 1},
        {"created_within_days": 365},
    ],
)
def test_schema_accepts(arguments):
    validate_args(wp.list_work_packages, **arguments)


@pytest.mark.parametrize(
    "arguments",
    [
        {"sort_by": "name"},
        {"sort_by": "--due_date"},
        {"due_within_days": -1},
        {"due_within_days": 366},
        {"created_within_days": 0},
        {"created_within_days": 366},
    ],
)
def test_schema_rejects(arguments):
    with pytest.raises(ValidationError):
        validate_args(wp.list_work_packages, **arguments)


# --- list_work_packages: overdue and due-soon output ---------------------------


async def test_overdue_shows_days_overdue_in_server_order(tool_text, call_tool):
    fake = _Client(
        [
            _wp(2, "Ten days late", due="2026-11-21"),
            _wp(1, "One day late", due="2026-11-30"),
            _wp(3, "No due date"),
        ]
    )
    result = await tool_text("list_work_packages", fake, overdue_only=True)
    assert result.startswith("✅ Found 3 work packages:")
    order = [result.index(f"#{i}:") for i in (2, 1, 3)]
    assert order == sorted(order)  # the server's (due date) order is kept
    assert "Due: 2026-11-21 ⚠️ **10 days overdue**" in result
    assert "Due: 2026-11-30 ⚠️ **1 day overdue**" in result
    assert result.count("overdue**") == 2
    data = (
        await call_tool("list_work_packages", {"overdue_only": True}, fake)
    ).structured_content
    assert [item["days_overdue"] for item in data["items"]] == [10, 1, None]
    assert {item["days_left"] for item in data["items"]} == {None}


@pytest.mark.parametrize("arguments", [{"overdue_only": True}, {"due_within_days": 7}])
async def test_an_unreadable_due_date_is_an_internal_error(arguments, tool_text):
    """OpenProject 15-18 send dates as YYYY-MM-DD: the strict mapping (#277,
    Q6 (a)) refuses another, where 1.x printed it as it came, without a day
    count."""
    fake = _Client([_wp(4, "Garbled date", due="30/11/2026")])
    with pytest.raises(
        ToolError, match=r"^Internal error: Failed to list work packages"
    ):
        await tool_text("list_work_packages", fake, **arguments)


async def test_due_soon_shows_days_left_in_server_order(tool_text, call_tool):
    fake = _Client(
        [
            _wp(2, "Today", due="2026-12-01"),
            _wp(3, "Tomorrow", due="2026-12-02"),
            _wp(1, "In five days", due="2026-12-06"),
            _wp(4, "No due date"),
        ]
    )
    result = await tool_text("list_work_packages", fake, due_within_days=7)
    order = [result.index(f"#{i}:") for i in (2, 3, 1, 4)]
    assert order == sorted(order)
    assert "Due: 2026-12-01 🔴 **Due today!**" in result
    assert "Due: 2026-12-02 🟠 **Due tomorrow**" in result
    assert "Due: 2026-12-06 ⏰ **Due in 5 days**" in result
    data = (
        await call_tool("list_work_packages", {"due_within_days": 7}, fake)
    ).structured_content
    assert [item["days_left"] for item in data["items"]] == [0, 1, 5, None]
    assert {item["days_overdue"] for item in data["items"]} == {None}


async def test_day_counts_do_not_change_the_fetched_work_packages(tool_text):
    fake = _Client([_wp(1, "Late", due="2026-11-30")])
    await tool_text("list_work_packages", fake, overdue_only=True)
    assert "_days_overdue" not in fake.elements[0]


@pytest.mark.parametrize("kwargs", [{}, {"due_before": "2026-12-31"}])
async def test_plain_listing_shows_no_day_counts(kwargs, tool_text):
    result = await tool_text(
        "list_work_packages", _Client([_wp(1, "Late", due="2026-11-30")]), **kwargs
    )
    assert "  Due: 2026-11-30\n" in result
    assert "overdue**" not in result and "Due tomorrow" not in result


@pytest.mark.parametrize(
    "kwargs",
    [
        {"overdue_only": True},
        {"due_within_days": 7},
        {"unassigned_only": True},
        {"created_within_days": 7},
        {"priority_ids": "8"},
        {"percentage_done_min": 80, "sort_by": "-percentage_done"},
    ],
)
@pytest.mark.parametrize("total, cut", [(2, False), (40, True)])
async def test_cut_listings_say_so(tool_text, kwargs, total, cut):
    """A list cut at page_size ends with a paging notice (#121)."""
    fake = _Client(
        [_wp(i, f"T{i}", due="2026-11-20", pct=90) for i in range(1, 3)],
        total=total,
    )
    result = await tool_text("list_work_packages", fake, page_size=2, **kwargs)
    assert fake.calls[0]["page_size"] == 2
    assert ("Showing 1-2 of 40 work packages total" in result) is cut
    assert ("Use `offset=2` to see the next page" in result) is cut


@pytest.mark.parametrize(
    "kwargs",
    [{"overdue_only": True}, {"due_within_days": 3}, {"unassigned_only": True}],
)
async def test_empty_listing(client, kwargs, tool_text):
    assert (
        await tool_text("list_work_packages", client, **kwargs)
        == "No work packages found."
    )


# --- no_parent_only: OpenProject has no "no parent" filter (#173) -------------


def _row(wp_id, parent=None):
    href = f"/api/v3/work_packages/{parent}" if parent else None
    row = _wp(wp_id, f"WP {wp_id}")
    row["_links"]["parent"] = {"href": href}
    return row


# ids 1-30; every third one is top-level (3, 6, ..., 30: 10 of them)
TREE = [_row(i, None if i % 3 == 0 else 99) for i in range(1, 31)]


async def test_no_parent_only_keeps_top_level_rows_and_pages_over_them(tool_text):
    fake = _Client(TREE)
    result = await tool_text(
        "list_work_packages",
        fake,
        project_id=5,
        no_parent_only=True,
        parent_id=101,
        offset=2,
        page_size=3,
    )
    # No parent filter is sent (OpenProject rejects "!*"); the other filters are.
    assert _filters(fake) == [OPEN]
    assert fake.calls[0]["project_id"] == 5
    shown = [int(i) for i in re.findall(r"### .* #(\d+):", result)]
    assert shown == [9, 12, 15]
    # Paging counts the top-level rows only.
    assert "Showing 3-5 of 10 work packages total" in result
    assert "Use `offset=5` to see the next page" in result
    assert "safety limit" not in result


async def test_no_parent_only_keeps_the_sort_order_on_every_page(tool_text):
    rows = [_row(i, None if i % 50 == 0 else 7) for i in range(1, 700)]
    fake = _Client(rows)
    await tool_text(
        "list_work_packages", fake, no_parent_only=True, sort_by="-priority"
    )
    assert [c["offset"] for c in fake.calls] == [1, 2, 3, 4]
    assert {c["sort_by"] for c in fake.calls} == {json.dumps([["priority", "desc"]])}


async def test_no_parent_only_stops_reading_once_the_page_is_full(tool_text):
    # A long list costs one small request for a page, not the whole scan.
    rows = [_row(i, None if i % 2 else 7) for i in range(1, 2501)]
    fake = _Client(rows)
    result = await tool_text(
        "list_work_packages", fake, no_parent_only=True, page_size=5
    )
    assert [(c["offset"], c["page_size"]) for c in fake.calls] == [(1, 200)]
    assert "Showing 1-5 of at least 100 work packages\n" in result
    assert "Use `offset=5` to see the next page" in result
    assert "safety limit" not in result


async def test_no_parent_only_says_when_the_scan_was_cut(tool_text):
    rows = [_row(i, None if i % 500 == 0 else 7) for i in range(1, 2501)]
    fake = _Client(rows)
    result = await tool_text(
        "list_work_packages", fake, no_parent_only=True, page_size=5
    )
    assert len(fake.calls) == 10
    assert [int(i) for i in re.findall(r"### .* #(\d+):", result)] == [
        500,
        1000,
        1500,
        2000,
    ]
    assert (
        "Only the first 2000 of 2500 matching work packages were checked for a "
        "parent (safety limit), so there are at least 4 top-level ones."
    ) in result


async def test_no_parent_only_page_past_the_end_keeps_the_lower_bound(tool_text):
    """Past the end of a scan cut at the safety limit: the header gives the
    lower bound, not "none found" (#233)."""
    rows = [_row(i, None if i % 2 else 7) for i in range(1, 2501)]
    result = await tool_text(
        "list_work_packages",
        _Client(rows),
        no_parent_only=True,
        offset=1100,
        page_size=5,
    )
    assert result.startswith(
        "✅ Found at least 1000 work packages\n"
        "\n📄 **Pagination**: offset 1100 is past the end (at least 1000 work packages)\n"
    )
    assert "safety limit" in result
    assert "No work packages found" not in result


async def test_no_parent_only_with_no_top_level_rows(tool_text):
    result = await tool_text(
        "list_work_packages", _Client([_row(1, 7), _row(2, 7)]), no_parent_only=True
    )
    assert result == "No work packages found."


# --- percentage range: one filter sent, the maximum applied here (#228) -------

# What OpenProject returns for ">= 20": every row is at least 20%; three of
# every five (20, 80, 50) are also at most 80%.
_CYCLE = {0: 20, 1: 90, 2: 80, 3: 95, 4: 50}


def _pct_rows(count, pct=lambda i: _CYCLE[i % 5], parent=lambda i: None):
    rows = []
    for i in range(1, count + 1):
        row = _wp(i, f"P{i}", pct=pct(i))
        if parent(i):
            row["_links"]["parent"] = {"href": f"/api/v3/work_packages/{parent(i)}"}
        rows.append(row)
    return rows


def _shown(result):
    return [int(i) for i in re.findall(r"### .* #(\d+):", result)]


async def test_percentage_range_keeps_both_bounds_and_pages_over_them(tool_text):
    """min=20, max=80 used to send two percentageDone filters, of which
    OpenProject kept only the last (<= 80), returning 0% work (#228)."""
    fake = _Client(_pct_rows(30))
    result = await tool_text(
        "list_work_packages",
        fake,
        project_id=5,
        percentage_done_min=20,
        percentage_done_max=80,
        offset=2,
        page_size=3,
    )
    assert _filters(fake) == [
        OPEN,
        {"percentageDone": {"operator": ">=", "values": ["20"]}},
    ]
    assert _shown(result) == [5, 7, 9]  # in range: 2, 4, 5, 7, 9, 10, ...
    # The whole list was read, so the total (18 of 30) is exact.
    assert "Showing 3-5 of 18 work packages total" in result
    assert "Use `offset=5` to see the next page" in result
    assert "safety limit" not in result
    assert UNSET_NOTE in result


async def test_percentage_range_pages_across_server_pages(tool_text):
    fake = _Client(_pct_rows(450))
    result = await tool_text(
        "list_work_packages",
        fake,
        percentage_done_min=20,
        percentage_done_max=80,
        offset=250,
        page_size=10,
        sort_by="-percentage_done",
    )
    in_range = [i for i in range(1, 451) if _CYCLE[i % 5] <= 80]
    assert _shown(result) == in_range[250:260]
    assert [c["offset"] for c in fake.calls] == [1, 2, 3]
    assert {c["sort_by"] for c in fake.calls} == {
        json.dumps([["percentageDone", "desc"]])
    }
    assert "Showing 251-260 of 270 work packages total" in result


async def test_percentage_range_stops_reading_once_the_page_is_full(tool_text):
    fake = _Client(_pct_rows(1000))
    result = await tool_text(
        "list_work_packages",
        fake,
        percentage_done_min=20,
        percentage_done_max=80,
        page_size=5,
    )
    assert [(c["offset"], c["page_size"]) for c in fake.calls] == [(1, 200)]
    assert _shown(result) == [2, 4, 5, 7, 9]
    assert "Showing 1-5 of at least 120 work packages\n" in result
    assert "safety limit" not in result


async def test_percentage_range_says_when_the_scan_was_cut(tool_text):
    rows = _pct_rows(2500, pct=lambda i: 50 if i % 500 == 0 else 90)
    fake = _Client(rows)
    result = await tool_text(
        "list_work_packages",
        fake,
        percentage_done_min=20,
        percentage_done_max=80,
        page_size=5,
    )
    assert len(fake.calls) == 10
    assert _shown(result) == [500, 1000, 1500, 2000]
    assert (
        "Only the first 2000 of 2500 matching work packages were checked against "
        "percentage_done_max (safety limit), so there are at least 4 in the "
        "percentage range."
    ) in result
    # Footer, then the unset-progress note (#192), then the scan note.
    assert result.index(UNSET_NOTE) < result.index("safety limit")


async def test_percentage_range_with_no_parent_only_applies_both(tool_text):
    rows = _pct_rows(
        2500,
        pct=lambda i: 50 if i % 250 == 0 else 90,
        parent=lambda i: 7 if i % 500 else None,
    )
    result = await tool_text(
        "list_work_packages",
        _Client(rows),
        no_parent_only=True,
        percentage_done_min=20,
        percentage_done_max=80,
        page_size=5,
    )
    # 250, 750, ... are in range but have a parent; 500, 1000, ... pass both.
    assert _shown(result) == [500, 1000, 1500, 2000]
    assert (
        "were checked for a parent and against percentage_done_max (safety "
        "limit), so there are at least 4 top-level ones in the percentage range."
    ) in result


@pytest.mark.parametrize(
    "bounds, sent",
    [
        ((50, 50), {"operator": "=", "values": ["50"]}),
        ((0, 80), {"operator": "<=", "values": ["80"]}),
        ((20, 100), {"operator": ">=", "values": ["20"]}),
    ],
)
async def test_percentage_ranges_openproject_applies_alone_are_not_scanned(
    bounds,
    sent,
    tool_text,
):
    """These ranges fit in one filter, so the server pages them as usual."""
    fake = _Client([_wp(i, f"T{i}", pct=50) for i in range(1, 46)])
    low, high = bounds
    result = await tool_text(
        "list_work_packages",
        fake,
        percentage_done_min=low,
        percentage_done_max=high,
        offset=20,
        page_size=10,
    )
    assert [(c["offset"], c["page_size"]) for c in fake.calls] == [(3, 10)]
    assert _filters(fake) == [OPEN, {"percentageDone": sent}]
    assert "Showing 21-30 of 45 work packages total" in result
    assert UNSET_NOTE in result


# --- API failures --------------------------------------------------------------


async def test_list_api_failure_is_reported(tool_text):
    with pytest.raises(ToolError, match=r"^Internal error: ") as caught:
        await tool_text("list_work_packages", _Failing(), overdue_only=True)
    assert str(caught.value) == "Internal error: Failed to list work packages: boom"


async def test_search_api_failure_is_reported(tool_text):
    with pytest.raises(ToolError, match=r"^Internal error: ") as caught:
        await tool_text("search_work_packages", _Failing(), query="x")
    assert str(caught.value) == "Internal error: Failed to search work packages: boom"
