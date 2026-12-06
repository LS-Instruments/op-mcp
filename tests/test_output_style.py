"""Output conventions shared by all tools (#194). Network-free."""

import pytest

from openproject_mcp.utils.formatting import (
    display_value,
    format_work_package_list,
    yes_no,
)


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


WORK_PACKAGES = [{"id": 7, "subject": "Seven", "_links": {"status": {"title": "New"}}}]


def test_work_package_list_default_heading():
    assert format_work_package_list(WORK_PACKAGES).startswith(
        "✅ Found 1 work package(s):\n\n### 📋 #7: Seven\n"
    )


@pytest.mark.parametrize(
    "at_least, heading",
    [
        (False, "✅ Found 45 work package(s):"),
        (True, "✅ Found at least 45 work package(s):"),
    ],
)
def test_work_package_list_default_heading_counts_the_total(at_least, heading):
    """A page of one from a result of 45: the header gives the 45 (#233)."""
    text = format_work_package_list(WORK_PACKAGES, total=45, at_least=at_least)
    assert text.startswith(f"{heading}\n\n### 📋 #7: Seven\n")


def test_work_package_list_heading_replaces_the_default():
    text = format_work_package_list(WORK_PACKAGES, heading="**My title**: 1")
    assert text.startswith("**My title**: 1\n\n### 📋 #7: Seven\n")
    assert "Found" not in text


def test_work_package_list_empty_ignores_heading():
    assert format_work_package_list([], heading="**My title**") == (
        "No work packages found."
    )


@pytest.mark.parametrize("total", [None, 0])
def test_work_package_list_empty_result_says_none(total):
    assert format_work_package_list([], total=total) == "No work packages found."


@pytest.mark.parametrize(
    "heading, at_least, expected",
    [
        (None, False, "✅ Found 45 work package(s)\n"),
        (None, True, "✅ Found at least 45 work package(s)\n"),
        ("**My title**: 45", False, "**My title**: 45\n"),
    ],
)
def test_work_package_list_page_past_the_end_keeps_the_total(
    heading, at_least, expected
):
    """An empty page of a result of 45 isn't "none found": the heading gives
    the 45 and the caller's footer says the page is past the end (#233)."""
    text = format_work_package_list([], heading=heading, total=45, at_least=at_least)
    assert text == expected
