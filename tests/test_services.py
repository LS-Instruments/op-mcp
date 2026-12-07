"""Unit tests for openproject_mcp/services (issue #43): tool parameters -> OpenProject filters.

The services are pure, so these tests need no client: they check the filter
lists directly. (The tool tests check the same filters arrive at the client.)
"""

import json
from datetime import date

import pytest

from openproject_mcp.arguments import InvalidArgument
from openproject_mcp.services import (
    news,
    projects,
    relations,
    sprints,
    time_entries,
    users,
)
from openproject_mcp.services import work_packages as wp
from openproject_mcp.services.filters import (
    OPEN,
    OVERDUE,
    any_of,
    between,
    compact,
    encode,
    order_by,
    status,
    where,
)

ALL = {"status": {"operator": "*", "values": []}}


# --- filters.py ------------------------------------------------------------------


def test_where_sends_values_as_strings():
    assert where("assignee", "=", [5, "6"]) == {
        "assignee": {"operator": "=", "values": ["5", "6"]}
    }
    assert where("parent", "!*") == {"parent": {"operator": "!*", "values": []}}


@pytest.mark.parametrize(
    "ids,values",
    [
        ("3", ["3"]),
        ("3, 4 ,5", ["3", "4", "5"]),
        (" , 7,,", ["7"]),
        ("", None),
        (" , ", None),
        (None, None),
    ],
)
def test_any_of_parses_comma_separated_ids(ids, values):
    expected = {"type": {"operator": "=", "values": values}} if values else None
    assert any_of("type", ids) == expected


@pytest.mark.parametrize(
    "after,before,values",
    [
        ("2026-01-01", "2026-02-01", ["2026-01-01", "2026-02-01"]),
        ("2026-01-01", None, ["2026-01-01", ""]),
        (None, "2026-02-01", ["", "2026-02-01"]),
    ],
)
def test_between_leaves_a_missing_side_open(after, before, values):
    assert between("dueDate", after, before) == {
        "dueDate": {"operator": "<>d", "values": values}
    }


def test_status_and_shared_filters():
    assert status(True) == OPEN == {"status": {"operator": "o", "values": []}}
    assert status(False) == ALL
    assert OVERDUE == {"dueDate": {"operator": "<t-", "values": ["1"]}}  # #95


def test_compact_and_encode():
    assert compact(None, OPEN, None, ALL) == [OPEN, ALL]
    assert encode([]) is None
    assert json.loads(encode([OPEN])) == [OPEN]


# --- work packages ----------------------------------------------------------------


def test_list_filters_defaults_to_open_work():
    assert wp.list_filters() == [OPEN]
    assert wp.list_filters(active_only=False) == [ALL]


def test_list_filters_everything_in_order():
    result = wp.list_filters(
        status_ids="1,7",
        assignee_id=4,
        priority_ids="3",
        type_ids="1",
        version_ids="12",
        due_after="2026-12-01",
        due_before="2026-12-31",
        created_after="2026-11-01",
        updated_after="2026-11-15",
        percentage_done_min=20,
        percentage_done_max=80,
        author_id=9,
        parent_id=101,
    )
    assert [next(iter(f)) for f in result] == [
        "status",
        "assignee",
        "priority",
        "type",
        "version",
        "dueDate",
        "createdAt",
        "updatedAt",
        "percentageDone",
        "author",
        "parent",
    ]
    assert result[0] == {"status": {"operator": "=", "values": ["1", "7"]}}
    assert result[5] == {
        "dueDate": {"operator": "<>d", "values": ["2026-12-01", "2026-12-31"]}
    }
    assert result[6] == {"createdAt": {"operator": "<>d", "values": ["2026-11-01", ""]}}
    # One percentageDone filter only: OpenProject keeps just the last of two
    # (#228); the maximum is applied by the caller (percentage_check).
    assert result[8] == {"percentageDone": {"operator": ">=", "values": ["20"]}}


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        (
            {"overdue_only": True, "due_before": "2030-01-01"},
            [OPEN, OVERDUE],
        ),  # overdue wins
        (
            {"status_ids": "5", "overdue_only": True},
            [{"status": {"operator": "=", "values": ["5"]}}, OVERDUE],
        ),
        ({"status_ids": " , "}, []),  # blank IDs: no status filter at all
        (
            {"unassigned_only": True, "assignee_id": 4},
            [OPEN, {"assignee": {"operator": "!*", "values": []}}],
        ),
        (
            {"no_parent_only": True, "parent_id": 101},
            [OPEN],  # no server filter: is_top_level (#173)
        ),
        (
            {"due_before": "2026-12-31"},
            [OPEN, {"dueDate": {"operator": "<>d", "values": ["", "2026-12-31"]}}],
        ),
        (
            {"percentage_done_min": 0},
            [OPEN, {"percentageDone": {"operator": ">=", "values": ["0"]}}],
        ),
    ],
)
def test_list_filters_precedence(kwargs, expected):
    assert wp.list_filters(**kwargs) == expected


