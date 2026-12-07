"""The shared mappers: references from HAL links, and the Page of each way
op-mcp pages a list (ADR 0002, part 4). Network-free."""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from openproject_mcp.mapping import (
    UNDISCLOSED,
    date_of,
    hours_of,
    id_of_href,
    page_of_fetch_all,
    page_of_list,
    page_of_matching_window,
    page_of_window,
    principal_kind_of_href,
    ref_of_link,
    ref_of_resource,
    sent_link,
    timestamp_of,
)
from openproject_mcp.results import Page, Ref, SentLink
from openproject_mcp.utils.paging import (
    MatchingWindow,
    fetch_matching_window,
    fetch_window,
)


@pytest.mark.parametrize(
    "href, expected",
    [
        ("/api/v3/projects/42", 42),
        ("/api/v3/portfolios/5/", 5),
        ("/api/v3/users/me", None),
        (UNDISCLOSED, None),
        ("", None),
        (None, None),
    ],
)
def test_id_of_href(href, expected):
    assert id_of_href(href) == expected


@pytest.mark.parametrize(
    "href, expected",
    [
        # As OpenProject 15-18 link a membership's principal.
        ("/api/v3/users/6", "user"),
        ("/api/v3/groups/7", "group"),
        ("/api/v3/placeholder_users/12", "placeholder_user"),
        # Forms OpenProject doesn't emit but a proxy or caller might: a
        # trailing slash, an absolute URL.
        ("/api/v3/groups/7/", "group"),
        ("https://op.example.com/api/v3/groups/7", "group"),
        # An instance served under a path: only the segment before the ID counts.
        ("/groups/op/api/v3/users/5", "user"),
        ("https://host.example/groups/op/api/v3/users/5", "user"),
        ("/placeholder_users/op/api/v3/users/5", "user"),
        ("/users/op/api/v3/groups/7", "group"),
        # Anything else keeps the fallback, a user.
        ("/api/v3/principals/5", "user"),
        ("/api/v3/groups", "user"),
        ("5", "user"),
        (UNDISCLOSED, "user"),
        ("", "user"),
        (None, "user"),
    ],
)
def test_principal_kind_of_href(href, expected):
    assert principal_kind_of_href(href) == expected


@pytest.mark.parametrize(
    "link, expected",
    [
        # None: there is none (unassigned, top-level).
        (None, None),
        ({}, None),
        ({"href": None}, None),
        ({"href": None, "title": "ignored"}, None),
        # There is one, but the API key can't see it; the title explains
        # that and is not a name.
        (
            {
                "href": UNDISCLOSED,
                "title": "Undisclosed - The parent is invisible because of "
                "lacking permissions.",
            },
            Ref(id=None, name=None),
        ),
        (
            {"href": "/api/v3/projects/489", "title": "Platform"},
            Ref(id=489, name="Platform"),
        ),
        # No title: the name is unknown, which only the renderer spells.
        ({"href": "/api/v3/projects/489"}, Ref(id=489, name=None)),
        ({"href": "/api/v3/projects/489", "title": ""}, Ref(id=489, name=None)),
        ({"href": "/api/v3/programs/7", "title": "Program"}, Ref(id=7, name="Program")),
    ],
)
def test_ref_of_link(link, expected):
    assert ref_of_link(link) == expected


def test_ref_of_resource():
    assert ref_of_resource(None) is None
    assert ref_of_resource({}) is None
    assert ref_of_resource({"id": 3, "name": "New", "isClosed": False}) == Ref(
        id=3, name="New"
    )
    assert ref_of_resource({"id": 3}) == Ref(id=3, name=None)


@pytest.mark.parametrize(
    "value, expected",
    [("2026-12-31", date(2026, 12, 31)), ("", None), (None, None)],
)
def test_date_of(value, expected):
    assert date_of(value) == expected


@pytest.mark.parametrize(
    "value, expected",
    [
        ("PT1H30M", 1.5),
        ("P1DT2H", 26.0),
        ("PT20M", 1 / 3),
        ("PT0S", 0.0),
        (" PT2H ", 2.0),
        (2, 2.0),
        ("1.25", 1.25),
        (None, None),
    ],
)
def test_hours_of(value, expected):
    """None stays None: a time entry whose timer runs has no hours yet (#277).
    tests/test_time_entry_hours.py has the other forms."""
    assert hours_of(value) == (
        expected if expected is None else pytest.approx(expected)
    )


@pytest.mark.parametrize(
    "value",
    [
        "garbage",
        "",
        "P",
        "PT",
        "PT1.2.3H",
        "-PT1H",
        "inf",
        "nan",
        float("inf"),
        float("nan"),
        f"PT{'9' * 400}H",
        10**400,
        "P1DT",
        "PT1HT",
        True,
        False,
    ],
)
def test_hours_of_refuses_an_unreadable_duration(value):
    """The read is strict (#277, Q6 (a)): a duration that doesn't read, or
    isn't finite, raises, so the tool's answer is "Internal error" instead
    of hours op-mcp made up. OpenProject 15-18 never send one."""
    with pytest.raises(ValueError, match="^unreadable duration: "):
        hours_of(value)


@pytest.mark.parametrize(
    "value, expected",
    [
        # The 0.33 hours a user logged, which OpenProject sends in whole
        # seconds: added up in floats, its parts make 0.32999999999999996.
        ("PT19M48S", 0.33),
        ("PT1H1M3S", 1.0175),
        ("PT20M", 1 / 3),
        ("PT0.5H", 0.5),
        ("1.25", 1.25),
        ("1/3", None),  # no number float reads: refused
    ],
)
def test_hours_of_is_the_float_nearest_the_duration(value, expected):
    """Exactly, not approximately: the JSON gives every digit, and the text
    prints the same number (#277 area 3)."""
    if expected is None:
        with pytest.raises(ValueError, match="^unreadable duration: "):
            hours_of(value)
    else:
        assert hours_of(value) == expected


