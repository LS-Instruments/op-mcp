"""Unassigned work packages are shown as such (issue #77)."""

import pytest
from fixtures import hal

from openproject_mcp.mapping import page_of_list
from openproject_mcp.mapping.work_packages import work_package, work_package_item
from openproject_mcp.presentation import render
from openproject_mcp.presentation.work_packages import work_package_list
from openproject_mcp.utils.formatting import assignee_label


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
    """The shared work-package list's text (every list of work packages) and
    get_work_package's text."""
    wp = hal.work_package(1, "S", _links={"assignee": {"href": None}})
    items = [work_package_item(wp)]
    assert "Assignee: Unassigned" in work_package_list(items, page_of_list(items))
    assert "**Assignee**: Unassigned" in render(work_package(wp))
