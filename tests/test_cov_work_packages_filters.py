"""Filter JSON, validation and output of the work package listing tools. Network-free.

Covers list_work_packages, search_work_packages and the convenience listings
(overdue, due soon, unassigned, created recently, high priority, nearly
complete): the exact OpenProject filters each one sends, the page number it
asks for, the validation errors it returns without calling the API, and the
text it renders.
"""

import datetime as dt
import json

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal

from openproject_mcp.tools import work_packages as wp

TODAY = dt.date(2026, 12, 1)
OPEN = {"status": {"operator": "o", "values": []}}
ANY_STATUS = {"status": {"operator": "*", "values": []}}


class _FrozenDate(dt.date):
    """datetime.date whose today() is fixed, so date filters are deterministic."""

    @classmethod
    def today(cls):
        return cls(TODAY.year, TODAY.month, TODAY.day)


@pytest.fixture(autouse=True)
def frozen_today(monkeypatch):
    # The tools do `from datetime import date` at call time, so patching the
    # module attribute freezes the "today" they compute.
    monkeypatch.setattr(dt, "date", _FrozenDate)


class _Client:
    """Records get_work_packages calls and serves a fixed collection."""

    def __init__(self, elements=(), total=None):
        self.elements = [dict(e) for e in elements]
        self.total = len(self.elements) if total is None else total
        self.calls = []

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
def client(monkeypatch):
    fake = _Client()
    monkeypatch.setattr(wp, "get_client", lambda: fake)
    return fake


def _use(monkeypatch, fake):
    monkeypatch.setattr(wp, "get_client", lambda: fake)
    return fake


def _filters(fake, call=0):
    raw = fake.calls[call]["filters"]
    return None if raw is None else json.loads(raw)


def _wp(wp_id, subject, due=None, pct=None, created=None):
    item = {
        "id": wp_id,
        "subject": subject,
        "dueDate": due,
        "_embedded": {"status": {"name": "New", "isClosed": False}},
        "_links": {"assignee": {"href": None}},
    }
    if pct is not None:
        item["percentageDone"] = pct
    if created is not None:
        item["createdAt"] = created
    return item


# --- list_work_packages: filters ---------------------------------------------


async def test_default_lists_open_work_packages_first_page(client):
    await wp.list_work_packages.fn()
    assert client.calls == [
        {
            "project_id": None,
            "filters": json.dumps([OPEN]),
            "offset": 1,
            "page_size": 20,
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
            {"percentage_done_min": 20, "percentage_done_max": 80},
            [
                OPEN,
                {"percentageDone": {"operator": ">=", "values": ["20"]}},
                {"percentageDone": {"operator": "<=", "values": ["80"]}},
            ],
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
            [OPEN, {"parent": {"operator": "!*", "values": []}}],
        ),
    ],
)
async def test_list_filters(client, kwargs, expected):
    await wp.list_work_packages.fn(project_id=5, **kwargs)
    assert client.calls[0]["project_id"] == 5
    assert _filters(client) == expected


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"active_only": False},
        {"due_before": "2030-01-01", "due_after": "2029-01-01"},
    ],
)
async def test_overdue_only_forces_open_status_and_due_before_today(client, extra):
    await wp.list_work_packages.fn(overdue_only=True, **extra)
    # due one or more days ago, relative to the server's today (#95)
    assert _filters(client) == [OPEN, {"dueDate": {"operator": "<t-", "values": ["1"]}}]


async def test_blank_status_ids_send_no_filter_at_all(client):
    await wp.list_work_packages.fn(status_ids=" , ")
    assert client.calls[0]["filters"] is None