def test_sent_link():
    """A link as sent, for a hidden field (ADR 0004): its title and href as
    they are, the undisclosed URN and a null href included."""
    links = {
        "project": {"href": "/api/v3/projects/3", "title": "Platform"},
        "hidden": {"href": UNDISCLOSED, "title": "Undisclosed - invisible"},
        "none": {"href": None},
    }
    assert sent_link(links, "project") == SentLink(
        href="/api/v3/projects/3", title="Platform"
    )
    assert sent_link(links, "hidden") == SentLink(
        href=UNDISCLOSED, title="Undisclosed - invisible"
    )
    assert sent_link(links, "none") == SentLink(href=None, title=None)
    assert sent_link(links, "author") is None


@pytest.mark.parametrize(
    "value, expected",
    [
        # OpenProject's own form, on every supported major.
        (
            "2026-11-30T21:08:11.501Z",
            datetime(2026, 11, 30, 21, 8, 11, 501000, tzinfo=UTC),
        ),
        ("2025-01-01T00:00:00Z", datetime(2025, 1, 1, tzinfo=UTC)),
        (
            "2025-12-11T23:59:59.999+01:00",
            datetime(
                2025, 12, 11, 23, 59, 59, 999000, tzinfo=timezone(timedelta(hours=1))
            ),
        ),
        # No offset: naive, as datetime.fromisoformat reads it.
        ("2025-12-11T10:30:45", datetime(2025, 12, 11, 10, 30, 45)),
        ("", None),
        (None, None),
    ],
)
def test_timestamp_of(value, expected):
    result = timestamp_of(value)
    assert result == expected
    if result is not None:
        assert result.utcoffset() == expected.utcoffset()


ITEMS = [{"id": i} for i in range(1, 46)]  # 45 items


def _pager(items=ITEMS):
    async def fetch_page(page, size):
        start = (page - 1) * size
        return {
            "total": len(items),
            "_embedded": {"elements": items[start : start + size]},
        }

    return fetch_page


async def test_page_of_a_window():
    result = await fetch_window(_pager(), offset=20, page_size=20)
    assert page_of_window(result, 20) == Page(
        offset=20, count=20, total=45, total_exact=True, next_offset=40, truncated=False
    )
    last = await fetch_window(_pager(), offset=40, page_size=20)
    assert page_of_window(last, 40).next_offset is None
    past = await fetch_window(_pager(), offset=60, page_size=20)
    assert page_of_window(past, 60) == Page(
        offset=60,
        count=0,
        total=45,
        total_exact=True,
        next_offset=None,
        truncated=False,
    )


def test_page_of_a_window_that_contradicts_its_total():
    """No items although ``total`` says the window should hold some: there is
    no next page to point to."""
    result = {"total": 5, "_embedded": {"elements": []}}
    assert page_of_window(result, 0) == Page(
        offset=0, count=0, total=5, total_exact=True, next_offset=None, truncated=False
    )


def test_page_of_a_window_without_a_total():
    """As the tools do today: without ``total``, the window is the whole list."""
    page = page_of_window({"_embedded": {"elements": [{"id": 1}]}}, 0)
    assert (page.total, page.next_offset) == (1, None)


async def test_page_of_a_matching_window_whose_total_is_a_lower_bound():
    window = await fetch_matching_window(
        _pager(),
        lambda row: row["id"] % 3 == 0,
        offset=0,
        page_size=5,
        scan_page_size=10,
    )
    assert not window.complete
    assert page_of_matching_window(window, 0) == Page(
        offset=0,
        count=5,
        total=window.total,
        total_exact=False,
        next_offset=5,
        truncated=False,
    )


async def test_page_of_a_capped_matching_window_is_truncated():
    window = await fetch_matching_window(
        _pager(),
        lambda row: row["id"] % 3 == 0,
        offset=0,
        page_size=20,
        scan_page_size=10,
        max_scanned=20,
    )
    assert window.capped
    page = page_of_matching_window(window, 0)
    assert (page.truncated, page.total_exact, page.next_offset) == (True, False, None)
    assert (page.count, page.total) == (6, 6)


def test_page_of_a_complete_matching_window():
    window = MatchingWindow(elements=[{"id": 3}], total=1, scanned=45, server_total=45)
    assert page_of_matching_window(window, 0) == Page(
        offset=0, count=1, total=1, total_exact=True, next_offset=None, truncated=False
    )


@pytest.mark.parametrize(
    "result, count, total, truncated",
    [
        ({"count": 500, "total": 700, "_embedded": {"elements": []}}, 500, 700, True),
        ({"count": 3, "total": 3, "_embedded": {"elements": []}}, 3, 3, False),
        ({"_embedded": {"elements": [{}, {}]}}, 2, 2, False),
        ({"total": 9, "_embedded": {"elements": [{}, {}]}}, 2, 9, True),
    ],
)
def test_page_of_a_list_read_whole(result, count, total, truncated):
    assert page_of_fetch_all(result) == Page(
        offset=0,
        count=count,
        total=total,
        total_exact=True,
        next_offset=None,
        truncated=truncated,
    )


def test_page_of_an_unpaged_list():
    assert page_of_list(["a", "b"]) == Page(
        offset=0, count=2, total=2, total_exact=True, next_offset=None, truncated=False
    )
    assert page_of_list([]).count == 0
