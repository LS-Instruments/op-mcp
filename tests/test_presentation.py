"""The shared pieces of the renderers (ADR 0002, part 2). Network-free.

Each area keeps its Markdown byte-identical when it moves to result models
(ADR 0002, part 6), so the paging text rendered from a ``Page`` must be the
text ``utils/paging.py`` writes today for the same list: these tests compare
the two over every paging form.
"""

import itertools
import time
from datetime import UTC, datetime, timedelta, timezone, tzinfo

import pytest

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
from openproject_mcp.utils import formatting, paging


def _pager(items):
    async def fetch_page(page, size):
        start = (page - 1) * size
        return {
            "total": len(items),
            "_embedded": {"elements": items[start : start + size]},
        }

    return fetch_page


NOUNS = ["", "news entries"]


@pytest.mark.parametrize("total", [0, 1, 5, 20, 45])
async def test_the_footer_of_a_window_is_todays(total):
    items = [{"id": i} for i in range(1, total + 1)]
    for page_size, offset, noun in itertools.product(
        [1, 10, 20], [0, 1, 3, 10, 20, 44, 45, 60], NOUNS
    ):
        result = await paging.fetch_window(_pager(items), offset, page_size)
        elements = result["_embedded"]["elements"]
        today = paging.pagination_footer(
            offset, len(elements), result.get("total", len(elements)), noun
        )
        page = mapping.page_of_window(result, offset)
        assert pagination_footer(page, noun) == today, (offset, page_size, noun)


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
            "",
        ),
    ],
)
def test_the_footer_of_a_window_that_contradicts_its_total_is_todays(
    result, offset, expected
):
    """OpenProject's ``total`` and the items it returns disagree, as the
    consistent windows above never do."""
    elements = result["_embedded"]["elements"]
    today = paging.pagination_footer(offset, len(elements), result["total"])
    page = mapping.page_of_window(result, offset)
    assert pagination_footer(page) == today == expected


@pytest.mark.parametrize("max_scanned", [2000, 10, 30])
@pytest.mark.parametrize("every", [1, 3, 50])
async def test_the_footer_of_a_matching_window_is_todays(max_scanned, every):
    items = [{"id": i} for i in range(1, 46)]
    for page_size, offset, noun in itertools.product(
        [1, 5, 20], [0, 2, 5, 14, 15, 40], NOUNS
    ):
        window = await paging.fetch_matching_window(
            _pager(items),
            lambda row: row["id"] % every == 0,  # noqa: B023 (used at once)
            offset,
            page_size,
            scan_page_size=10,
            max_scanned=max_scanned,
        )
        today = paging.pagination_footer(
            offset, len(window.elements), window.total, noun, not window.complete
        )
        page = mapping.page_of_matching_window(window, offset)
        assert pagination_footer(page, noun) == today, (offset, page_size, noun)


@pytest.mark.parametrize(
    "result",
    [
        {"count": 500, "total": 700, "_embedded": {"elements": []}},
        {"count": 3, "total": 3, "_embedded": {"elements": []}},
        {"count": 0, "total": 0, "_embedded": {"elements": []}},
        {"_embedded": {"elements": [{}, {}]}},
        {"total": 9, "_embedded": {"elements": [{}, {}]}},
    ],
)
@pytest.mark.parametrize(
    "hint", ["", "Narrow the list with the status or name filters."]
)
def test_the_warning_of_a_list_read_whole_is_todays(result, hint):
    today = paging.truncation_warning(result, "users", hint)
    page = mapping.page_of_fetch_all(result)
    assert truncation_warning(page, "users", hint) == today


@pytest.mark.parametrize("count", [0, 1, 8])
def test_an_unpaged_list_has_no_footer(count):
    page = mapping.page_of_list(range(count))
    assert pagination_footer(page) == paging.pagination_footer(0, count, count) == ""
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
    # utils/formatting.py keeps the names until it goes (ADR 0002, part 2).
    assert formatting.yes_no is yes_no
    assert formatting.display_value is display_value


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