async def test_all_filters_combined(client):
    await wp.list_work_packages.fn(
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


@pytest.mark.parametrize(
    "kwargs, message",
    [
        (
            {"percentage_done_min": 80, "percentage_done_max": 20},
            "percentage_done_min cannot be greater than percentage_done_max",
        ),
        ({"percentage_done_min": -1}, "percentage_done_min must be between 0 and 100"),
        ({"percentage_done_min": 101}, "percentage_done_min must be between 0 and 100"),
        ({"percentage_done_max": -1}, "percentage_done_max must be between 0 and 100"),
        ({"percentage_done_max": 101}, "percentage_done_max must be between 0 and 100"),
        ({"offset": -1}, "offset must be >= 0"),
        ({"page_size": 0}, "page_size must be between 1 and 100"),
        ({"page_size": 101}, "page_size must be between 1 and 100"),
    ],
)
async def test_list_validation_errors_do_not_call_api(client, kwargs, message):
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await wp.list_work_packages.fn(**kwargs)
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
    """Both bounds are checked against 0-100 when both are given (#92)."""
    low, high = bounds
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await wp.list_work_packages.fn(
            percentage_done_min=low, percentage_done_max=high
        )
    assert f"{named} must be between 0 and 100" in str(caught.value)
    assert client.calls == []


# --- list_work_packages: paging and output ------------------------------------


async def test_offset_is_translated_to_page_number_and_footer(monkeypatch):
    fake = _use(monkeypatch, _Client([_wp(i, f"Task {i}") for i in range(1, 46)]))
    result = await wp.list_work_packages.fn(offset=20, page_size=10)
    assert [(c["offset"], c["page_size"]) for c in fake.calls] == [(3, 10)]
    assert "### 📋 #21: Task 21" in result and "#31:" not in result
    assert "Showing 21-30 of 45 total" in result
    assert "Use `offset=30` to see the next page" in result


async def test_list_output_without_footer_when_everything_fits(monkeypatch):
    _use(monkeypatch, _Client(hal.WORK_PACKAGES))
    result = await wp.list_work_packages.fn()
    assert result.startswith("✅ Found 2 work package(s):")
    assert "Pagination" not in result


async def test_list_empty(client):
    assert await wp.list_work_packages.fn() == "No work packages found."


# --- search_work_packages ------------------------------------------------------


@pytest.mark.parametrize("query", ["", "   "])
async def test_search_rejects_empty_query(client, query):
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await wp.search_work_packages.fn(query=query)
    assert str(caught.value) == "Invalid input: Search query cannot be empty"
    assert client.calls == []


@pytest.mark.parametrize("active_only, status", [(True, OPEN), (False, ANY_STATUS)])
async def test_search_filters(client, active_only, status):
    await wp.search_work_packages.fn(
        query="  laser ", project_id=98, active_only=active_only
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
async def test_search_no_results(client, kwargs, expected):
    assert await wp.search_work_packages.fn(query="nope", **kwargs) == expected


async def test_search_results(monkeypatch):
    _use(monkeypatch, _Client(hal.WORK_PACKAGES, total=2))
    result = await wp.search_work_packages.fn(query="laser")
    assert result.startswith(
        "🔍 **Search Results for 'laser'**: Found 2 work package(s)\n\n✅ Found 2"
    )
    assert "#101: Calibrate laser module" in result


async def test_search_paging(monkeypatch):
    fake = _use(monkeypatch, _Client([_wp(i, f"Hit {i}") for i in range(1, 31)]))
    result = await wp.search_work_packages.fn(query="Hit", offset=10, page_size=10)
    assert fake.calls[0]["offset"] == 2
    assert "Showing 11-20 of 30 total" in result


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"offset": -5}, "offset must be >= 0"),
        ({"page_size": 0}, "page_size must be between 1 and 100"),
        ({"page_size": 500}, "page_size must be between 1 and 100"),
    ],
)
async def test_search_paging_validation(client, kwargs, message):
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await wp.search_work_packages.fn(query="x", **kwargs)
    assert str(caught.value) == f"Invalid input: {message}"
    assert client.calls == []


# --- convenience listings: filters --------------------------------------------

DUE_TODAY_TO_WEEK = {
    "dueDate": {"operator": "<>d", "values": ["2026-12-01", "2026-12-08"]}
}
OVERDUE = {"dueDate": {"operator": "<t-", "values": ["1"]}}
ASSIGNEE_3 = {"assignee": {"operator": "=", "values": ["3"]}}
PRIO_3_4 = {"priority": {"operator": "=", "values": ["3", "4"]}}
TYPE_1_2 = {"type": {"operator": "=", "values": ["1", "2"]}}
UNASSIGNED = {"assignee": {"operator": "!*", "values": []}}


