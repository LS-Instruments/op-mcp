"""The shared pieces of the renderers (ADR 0002, part 2). Network-free.

The paging text is checked from the ``Page`` each way op-mcp pages a list
builds (``mapping``).
"""

import time
from datetime import UTC, datetime, timedelta, timezone, tzinfo

import pytest
from system_env import posix_only

from openproject_mcp import mapping
from openproject_mcp.presentation import (
    display_value,
    has_renderer,
    notices_block,
    pagination_footer,
    render,
    sent_time,
    truncation_warning,
    yes_no,
)
from openproject_mcp.results import Notice, Page, Ref, ResultModel
from openproject_mcp.utils import paging


def _pager(items):
    async def fetch_page(page, size):
        start = (page - 1) * size
        return {
            "total": len(items),
            "_embedded": {"elements": items[start : start + size]},
        }

    return fetch_page


@pytest.mark.parametrize(
    ("total", "page_size", "offset", "noun", "expected"),
    [
        (
            45,
            20,
            0,
            "news entries",
            "\n📄 **Pagination**: Showing 1-20 of 45 news entries total\n   Use `offset=20` to see the next page\n",
        ),
        (
            45,
            20,
            20,
            "news entries",
            "\n📄 **Pagination**: Showing 21-40 of 45 news entries total\n   Use `offset=40` to see the next page\n",
        ),
        (
            45,
            20,
            40,
            "news entries",
            "\n📄 **Pagination**: Showing 41-45 of 45 news entries total\n",
        ),
        (
            45,
            10,
            3,
            "",
            "\n📄 **Pagination**: Showing 4-13 of 45 total\n   Use `offset=13` to see the next page\n",
        ),
        (
            45,
            20,
            60,
            "news entries",
            "\n📄 **Pagination**: offset 60 is past the end (45 news entries total)\n",
        ),
        (
            5,
            20,
            0,
            "news entries",
            "\n📄 **Pagination**: Showing 1-5 of 5 news entries total: the whole list\n",
        ),
        (5, 20, 0, "", "\n📄 **Pagination**: Showing 1-5 of 5 total: the whole list\n"),
        # An empty list read from offset 0: the renderer says so.
        (0, 20, 0, "news entries", ""),
        (
            0,
            20,
            10,
            "news entries",
            "\n📄 **Pagination**: offset 10 is past the end (0 news entries total)\n",
        ),
    ],
)
async def test_the_footer_of_a_window(total, page_size, offset, noun, expected):
    """Where a window fetched with ``fetch_window`` sits in the list, the
    next offset, and a first page that holds the whole list as such (#368)."""
    items = [{"id": i} for i in range(1, total + 1)]
    result = await paging.fetch_window(_pager(items), offset, page_size)
    page = mapping.page_of_window(result, offset)
    assert pagination_footer(page, noun) == expected


@pytest.mark.parametrize(
    ("result", "offset", "expected"),
    [
        (
            {"total": 5, "_embedded": {"elements": []}},
            0,
            "\n📄 **Pagination**: offset 0 is past the end (5 total)\n",
        ),
        (
            {"total": 5, "_embedded": {"elements": []}},
            2,
            "\n📄 **Pagination**: offset 2 is past the end (5 total)\n",
        ),
        (
            {"total": 1, "_embedded": {"elements": [{}, {}]}},
            0,
            "\n📄 **Pagination**: Showing 1-2 of 1 total: the whole list\n",
        ),
    ],
)
def test_the_footer_of_a_window_that_contradicts_its_total(result, offset, expected):
    """OpenProject's ``total`` and the items it returns disagree, as the
    consistent windows above never do: the footer prints both as sent."""
    page = mapping.page_of_window(result, offset)
    assert pagination_footer(page) == expected


