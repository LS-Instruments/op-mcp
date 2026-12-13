"""Unassigned work packages are shown as such (issue #77)."""

import pytest
from fixtures import hal

from openproject_mcp.mapping import page_of_list
from openproject_mcp.mapping.work_packages import work_package, work_package_item
from openproject_mcp.presentation import render
from openproject_mcp.presentation.work_packages import work_package_list


@pytest.mark.parametrize(
    "links,label",
    [
        (
            {"assignee": {"href": "/api/v3/users/3", "title": "Ada Lovelace"}},
            "Ada Lovelace (ID: 3)",
        ),
        ({"assignee": {"href": None}}, "Unassigned"),  # how OpenProject marks "nobody"
        ({"assignee": {"href": None, "title": "stale"}}, "Unassigned"),
        ({"assignee": None}, "Unassigned"),
        ({}, "Unassigned"),
        (
            {"assignee": {"href": "/api/v3/users/3"}},
            "Unknown (ID: 3)",
        ),  # assigned, name not sent
    ],
)
def test_assignee_label(links, label):
    wp = hal.work_package(1, "S", _links=links)
    assert f"**Assignee**: {label}\n" in render(work_package(wp))
    items = [work_package_item(wp, closed={1: False})]
    assert f"Assignee: {label}\n" in work_package_list(items, page_of_list(items))


def test_list_and_detail_agree_for_unassigned():
    """The shared work-package list's text (every list of work packages) and
    get_work_package's text."""
    wp = hal.work_package(1, "S", _links={"assignee": {"href": None}})
    items = [work_package_item(wp, closed={1: False})]
    assert "Assignee: Unassigned" in work_package_list(items, page_of_list(items))
    assert "**Assignee**: Unassigned" in render(work_package(wp))