@pytest.mark.parametrize(
    "tool, kwargs, expected",
    [
        ("list_overdue_work_packages", {}, [OPEN, OVERDUE]),
        (
            "list_overdue_work_packages",
            {"assignee_id": 3, "priority_ids": "3, 4", "type_ids": "1,2"},
            [OPEN, OVERDUE, ASSIGNEE_3, PRIO_3_4, TYPE_1_2],
        ),
        (
            "list_overdue_work_packages",
            {"priority_ids": ",", "type_ids": " "},
            [OPEN, OVERDUE],
        ),
        ("list_work_packages_due_soon", {}, [OPEN, DUE_TODAY_TO_WEEK]),
        (
            "list_work_packages_due_soon",
            {"days": 30, "assignee_id": 3, "priority_ids": "3,4"},
            [
                OPEN,
                {
                    "dueDate": {
                        "operator": "<>d",
                        "values": ["2026-12-01", "2026-12-31"],
                    }
                },
                ASSIGNEE_3,
                PRIO_3_4,
            ],
        ),
        ("list_unassigned_work_packages", {}, [UNASSIGNED, OPEN]),
        (
            "list_unassigned_work_packages",
            {"active_only": False, "priority_ids": "3,4", "type_ids": "1, 2"},
            [UNASSIGNED, ANY_STATUS, PRIO_3_4, TYPE_1_2],
        ),
        (
            "list_work_packages_created_recently",
            {},
            [{"createdAt": {"operator": "<t", "values": ["7"]}}, OPEN],
        ),
        (
            "list_work_packages_created_recently",
            {"days": 3, "active_only": False, "assignee_id": 3, "type_ids": "1,2"},
            [
                {"createdAt": {"operator": "<t", "values": ["3"]}},
                ANY_STATUS,
                ASSIGNEE_3,
                TYPE_1_2,
            ],
        ),
        (
            "list_high_priority_work_packages",
            {},
            [{"priority": {"operator": "=", "values": ["3"]}}, OPEN],
        ),
        (
            "list_high_priority_work_packages",
            {"active_only": False, "assignee_id": 3, "type_ids": "1,2"},
            [
                {"priority": {"operator": "=", "values": ["3"]}},
                ANY_STATUS,
                ASSIGNEE_3,
                TYPE_1_2,
            ],
        ),
        (
            "list_work_packages_nearly_complete",
            {},
            [{"percentageDone": {"operator": ">=", "values": ["80"]}}, OPEN],
        ),
        (
            "list_work_packages_nearly_complete",
            {"min_percentage": 95, "active_only": False, "assignee_id": 3},
            [
                {"percentageDone": {"operator": ">=", "values": ["95"]}},
                ANY_STATUS,
                ASSIGNEE_3,
            ],
        ),
    ],
)
async def test_convenience_filters(client, tool, kwargs, expected):
    await getattr(wp, tool).fn(project_id=7, page_size=25, **kwargs)
    # sort_by is checked in test_sorted_shortcut_lists_ask_the_server_to_sort
    calls = [{k: v for k, v in c.items() if k != "sort_by"} for c in client.calls]
    assert calls == [
        {"project_id": 7, "filters": json.dumps(expected), "page_size": 25}
    ]


CONVENIENCE = [
    "list_overdue_work_packages",
    "list_work_packages_due_soon",
    "list_unassigned_work_packages",
    "list_work_packages_created_recently",
    "list_high_priority_work_packages",
    "list_work_packages_nearly_complete",
]


@pytest.mark.parametrize("tool", CONVENIENCE)
@pytest.mark.parametrize("page_size", [0, 101])
async def test_convenience_page_size_validation(client, tool, page_size):
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await getattr(wp, tool).fn(page_size=page_size)
    assert str(caught.value) == "Invalid input: page_size must be between 1 and 100"
    assert client.calls == []


@pytest.mark.parametrize(
    "tool, kwargs, message",
    [
        ("list_work_packages_due_soon", {"days": 0}, "days must be at least 1"),
        ("list_work_packages_due_soon", {"days": 366}, "days cannot exceed 365"),
        ("list_work_packages_created_recently", {"days": 0}, "days must be at least 1"),
        (
            "list_work_packages_created_recently",
            {"days": 366},
            "days cannot exceed 365",
        ),
        (
            "list_work_packages_nearly_complete",
            {"min_percentage": 0},
            "min_percentage must be between 1 and 99",
        ),
        (
            "list_work_packages_nearly_complete",
            {"min_percentage": 100},
            "min_percentage must be between 1 and 99",
        ),
    ],
)
async def test_convenience_argument_validation(client, tool, kwargs, message):
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await getattr(wp, tool).fn(**kwargs)
    assert str(caught.value) == f"Invalid input: {message}"
    assert client.calls == []


@pytest.mark.parametrize(
    "tool, kwargs, expected",
    [
        ("list_overdue_work_packages", {}, "✅ No overdue work packages found!"),
        (
            "list_work_packages_due_soon",
            {"days": 3},
            "✅ No work packages due in the next 3 day(s)!",
        ),
        ("list_unassigned_work_packages", {}, "✅ No unassigned work packages found!"),
        (
            "list_work_packages_created_recently",
            {"days": 2},
            "✅ No work packages created in the last 2 day(s)!",
        ),
        (
            "list_high_priority_work_packages",
            {},
            "✅ No high priority work packages found!",
        ),
        (
            "list_work_packages_nearly_complete",
            {"min_percentage": 90},
            "✅ No work packages with ≥90% completion found!",
        ),
    ],
)
async def test_convenience_empty_results(client, tool, kwargs, expected):
    assert await getattr(wp, tool).fn(**kwargs) == expected