@pytest.mark.parametrize(
    ("every", "page_size", "offset", "max_scanned", "expected"),
    [
        # The scan stopped one match past the window: a lower bound.
        (
            3,
            5,
            0,
            2000,
            "\n📄 **Pagination**: Showing 1-5 of at least 6 work packages\n   Use `offset=5` to see the next page\n",
        ),
        # Every item was scanned: the total is exact.
        (
            3,
            5,
            10,
            2000,
            "\n📄 **Pagination**: Showing 11-15 of 15 work packages total\n",
        ),
        (
            1,
            20,
            0,
            2000,
            "\n📄 **Pagination**: Showing 1-20 of at least 30 work packages\n   Use `offset=20` to see the next page\n",
        ),
        # No match, every item scanned: the renderer says none was found.
        (50, 5, 0, 2000, ""),
        # The scan stopped at its safety limit (the warning says so), and
        # with a lower bound the footer claims no complete list.
        (3, 5, 0, 10, ""),
        (
            1,
            20,
            40,
            30,
            "\n📄 **Pagination**: offset 40 is past the end (at least 30 work packages)\n",
        ),
    ],
)
async def test_the_footer_of_a_matching_window(
    every, page_size, offset, max_scanned, expected
):
    """A window of the items that passed op-mcp's own test
    (``fetch_matching_window``): its total reads as a lower bound unless
    every item was scanned."""
    items = [{"id": i} for i in range(1, 46)]
    window = await paging.fetch_matching_window(
        _pager(items),
        lambda row: row["id"] % every == 0,
        offset,
        page_size,
        scan_page_size=10,
        max_scanned=max_scanned,
    )
    page = mapping.page_of_matching_window(window, offset)
    assert pagination_footer(page, "work packages") == expected


CUT = "the list was cut at the safety limit."


@pytest.mark.parametrize(
    ("result", "warning"),
    [
        (
            {"count": 500, "total": 700, "_embedded": {"elements": []}},
            f"⚠️ Showing 500 of 700 users: {CUT}",
        ),
        ({"count": 3, "total": 3, "_embedded": {"elements": []}}, ""),
        ({"count": 0, "total": 0, "_embedded": {"elements": []}}, ""),
        ({"_embedded": {"elements": [{}, {}]}}, ""),
        (
            {"total": 9, "_embedded": {"elements": [{}, {}]}},
            f"⚠️ Showing 2 of 9 users: {CUT}",
        ),
    ],
)
@pytest.mark.parametrize(
    "hint", ["", "Narrow the list with the status or name filters."]
)
def test_the_warning_of_a_list_read_whole(result, warning, hint):
    """A list read whole that the safety limit cut says how many items of
    how many, and the hint; a list read whole says nothing."""
    page = mapping.page_of_fetch_all(result)
    expected = f"{warning}{f' {hint}' if hint else ''}\n\n" if warning else ""
    assert truncation_warning(page, "users", hint) == expected


@pytest.mark.parametrize(
    ("count", "footer"),
    [
        (0, ""),
        (1, "\n📄 **Pagination**: Showing 1-1 of 1 status total: the whole list\n"),
        (8, "\n📄 **Pagination**: Showing 1-8 of 8 statuses total: the whole list\n"),
    ],
)
def test_an_unpaged_list_reads_as_whole(count, footer):
    page = mapping.page_of_list(range(count))
    assert pagination_footer(page, "statuses", singular="status") == footer
    assert truncation_warning(page, "statuses") == ""


def _page(**fields):
    defaults = dict(
        offset=0,
        count=0,
        total=None,
        total_exact=True,
        next_offset=None,
        truncated=False,
    )
    return Page(**{**defaults, **fields})


def test_the_warning_gives_a_lower_bound_as_one():
    """A scan cut at the safety limit knows only a lower bound of the total
    (list_work_packages' no_parent_only, a percentage range): the warning
    says "at least", as the header and the footer do (#277 area 5,
    decision 4 (d))."""
    page = _page(offset=20, count=5, total=47, total_exact=False, truncated=True)
    assert truncation_warning(page, "work packages") == (
        "⚠️ Showing 5 of at least 47 work packages: the list was cut at the "
        "safety limit.\n\n"
    )
    exact = page.model_copy(update={"total_exact": True})
    assert truncation_warning(exact, "work packages").startswith(
        "⚠️ Showing 5 of 47 work packages: "
    )


def test_a_footer_without_a_total():
    """No mapper builds one today; the footer then leaves the total out."""
    assert pagination_footer(_page(count=5)) == ""
    assert pagination_footer(_page(offset=5, count=5, next_offset=10), "items") == (
        "\n📄 **Pagination**: Showing 6-10\n   Use `offset=10` to see the next page\n"
    )
    assert pagination_footer(_page(offset=5)) == (
        "\n📄 **Pagination**: offset 5 is past the end\n"
    )


def test_notices_are_printed_as_warnings():
    notices = [
        Notice(
            code="scan_capped", field=None, message="Only the first 2000 were checked."
        ),
        Notice(code="deprecated", field="status", message="Use status_ids instead."),
    ]
    assert notices_block(notices) == (
        "\n⚠️ Only the first 2000 were checked.\n\n⚠️ Use status_ids instead.\n"
    )
    assert notices_block([]) == ""


