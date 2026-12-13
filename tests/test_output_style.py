"""Output conventions shared by all tools (#194). Network-free."""

import pytest
from fixtures import hal

from openproject_mcp.mapping.work_packages import work_package_item
from openproject_mcp.presentation.common import display_value, yes_no
from openproject_mcp.presentation.work_packages import work_package_list
from openproject_mcp.results import Page


@pytest.mark.parametrize(
    "value,expected",
    [(True, "Yes"), (False, "No"), (None, "No"), (1, "Yes"), ("", "No")],
)
def test_yes_no(value, expected):
    assert yes_no(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [(True, "Yes"), (False, "No"), (0, "0"), (1, "1"), (2.5, "2.5"), ("x", "x")],
)
def test_display_value_spells_booleans_only(value, expected):
    # 0 and 1 are numbers, not booleans, even though bool is an int subclass.
    assert display_value(value) == expected


WORK_PACKAGES = [
    work_package_item(hal.listed_work_package(7, "Seven"), closed={1: False})
]


def _page(count: int, total: int, *, exact: bool = True) -> Page:
    return Page(
        offset=0 if count else 40,
        count=count,
        total=total,
        total_exact=exact,
        next_offset=None,
        truncated=False,
    )


def test_work_package_list_default_heading():
    """One work package in the singular (#418)."""
    assert work_package_list(WORK_PACKAGES, _page(1, 1)).startswith(
        "✅ Found 1 work package:\n\n### 📋 #7: Seven\n"
    )


@pytest.mark.parametrize(
    "exact, heading",
    [
        (True, "✅ Found 45 work packages:"),
        (False, "✅ Found at least 45 work packages:"),
    ],
)
def test_work_package_list_default_heading_counts_the_total(exact, heading):
    """A page of one from a result of 45: the header gives the 45 (#233)."""
    text = work_package_list(WORK_PACKAGES, _page(1, 45, exact=exact))
    assert text.startswith(f"{heading}\n\n### 📋 #7: Seven\n")


def test_work_package_list_heading_replaces_the_default():
    text = work_package_list(WORK_PACKAGES, _page(1, 1), "**My title**: 1")
    assert text.startswith("**My title**: 1\n\n### 📋 #7: Seven\n")
    assert "Found" not in text


def test_work_package_list_empty_ignores_heading():
    assert work_package_list([], _page(0, 0), "**My title**") == (
        "No work packages found."
    )


@pytest.mark.parametrize(
    "heading, exact, expected",
    [
        (None, True, "✅ Found 45 work packages\n"),
        (None, False, "✅ Found at least 45 work packages\n"),
        ("**My title**: 45", True, "**My title**: 45\n"),
    ],
)
def test_work_package_list_page_past_the_end_keeps_the_total(heading, exact, expected):
    """An empty page of a result of 45 isn't "none found": the heading gives
    the 45 and the caller's footer says the page is past the end (#233)."""
    text = work_package_list([], _page(0, 45, exact=exact), heading)
    assert text == expected
