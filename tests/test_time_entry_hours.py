"""Time-entry hours and list filters in list_time_entries. Network-free.

OpenProject returns a time entry's ``hours`` as an ISO-8601 duration ("PT4H");
summing those raw strings used to raise TypeError. ``hours_to_float`` parses
them and the tool shows numeric hours plus a total. The work-package filter
(entity_* vs work_package by version) is covered in tests/test_compat.py.
"""

import json

import pytest

from openproject_mcp.tools import time_entries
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
    return {"id": entry_id, "hours": hours, "spentOn": "2026-09-01"}


@pytest.fixture
def use_client(monkeypatch):
    def install(entries):
        client = _Client(entries)
        monkeypatch.setattr(time_entries, "get_client", lambda: client)
        return client

    return install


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
    ],
)
def test_hours_to_float(value, expected):
    assert hours_to_float(value) == pytest.approx(expected)


async def test_durations_are_shown_as_hours_and_summed(use_client):
    use_client([_entry(1, "PT4H"), _entry(2, "PT1H30M")])
    result = await time_entries.list_time_entries.fn()
    assert "Found 2 time entries" in result
    assert "Hours: 4.0" in result
    assert "Hours: 1.5" in result
    assert result.endswith("**Total Hours**: 5.5\n")
    assert "PT" not in result


async def test_hours_and_total_are_rounded(use_client):
    use_client([_entry(1, "PT20M"), _entry(2, "PT20M")])
    result = await time_entries.list_time_entries.fn()
    assert result.count("Hours: 0.33") == 2
    assert "**Total Hours**: 0.67" in result


async def test_unparseable_hours_count_as_zero(use_client):
    use_client([_entry(1, "PT2H"), _entry(2, None), _entry(3, "bogus")])
    result = await time_entries.list_time_entries.fn()
    assert "❌" not in result
    assert "**Total Hours**: 2.0" in result


async def test_single_entry_wording(use_client):
    use_client([_entry(1, "PT1H")])
    assert "Found 1 time entry:" in await time_entries.list_time_entries.fn()


async def test_no_entries(use_client):
    use_client([])
    assert await time_entries.list_time_entries.fn() == "No time entries found."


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
    ],
)
async def test_user_and_date_filters(use_client, kwargs, expected):
    client = use_client([])
    await time_entries.list_time_entries.fn(**kwargs)
    assert client.filters == [expected]