@pytest.mark.parametrize(
    "kwargs,message",
    [
        ({"percentage_done_min": -1}, "percentage_done_min must be between 0 and 100"),
        ({"percentage_done_max": 101}, "percentage_done_max must be between 0 and 100"),
        (
            {"percentage_done_min": -5, "percentage_done_max": 101},
            "percentage_done_min must be between 0 and 100",
        ),
        (
            {"percentage_done_min": 80, "percentage_done_max": 20},
            "cannot be greater than",
        ),
    ],
)
def test_list_filters_rejects_bad_percentages(kwargs, message):
    with pytest.raises(InvalidArgument, match=message):
        wp.list_filters(**kwargs)
    with pytest.raises(InvalidArgument, match=message):
        wp.percentage_check(
            kwargs.get("percentage_done_min"), kwargs.get("percentage_done_max")
        )


def _pct(operator, value):
    return {"percentageDone": {"operator": operator, "values": [str(value)]}}


@pytest.mark.parametrize(
    "minimum, maximum, sent, client_max",
    [
        (None, None, None, None),
        (20, None, _pct(">=", 20), None),
        (None, 80, _pct("<=", 80), None),
        # OpenProject keeps only the last of two same-name filters (#228), so
        # a range is never sent as two percentageDone filters.
        (50, 50, _pct("=", 50), None),
        (0, 0, _pct("=", 0), None),
        (100, 100, _pct("=", 100), None),
        (0, 80, _pct("<=", 80), None),  # >= 0 only drops unset, as <= does
        (20, 100, _pct(">=", 20), None),  # nothing is above 100
        (0, 100, _pct("<=", 100), None),
        (20, 80, _pct(">=", 20), 80),  # the minimum excludes the 0% rows
        (1, 99, _pct(">=", 1), 99),
    ],
)
def test_percentage_range_sends_one_filter(minimum, maximum, sent, client_max):
    filters = wp.list_filters(
        active_only=False, percentage_done_min=minimum, percentage_done_max=maximum
    )
    assert filters == [ALL] + ([sent] if sent else [])
    check = wp.percentage_check(minimum, maximum)
    if client_max is None:
        assert check is None
    else:
        assert check is not None
        assert check({"percentageDone": client_max})
        assert not check({"percentageDone": client_max + 1})


@pytest.mark.parametrize(
    "work_package, kept",
    [
        ({"percentageDone": 20}, True),
        ({"percentageDone": 80}, True),
        ({"percentageDone": 80.0}, True),
        ({"percentageDone": 81}, False),
        ({"percentageDone": 100}, False),
        ({"percentageDone": None}, False),
        ({}, False),
    ],
)
def test_percentage_check_keeps_rows_up_to_the_maximum(work_package, kept):
    check = wp.percentage_check(20, 80)
    assert check is not None
    assert check(work_package) is kept


@pytest.mark.parametrize(
    "work_package, top_level",
    [
        ({"_links": {"parent": {"href": None}}}, True),
        ({"_links": {"parent": {"href": None, "title": None}}}, True),
        ({"_links": {}}, True),
        ({}, True),
        ({"_links": {"parent": {"href": "/api/v3/work_packages/7"}}}, False),
    ],
)
def test_is_top_level(work_package, top_level):
    assert wp.is_top_level(work_package) is top_level


