"""Time-entry hours and list filters in list_time_entries. Network-free.

OpenProject returns a time entry's ``hours`` as an ISO-8601 duration ("PT4H");
summing those raw strings used to raise TypeError. ``hours_to_float`` parses
them and the tool shows numeric hours plus a total. The work-package filter
(entity_* vs work_package by version) is covered in tests/test_compat.py.
"""

import json

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal

from openproject_mcp.utils.durations import hours_to_float


class _Client:
    """Fake client returning `entries` and recording the filters it was sent."""

    def __init__(self, entries):
        self.entries = entries
        self.filters = []

    async def get_time_entries(self, filters=None):
        self.filters.append(json.loads(filters) if filters else None)
        return {"_embedded": {"elements": self.entries}}


def _entry(entry_id, hours):
    return hal.time_entry(entry_id, hours, "2026-09-01")


@pytest.mark.parametrize(
    "value,expected",
    [
        ("PT4H", 4.0),
        ("PT1H30M", 1.5),
        ("PT45M", 0.75),
        ("PT8H15M", 8.25),
        ("P1DT2H", 26.0),
        ("PT0.5H", 0.5),
        ("PT1H30M36S", 1.51),
        (" PT2H ", 2.0),
        ("", 0.0),
        ("garbage", 0.0),
        (None, 0.0),
        (2.5, 2.5),
        (3, 3.0),
        ("2", 2.0),
        ("1.25", 1.25),
        ("P", 0.0),
        ("nan-ish", 0.0),
        ("nan", 0.0),
        ("inf", 0.0),
        ("PT1.2.3H", 0.0),
        (float("inf"), 0.0),
        (10**400, 0.0),
        ("P1DT", 0.0),
        (True, 0.0),
    ],
)
def test_hours_to_float(value, expected):
    """Lenient, unlike the mappers' ``hours_of``: anything that doesn't read
    as a finite duration is 0.0 (the deletion report)."""
    assert hours_to_float(value) == pytest.approx(expected)


async def test_durations_are_shown_as_hours_and_summed(tool_text):
    result = await tool_text(
        "list_time_entries", _Client([_entry(1, "PT4H"), _entry(2, "PT1H30M")])
    )
    assert "Found 2 time entries" in result
    assert "Hours: 4.0" in result
    assert "Hours: 1.5" in result
    assert "**Total Hours**: 5.5\n" in result
    assert "PT" not in result


async def test_hours_and_total_give_every_digit(tool_text):
    """The text gives the JSON's numbers, where 1.x rounded them to two
    decimals (0.33, 0.67); the total is the exact sum's, without float
    noise (#277 area 3)."""
    result = await tool_text(
        "list_time_entries",
        _Client([_entry(1, "PT20M"), _entry(2, "PT20M"), _entry(3, "PT19M48S")]),
    )
    assert result.count("  Hours: 0.3333333333333333\n") == 2
    assert "  Hours: 0.33\n" in result
    assert "**Total Hours**: 0.9966666666666667\n" in result


async def test_the_total_has_no_float_noise(tool_text):
    result = await tool_text(
        "list_time_entries", _Client([_entry(1, "PT6M"), _entry(2, "PT12M")])
    )
    assert "**Total Hours**: 0.3\n" in result  # not 0.30000000000000004


async def test_a_running_timer_counts_as_zero_in_the_total(tool_text):
    result = await tool_text(
        "list_time_entries", _Client([_entry(1, "PT2H"), _entry(2, None)])
    )
    assert "**Total Hours**: 2.0" in result


async def test_unreadable_hours_are_an_internal_error(tool_text):
    """An entry whose duration doesn't read is op-mcp's to report (#277,
    Q6 (a)), where 1.x counted it as 0 hours: OpenProject 15-18 never send
    one."""
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "list_time_entries", _Client([_entry(1, "PT2H"), _entry(3, "bogus")])
        )
    assert str(caught.value).startswith("Internal error: ")
    assert "unreadable duration: 'bogus'" in str(caught.value)


async def test_single_entry_wording(tool_text):
    text = await tool_text("list_time_entries", _Client([_entry(1, "PT1H")]))
    assert "Found 1 time entry:" in text


async def test_no_entries(tool_text):
    text = await tool_text("list_time_entries", _Client([]))
    assert text == "No time entries found."


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        ({}, None),
        ({"user_id": 7}, [{"user_id": {"operator": "=", "values": ["7"]}}]),
        (
            {"user_id": 7, "from_date": "2026-01-01", "to_date": "2026-12-31"},
            [
                {"user_id": {"operator": "=", "values": ["7"]}},
                {
                    "spent_on": {
                        "operator": "<>d",
                        "values": ["2026-01-01", "2026-12-31"],
                    }
                },
            ],
        ),
        (
            {"from_date": "2026-01-01"},
            [{"spent_on": {"operator": "<>d", "values": ["2026-01-01", ""]}}],
        ),
        (
            {"to_date": "2026-12-31"},
            [{"spent_on": {"operator": "<>d", "values": ["", "2026-12-31"]}}],
        ),
        # #258: the project, alone and with the others.
        ({"project_id": 98}, [{"project": {"operator": "=", "values": ["98"]}}]),
        (
            {"project_id": 98, "user_id": 7, "from_date": "2026-01-01"},
            [
                {"project": {"operator": "=", "values": ["98"]}},
                {"user_id": {"operator": "=", "values": ["7"]}},
                {"spent_on": {"operator": "<>d", "values": ["2026-01-01", ""]}},
            ],
        ),
    ],
)
async def test_project_user_and_date_filters(tool_text, kwargs, expected):
    client = _Client([])
    await tool_text("list_time_entries", client, **kwargs)
    assert client.filters == [expected]


async def test_the_project_combines_with_the_work_package(tool_text):
    """With a work package too, the project filter follows the work
    package's (entity_* on 16+, tried first), as the user and dates do."""
    client = _Client([])
    await tool_text("list_time_entries", client, project_id=98, work_package_id=37)
    assert client.filters == [
        [
            {"entity_type": {"operator": "=", "values": ["WorkPackage"]}},
            {"entity_id": {"operator": "=", "values": ["37"]}},
            {"project": {"operator": "=", "values": ["98"]}},
        ]
    ]
