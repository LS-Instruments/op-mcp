"""Unassigned work packages are shown as such (issue #77)."""

import pytest

from openproject_mcp.utils.formatting import (
    assignee_label,
    format_work_package_detail,
    format_work_package_list,
)


@pytest.mark.parametrize(
    "links,label",
    [
        (
            {"assignee": {"href": "/api/v3/users/3", "title": "Ada Lovelace"}},
            "Ada Lovelace",
        ),
        ({"assignee": {"href": None}}, "Unassigned"),  # how OpenProject marks "nobody"
        ({"assignee": {"href": None, "title": "stale"}}, "Unassigned"),
        ({"assignee": None}, "Unassigned"),
        ({}, "Unassigned"),
        (
            {"assignee": {"href": "/api/v3/users/3"}},
            "Unknown",
        ),  # assigned, name not sent
    ],
)
def test_assignee_label(links, label):
    assert assignee_label(links) == label


def test_list_and_detail_agree_for_unassigned():
    wp = {
        "id": 1,
        "subject": "S",
        "_embedded": {},
        "_links": {"assignee": {"href": None}},
    }
    assert "Assignee: Unassigned" in format_work_package_list([wp])
    assert "**Assignee**: Unassigned" in format_work_package_detail(wp)
