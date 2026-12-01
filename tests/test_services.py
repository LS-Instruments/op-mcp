"""Unit tests for openproject_mcp/services (issue #43): tool parameters -> OpenProject filters.

The services are pure, so these tests need no client: they check the filter
lists directly. (The tool tests check the same filters arrive at the client.)
"""

import json
from datetime import date

import pytest

from openproject_mcp.services import (
    news,
    projects,
    relations,
    reports,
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
        "percentageDone",
        "author",
        "parent",
    ]
    assert result[0] == {"status": {"operator": "=", "values": ["1", "7"]}}
    assert result[5] == {
        "dueDate": {"operator": "<>d", "values": ["2026-12-01", "2026-12-31"]}
    }
    assert result[6] == {"createdAt": {"operator": "<>d", "values": ["2026-11-01", ""]}}
    assert result[8:10] == [
        {"percentageDone": {"operator": ">=", "values": ["20"]}},
        {"percentageDone": {"operator": "<=", "values": ["80"]}},
    ]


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
            [OPEN, {"parent": {"operator": "!*", "values": []}}],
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
    with pytest.raises(ValueError, match=message):
        wp.list_filters(**kwargs)


def test_search_filters_strip_the_query():
    assert wp.search_filters("  laser ") == [
        {"subjectOrId": {"operator": "**", "values": ["laser"]}},
        OPEN,
    ]
    assert wp.search_filters("x", active_only=False)[1] == ALL


def test_convenience_listings():
    assignee = {"assignee": {"operator": "=", "values": ["4"]}}
    assert wp.overdue_filters(4, "3, 4", "1") == [
        OPEN,
        OVERDUE,
        assignee,
        {"priority": {"operator": "=", "values": ["3", "4"]}},
        {"type": {"operator": "=", "values": ["1"]}},
    ]
    assert wp.due_soon_filters(7, date(2026, 12, 1)) == [
        OPEN,
        {"dueDate": {"operator": "<>d", "values": ["2026-12-01", "2026-12-08"]}},
    ]
    assert wp.unassigned_filters(active_only=False) == [
        {"assignee": {"operator": "!*", "values": []}},
        ALL,
    ]
    assert wp.created_recently_filters(7, assignee_id=4) == [
        {"createdAt": {"operator": "<t", "values": ["7"]}},
        OPEN,
        assignee,
    ]
    assert wp.high_priority_filters() == [
        {"priority": {"operator": "=", "values": ["3"]}},
        OPEN,
    ]
    assert wp.nearly_complete_filters(80, active_only=False) == [
        {"percentageDone": {"operator": ">=", "values": ["80"]}},
        ALL,
    ]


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


def test_reports():
    assert reports.ALL_WORK_PACKAGES == [ALL]
    assert reports.time_entry_filters(98, "2026-11-02", "2026-11-08") == [
        {"spentOn": {"operator": "<>d", "values": ["2026-11-02", "2026-11-08"]}},
        {"project": {"operator": "=", "values": ["98"]}},
    ]


def test_order_by():
    assert json.loads(order_by(("dueDate", "asc"))) == [["dueDate", "asc"]]
    assert json.loads(order_by(("a", "asc"), ("b", "desc"))) == [
        ["a", "asc"],
        ["b", "desc"],
    ]
    assert json.loads(wp.EARLIEST_DUE_FIRST) == [["dueDate", "asc"]]
    assert json.loads(wp.MOST_COMPLETE_FIRST) == [["percentageDone", "desc"]]