@pytest.mark.parametrize(
    "tool, prefix",
    [
        ("list_work_packages", "Failed to list work packages"),
        ("list_overdue_work_packages", "Failed to list overdue work packages"),
        ("list_work_packages_due_soon", "Failed to list work packages due soon"),
        ("list_unassigned_work_packages", "Failed to list unassigned work packages"),
        (
            "list_work_packages_created_recently",
            "Failed to list recently created work packages",
        ),
        (
            "list_high_priority_work_packages",
            "Failed to list high priority work packages",
        ),
        (
            "list_work_packages_nearly_complete",
            "Failed to list nearly complete work packages",
        ),
    ],
)
async def test_api_failure_is_reported(monkeypatch, tool, prefix):
    _use(monkeypatch, _Failing())
    with pytest.raises(ToolError, match=r"^Internal error: ") as caught:
        await getattr(wp, tool).fn()
    assert str(caught.value) == f"Internal error: {prefix}: boom"


async def test_search_api_failure_is_reported(monkeypatch):
    _use(monkeypatch, _Failing())
    with pytest.raises(ToolError, match=r"^Internal error: ") as caught:
        await wp.search_work_packages.fn(query="x")
    assert str(caught.value) == "Internal error: Failed to search work packages: boom"


# --- convenience listings: output ---------------------------------------------


async def test_overdue_sorted_most_overdue_first_with_day_counts(monkeypatch):
    _use(
        monkeypatch,
        _Client(
            [
                _wp(1, "One day late", due="2026-11-30"),
                _wp(2, "Ten days late", due="2026-11-21"),
                _wp(3, "No due date"),
                _wp(4, "Garbled date", due="30/11/2026"),
            ]
        ),
    )
    result = await wp.list_overdue_work_packages.fn()
    assert result.startswith("⚠️ **Overdue Work Packages**: 4 task(s) past due date\n\n")
    order = [result.index(f"#{i}:") for i in (2, 1, 3, 4)]
    assert order == sorted(order)
    assert "Due: 2026-11-21 ⚠️ **10 days overdue**" in result
    assert "Due: 2026-11-30 ⚠️ **1 day overdue**" in result
    assert "Due: 30/11/2026 ⚠️ **0 days overdue**" in result


async def test_due_soon_sorted_soonest_first_with_labels(monkeypatch):
    _use(
        monkeypatch,
        _Client(
            [
                _wp(1, "In five days", due="2026-12-06"),
                _wp(2, "Today", due="2026-12-01"),
                _wp(3, "Tomorrow", due="2026-12-02"),
                _wp(4, "No due date"),
                _wp(5, "Garbled", due="soon"),
            ],
            total=5,
        ),
    )
    result = await wp.list_work_packages_due_soon.fn(days=7)
    assert result.startswith(
        "⏰ **Work Packages Due Soon**: 5 task(s) due in next 7 day(s)\n\n"
    )
    order = [result.index(f"#{i}:") for i in (2, 3, 1)]
    assert order == sorted(order)
    assert result.index("#1:") < result.index("#4:") and result.index(
        "#1:"
    ) < result.index("#5:")
    assert "Due: 2026-12-01 🔴 **Due today!**" in result
    assert "Due: 2026-12-02 🟠 **Due tomorrow**" in result
    assert "Due: 2026-12-06 ⏰ **Due in 5 days**" in result
    assert "Due: soon ⏰ **Due in 999 days**" in result


@pytest.mark.parametrize(
    "tool, header, footer_noun",
    [
        (
            "list_unassigned_work_packages",
            "👤 **Unassigned Work Packages**: 60 task(s) without assignee",
            "total unassigned tasks",
        ),
        (
            "list_high_priority_work_packages",
            "🔴 **High Priority Work Packages**: 60 task(s)",
            "total",
        ),
        (
            "list_work_packages_created_recently",
            "🆕 **Recently Created Work Packages**: 60 task(s) created in last 7 day(s)",
            "total",
        ),
    ],
)
async def test_capped_listings_say_how_many_are_shown(
    monkeypatch, tool, header, footer_noun
):
    _use(monkeypatch, _Client([_wp(i, f"T{i}") for i in range(1, 3)], total=60))
    result = await getattr(wp, tool).fn(page_size=2)
    assert result.startswith(header + "\n\n")
    assert result.endswith(f"\n📄 Showing first 2 of 60 {footer_noun}\n")