def test_values_are_spelled_as_before():
    assert (yes_no(True), yes_no(0), display_value(False), display_value(2.5)) == (
        "Yes",
        "No",
        "No",
        "2.5",
    )


@pytest.mark.parametrize(
    "value",
    [
        "2026-11-30T21:08:11.501Z",
        "2025-12-11T10:30:45.123Z",
        "2025-01-01T00:00:00.000Z",
        "2026-02-28T23:59:59.999Z",
        "0999-01-02T03:04:05.006Z",
    ],
)
def test_openproject_times_are_printed_as_sent(value):
    """OpenProject's own form reads back to the same string (every recorded
    one: tests/contract/test_contract.py)."""
    assert sent_time(mapping.timestamp_of(value)) == value


@pytest.mark.parametrize(
    "value, expected",
    [
        # Already UTC, in the other spellings: the same instant.
        ("2025-12-11T10:30:45Z", "2025-12-11T10:30:45.000Z"),
        ("2025-12-11T10:30:45+00:00", "2025-12-11T10:30:45.000Z"),
        ("2025-12-11T10:30:45.1+00:00", "2025-12-11T10:30:45.100Z"),
        # Another offset is converted, across the day and year.
        ("2025-12-11T23:59:59.999+01:00", "2025-12-11T22:59:59.999Z"),
        ("2025-12-31T20:00:00.000-05:00", "2026-01-01T01:00:00.000Z"),
        ("2026-03-01T05:30:00.250+05:30", "2026-03-01T00:00:00.250Z"),
    ],
)
def test_other_offsets_are_printed_in_utc(value, expected):
    assert sent_time(mapping.timestamp_of(value)) == expected


def test_microseconds_are_cut_to_milliseconds_not_rounded():
    """As Ruby's iso8601(3) cuts them."""
    assert sent_time(datetime(2026, 11, 30, 21, 8, 11, 501999, tzinfo=UTC)) == (
        "2026-11-30T21:08:11.501Z"
    )
    assert sent_time(datetime(2026, 11, 30, 23, 59, 59, 999999, tzinfo=UTC)) == (
        "2026-11-30T23:59:59.999Z"
    )
    aware = datetime(2026, 1, 1, 0, 0, 0, 999, tzinfo=timezone(timedelta(hours=-2)))
    assert sent_time(aware) == "2026-01-01T02:00:00.000Z"


@pytest.mark.parametrize("zone", ["UTC", "Europe/Zurich", "America/New_York"])
def test_a_naive_time_is_read_as_utc_whatever_the_machines_zone(zone, monkeypatch):
    """A string without an offset (OpenProject sends none) gives a naive
    datetime; it is printed as UTC, not shifted by the local zone."""
    posix_only("time.tzset")
    monkeypatch.setenv("TZ", zone)
    time.tzset()
    try:
        naive = mapping.timestamp_of("2025-12-11T10:30:45.123")
        assert naive.tzinfo is None
        assert sent_time(naive) == "2025-12-11T10:30:45.123Z"
    finally:
        monkeypatch.undo()
        time.tzset()


class _NoOffset(tzinfo):
    """A tzinfo that knows no offset: Python counts its datetimes as naive."""

    def utcoffset(self, dt):
        return None

    def dst(self, dt):
        return None

    def tzname(self, dt):
        return None


@pytest.mark.parametrize("zone", ["UTC", "Europe/Zurich", "America/New_York"])
def test_a_tzinfo_without_an_offset_is_read_as_utc_too(zone, monkeypatch):
    """Naive also means a tzinfo whose utcoffset() is None, which astimezone
    would read as the machine's local time."""
    posix_only("time.tzset")
    monkeypatch.setenv("TZ", zone)
    time.tzset()
    try:
        value = datetime(2025, 12, 11, 10, 30, 45, 123000, tzinfo=_NoOffset())
        assert sent_time(value) == "2025-12-11T10:30:45.123Z"
    finally:
        monkeypatch.undo()
        time.tzset()


def test_a_model_without_a_renderer_has_none():
    class Lonely(ResultModel):
        """A model nobody renders."""

    assert not has_renderer(Lonely)
    assert not has_renderer(Ref)
    with pytest.raises(TypeError, match="no renderer for Lonely"):
        render(Lonely())


def test_a_registered_renderer_renders():
    class Rendered(ResultModel):
        """A model with a renderer."""

    @render.register
    def _(result: Rendered) -> str:
        return "rendered"

    assert has_renderer(Rendered)
    assert render(Rendered()) == "rendered"