def test_search_filters_strip_the_query():
    assert wp.search_filters("  laser ") == [
        {"subjectOrId": {"operator": "**", "values": ["laser"]}},
        OPEN,
    ]
    assert wp.search_filters("x", active_only=False)[1] == ALL


@pytest.mark.parametrize("query", ["", "   "])
def test_search_filters_refuse_a_blank_query(query):
    with pytest.raises(InvalidArgument, match="^Search query cannot be empty$"):
        wp.search_filters(query)


def test_list_filters_replace_the_removed_shortcut_tools():
    """The filters the six shortcut tools sent (#140) are list_work_packages options."""
    assignee = {"assignee": {"operator": "=", "values": ["4"]}}
    # overdue: open work, even with active_only=False
    assert wp.list_filters(
        overdue_only=True,
        active_only=False,
        assignee_id=4,
        priority_ids="3, 4",
        type_ids="1",
    ) == [
        OPEN,
        assignee,
        {"priority": {"operator": "=", "values": ["3", "4"]}},
        {"type": {"operator": "=", "values": ["1"]}},
        OVERDUE,
    ]
    # due soon: from today to today + N, both included
    assert wp.list_filters(due_within_days=7, today=date(2026, 12, 1)) == [
        OPEN,
        {"dueDate": {"operator": "<>d", "values": ["2026-12-01", "2026-12-08"]}},
    ]
    # unassigned
    assert wp.list_filters(unassigned_only=True, active_only=False) == [
        ALL,
        {"assignee": {"operator": "!*", "values": []}},
    ]
    # created recently
    assert wp.list_filters(created_within_days=7, assignee_id=4) == [
        OPEN,
        assignee,
        {"createdAt": {"operator": ">t-", "values": ["7"]}},
    ]
    # high priority: the caller's IDs, no hard-coded one
    assert wp.list_filters(priority_ids=[8, 9]) == [
        OPEN,
        {"priority": {"operator": "=", "values": ["8", "9"]}},
    ]
    # nearly complete
    assert wp.list_filters(percentage_done_min=80, active_only=False) == [
        ALL,
        {"percentageDone": {"operator": ">=", "values": ["80"]}},
    ]


@pytest.mark.parametrize(
    "days,end",
    [(0, "2026-12-30"), (1, "2026-12-31"), (3, "2027-01-02"), (365, "2027-12-30")],
)
def test_due_within_days_counts_from_today(days, end):
    assert wp.list_filters(due_within_days=days, today=date(2026, 12, 30))[1] == {
        "dueDate": {"operator": "<>d", "values": ["2026-12-30", end]}
    }


def test_due_within_days_defaults_to_the_real_today():
    before = date.today()
    result = wp.list_filters(due_within_days=0)[1]["dueDate"]["values"]
    after = date.today()
    assert result in [[d.isoformat()] * 2 for d in (before, after)]


@pytest.mark.parametrize(
    "kwargs,due",
    [
        (  # overdue_only wins over due_within_days and the dates
            {
                "overdue_only": True,
                "due_within_days": 7,
                "due_after": "2026-01-01",
                "due_before": "2030-01-01",
            },
            OVERDUE,
        ),
        (  # due_within_days wins over the dates
            {
                "due_within_days": 2,
                "due_after": "2026-01-01",
                "due_before": "2030-01-01",
            },
            {"dueDate": {"operator": "<>d", "values": ["2026-12-01", "2026-12-03"]}},
        ),
        (
            {"due_after": "2026-01-01"},
            {"dueDate": {"operator": "<>d", "values": ["2026-01-01", ""]}},
        ),
    ],
)
def test_due_filter_precedence(kwargs, due):
    result = wp.list_filters(today=date(2026, 12, 1), **kwargs)
    assert [f for f in result if "dueDate" in f] == [due]


@pytest.mark.parametrize(
    "kwargs,created",
    [
        (
            {"created_within_days": 3, "created_after": "2026-11-01"},
            {"createdAt": {"operator": ">t-", "values": ["3"]}},
        ),  # created_within_days wins
        (
            {"created_after": "2026-11-01"},
            {"createdAt": {"operator": "<>d", "values": ["2026-11-01", ""]}},
        ),
    ],
)
def test_created_filter_precedence(kwargs, created):
    result = wp.list_filters(**kwargs)
    assert [f for f in result if "createdAt" in f] == [created]


