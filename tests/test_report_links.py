"""The weekly report reads linked names from _links when _embedded is absent (#89).

Elements of a collection response (the work-package list the report fetches)
carry status, type and assignee only as ``_links.<key>.title``; a single
resource embeds them. Every place in the report must handle both shapes.
"""

import json
from pathlib import Path

import pytest

from openproject_mcp.utils.report_formatter import (
    calculate_metrics,
    detect_blockers,
    format_weekly_report_markdown,
    format_work_package_row,
    group_by_status,
    linked_name,
)

FIXTURES = Path(__file__).resolve().parent / "contract" / "fixtures"
MAJORS = sorted((d.name for d in FIXTURES.iterdir() if d.is_dir()), key=int)


def listed_wp(wp_id, status="New", type_name="Task", assignee=None, **fields):
    """A work package as it appears in a collection: _links only, no _embedded."""
    links = {
        "status": {"href": "/api/v3/statuses/1", "title": status},
        "type": {"href": "/api/v3/types/1", "title": type_name},
        "assignee": (
            {"href": "/api/v3/users/5", "title": assignee}
            if assignee
            else {"href": None}
        ),
    }
    return {"id": wp_id, "subject": f"Work package {wp_id}", "_links": links, **fields}


@pytest.mark.parametrize(
    "resource,expected",
    [
        ({"_embedded": {"status": {"name": "Closed"}}}, "Closed"),
        ({"_links": {"status": {"href": "/s/1", "title": "New"}}}, "New"),
        # embedded wins over links
        (
            {
                "_embedded": {"status": {"name": "Closed"}},
                "_links": {"status": {"href": "/s/2", "title": "New"}},
            },
            "Closed",
        ),
        # an "Unknown" placeholder in _embedded falls back to the link title
        (
            {
                "_embedded": {"status": {"name": "Unknown"}},
                "_links": {"status": {"href": "/s/2", "title": "Done"}},
            },
            "Done",
        ),
        ({"_links": {"status": {"href": None}}}, "-"),  # unset link
        ({}, "-"),
        ({"_embedded": None, "_links": None}, "-"),
    ],
)
def test_linked_name(resource, expected):
    assert linked_name(resource, "status", "-") == expected


def test_metrics_count_types_and_statuses_from_links():
    wps = [listed_wp(1, "Closed", "Bug"), listed_wp(2, "In progress", "Feature")]
    metrics = calculate_metrics(wps, [])
    assert (metrics["bug_count"], metrics["feature_count"]) == (1, 1)
    assert (metrics["done_count"], metrics["in_progress_count"]) == (1, 1)


def test_hours_split_by_activity_from_links():
    entries = [
        {
            "hours": 2.0,
            "_links": {"activity": {"href": "/a/1", "title": "Development"}},
        },
        {"hours": 1.0, "_links": {"activity": {"href": "/a/2", "title": "Testing"}}},
    ]
    metrics = calculate_metrics([], entries)
    assert (metrics["dev_hours"], metrics["qa_hours"]) == (2.0, 1.0)


def test_blockers_from_links_keep_status_and_assignee():
    (blocker,) = detect_blockers([listed_wp(7, "Blocked", assignee="Ada Lovelace")])
    assert blocker["id"] == 7
    assert blocker["status"] == "Blocked"
    assert blocker["assignee"] == "Ada Lovelace"


def test_unassigned_listed_wp_is_unassigned():
    (blocker,) = detect_blockers([listed_wp(7, "Blocked")])
    assert blocker["assignee"] == "Unassigned"


def test_row_from_links():
    row = format_work_package_row(
        listed_wp(3, "In progress", "Bug", assignee="Ada Lovelace")
    )
    assert row.startswith("| [Bug #3] |")
    assert "| Ada Lovelace |" in row
    assert row.endswith("| In progress |")


def test_markdown_report_from_listed_work_packages():
    wps = [
        listed_wp(1, "Blocked", "Bug", assignee="Ada Lovelace"),
        listed_wp(2, "New", "Task", assignee="Grace Hopper", dueDate="2026-12-10"),
        listed_wp(3, "Rejected", "Feature"),
    ]
    report = format_weekly_report_markdown(
        project={"id": 1, "name": "Demo"},
        work_packages=wps,
        time_entries=[],
        members=[],
        from_date="2026-11-30",
        to_date="2026-12-06",
    )
    assert "#1" in report and "Ada Lovelace" in report  # blocker listed, with assignee
    assert "#2 Work package 2 (Grace Hopper - ETA: 2026-12-10)" in report  # next week
    assert "| Rejected |" in report  # de-scoped table shows the status


@pytest.mark.parametrize("major", MAJORS)
def test_recorded_collection_elements(major):
    """Real list elements (OpenProject 14-17) have no _embedded block."""
    body = json.loads((FIXTURES / major / "work_packages_collection.json").read_text())[
        "body"
    ]
    elements = body["_embedded"]["elements"]
    for wp in elements:
        assert "_embedded" not in wp or "status" not in wp["_embedded"]
        links = wp["_links"]
        row = format_work_package_row(wp)
        assert row.startswith(f"| [{links['type']['title']} #{wp['id']}] |")
        assert row.endswith(f"| {links['status']['title']} |")
        assert "| Unassigned |" in row  # recorded work package has no assignee
        # Its dueDate is null: ETA TBD; done, it is dated by its last update (#197)
        assert row.split(" | ")[3] == "TBD"
        done = format_work_package_row(wp, done=True)
        assert done.split(" | ")[3] == wp["updatedAt"][:10]
    assert sum(len(v) for v in group_by_status(elements).values()) == len(elements)