@pytest.mark.parametrize(
    "tool",
    [
        "list_unassigned_work_packages",
        "list_high_priority_work_packages",
        "list_work_packages_created_recently",
    ],
)
async def test_uncapped_listings_have_no_footer(monkeypatch, tool):
    _use(monkeypatch, _Client([_wp(1, "Only")]))
    assert "📄" not in await getattr(wp, tool).fn()


async def test_high_priority_explains_the_assumed_priority_id(monkeypatch):
    _use(monkeypatch, _Client([_wp(1, "Hot")]))
    result = await wp.list_high_priority_work_packages.fn()
    assert "💡 Note: This lists tasks with priority ID 3 (typically 'High')." in result


async def test_created_recently_sorted_newest_first(monkeypatch):
    _use(
        monkeypatch,
        _Client(
            [
                _wp(1, "Older", created="2026-11-25T08:00:00Z"),
                _wp(2, "Newest", created="2026-11-30T08:00:00Z"),
                _wp(3, "Middle", created="2026-11-28T08:00:00Z"),
            ]
        ),
    )
    result = await wp.list_work_packages_created_recently.fn()
    order = [result.index(f"#{i}:") for i in (2, 3, 1)]
    assert order == sorted(order)


async def test_nearly_complete_sorted_with_summary(monkeypatch):
    items = [_wp(i, f"Task {i}", pct=80 + i) for i in range(1, 13)]
    _use(monkeypatch, _Client(items, total=40))
    result = await wp.list_work_packages_nearly_complete.fn(page_size=12)
    assert result.startswith(
        "📊 **Nearly Complete Work Packages**: 40 task(s) ≥80% done\n\n"
    )
    summary = result.split("**Completion Summary**:\n", 1)[1]
    lines = summary.splitlines()
    assert lines[0] == "  - #12: 92% - Task 12"
    assert lines[9] == "  - #3: 83% - Task 3"
    assert lines[10] == "  ... and 2 more"
    assert result.endswith("\n📄 Showing first 12 of 40 total\n")


async def test_nearly_complete_short_list_has_no_more_line(monkeypatch):
    _use(monkeypatch, _Client([_wp(1, "A" * 60, pct=90)]))
    result = await wp.list_work_packages_nearly_complete.fn()
    assert f"  - #1: 90% - {'A' * 50}\n" in result
    assert "more" not in result and "📄" not in result


async def test_nearly_complete_sorts_work_without_progress(monkeypatch):
    """percentageDone is null when progress isn't set; sorting used to raise TypeError."""
    elements = [_wp(1, "No progress"), _wp(2, "Ninety", pct=90)]
    elements[0]["percentageDone"] = None
    _use(monkeypatch, _Client(elements))
    # It used to fail; a failure now raises, so returning at all proves the fix.
    result = await wp.list_work_packages_nearly_complete.fn()
    assert result.index("Ninety") < result.index("No progress")


@pytest.mark.parametrize(
    "tool", ["list_overdue_work_packages", "list_work_packages_due_soon"]
)
@pytest.mark.parametrize("total,cut", [(2, False), (3, False), (40, True)])
async def test_cut_shortcut_lists_say_so(monkeypatch, tool, total, cut):
    """Like the other shortcut lists, a list cut at page_size ends with a notice (#121)."""
    fake = _use(
        monkeypatch,
        _Client(
            [_wp(1, "A", due="2026-11-20"), _wp(2, "B", due="2026-12-03")], total=total
        ),
    )
    result = await getattr(wp, tool).fn(page_size=3)
    assert fake.calls[0]["page_size"] == 3
    assert (f"📄 Showing first 3 of {total} total" in result) is cut


@pytest.mark.parametrize(
    "tool,order",
    [
        ("list_overdue_work_packages", [["dueDate", "asc"]]),
        ("list_work_packages_due_soon", [["dueDate", "asc"]]),
        ("list_work_packages_nearly_complete", [["percentageDone", "desc"]]),
    ],
)
async def test_sorted_shortcut_lists_ask_the_server_to_sort(monkeypatch, tool, order):
    """The server sorts before paging, so the page holds the most urgent items (#124)."""
    fake = _use(monkeypatch, _Client([]))
    await getattr(wp, tool).fn()
    assert json.loads(fake.calls[0]["sort_by"]) == order