@pytest.mark.parametrize(
    "sort_by,order",
    [
        ("due_date", [["dueDate", "asc"]]),  # most overdue / soonest due first
        ("-due_date", [["dueDate", "desc"]]),
        ("created_at", [["createdAt", "asc"]]),
        ("-created_at", [["createdAt", "desc"]]),  # newest first
        ("updated_at", [["updatedAt", "asc"]]),
        ("-updated_at", [["updatedAt", "desc"]]),
        ("priority", [["priority", "asc"]]),
        ("-priority", [["priority", "desc"]]),
        ("percentage_done", [["percentageDone", "asc"]]),
        ("-percentage_done", [["percentageDone", "desc"]]),  # most complete first
    ],
)
def test_sort_order_maps_sort_by(sort_by, order):
    assert json.loads(wp.sort_order(sort_by)) == order


def test_sort_order_without_sort_by_leaves_the_server_order():
    assert wp.sort_order(None) is None
    assert wp.sort_order("") is None


@pytest.mark.parametrize("sort_by", ["subject", "-subject", "dueDate", "-"])
def test_sort_order_rejects_unknown_fields(sort_by):
    with pytest.raises(InvalidArgument, match="sort_by must be one of due_date, "):
        wp.sort_order(sort_by)


# --- other areas ------------------------------------------------------------------


def test_projects():
    assert projects.list_filters() == [{"active": {"operator": "=", "values": ["t"]}}]
    assert projects.list_filters(False, "  tasks ") == [
        {"name_and_identifier": {"operator": "~", "values": ["tasks"]}}
    ]
    assert projects.list_filters(False, "  ") == []


def test_news():
    assert news.list_filters() == []
    assert news.list_filters(5) == [{"project_id": {"operator": "=", "values": ["5"]}}]
    assert json.loads(news.NEWEST_FIRST) == [["created_at", "desc"]]


def test_sprints():
    assert sprints.sprint_work_package_filters(9) == [
        {"sprint": {"operator": "=", "values": ["9"]}},
        OPEN,
    ]
    assert sprints.backlog_filters(False, "1", "3") == [
        {"sprint": {"operator": "!*", "values": []}},
        ALL,
        {"type": {"operator": "=", "values": ["1"]}},
        {"priority": {"operator": "=", "values": ["3"]}},
    ]


def test_users():
    assert users.list_filters() == []
    assert users.list_filters("ada", "active") == [
        {"name": {"operator": "~", "values": ["ada"]}},
        {"status": {"operator": "=", "values": ["active"]}},
    ]


def test_relations():
    assert relations.involving(101) == [
        {"involved": {"operator": "=", "values": ["101"]}}
    ]


def test_time_entries():
    assert time_entries.list_filters() == []
    assert time_entries.list_filters(7, "2026-11-01") == [
        {"user_id": {"operator": "=", "values": ["7"]}},
        {"spent_on": {"operator": "<>d", "values": ["2026-11-01", ""]}},
    ]


@pytest.mark.parametrize("kwargs", [{"work_package_id": 5}, {"project_id": 3}])
def test_require_activity_context_accepts_a_context(kwargs):
    time_entries.require_activity_context(**kwargs)


def test_require_activity_context_refuses_none():
    with pytest.raises(InvalidArgument) as caught:
        time_entries.require_activity_context()
    assert str(caught.value) == (
        "OpenProject lists time entry activities per project. Pass the "
        "work_package_id (or project_id) the time will be logged on."
    )


def test_order_by():
    assert json.loads(order_by(("dueDate", "asc"))) == [["dueDate", "asc"]]
    assert json.loads(order_by(("a", "asc"), ("b", "desc"))) == [
        ["a", "asc"],
        ["b", "desc"],
    ]


def test_sort_order_takes_one_minus_only():
    with pytest.raises(InvalidArgument, match="sort_by must be one of"):
        wp.sort_order("--due_date")
