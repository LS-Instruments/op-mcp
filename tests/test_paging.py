"""Unit coverage for item-offset pagination over OpenProject page numbers.

OpenProject's ``offset`` is a 1-based page number; the tools' ``offset`` is a
0-based item index. Before the fix the tools passed it through unchanged, so
"next page" (offset=20, page_size=20) fetched page 20. Network-free.
"""

import json
from pathlib import Path

import pytest
from fixtures import hal

from openproject_mcp.arguments import InvalidArgument
from openproject_mcp.mapping import page_of_window
from openproject_mcp.presentation import pagination_footer
from openproject_mcp.utils.paging import (
    MAX_PAGE_SIZE,
    check_paging,
    fetch_matching_window,
    fetch_window,
)

ITEMS = [{"id": i} for i in range(1, 46)]  # 45 items
SNAPSHOT = Path(__file__).parent / "snapshots" / "tools_list.json"


def _pager(items=ITEMS, calls=None):
    """Fake OpenProject collection endpoint with page-number semantics."""

    async def fetch_page(page, size):
        if calls is not None:
            calls.append((page, size))
        start = (page - 1) * size
        return {
            "total": len(items),
            "_embedded": {"elements": items[start : start + size]},
        }

    return fetch_page


def _ids(result):
    return [e["id"] for e in result["_embedded"]["elements"]]


async def test_aligned_offset_fetches_one_page():
    calls = []
    result = await fetch_window(_pager(calls=calls), offset=20, page_size=20)
    assert _ids(result) == list(range(21, 41))
    assert calls == [(2, 20)]
    assert result["total"] == 45


async def test_the_fetched_page_is_not_modified():
    """fetch_window builds its result from a copy (pages may be shared or typed read-only)."""
    page = {"total": 20, "_embedded": {"elements": ITEMS[10:20]}}  # the last page

    async def fetch_page(number, size):
        return page

    result = await fetch_window(fetch_page, offset=12, page_size=10)
    assert _ids(result) == list(range(13, 21))
    assert [e["id"] for e in page["_embedded"]["elements"]] == list(range(11, 21))


async def test_unaligned_offset_spans_two_pages():
    calls = []
    result = await fetch_window(_pager(calls=calls), offset=15, page_size=10)
    assert _ids(result) == list(range(16, 26))
    assert calls == [(2, 10), (3, 10)]


async def test_last_partial_window_does_not_fetch_past_the_end():
    calls = []
    result = await fetch_window(_pager(calls=calls), offset=42, page_size=10)
    assert _ids(result) == [43, 44, 45]
    assert calls == [(5, 10)]


async def test_offset_past_the_end_is_empty():
    result = await fetch_window(_pager(), offset=100, page_size=20)
    assert _ids(result) == []


@pytest.mark.parametrize("offset,size", [(-1, 20), (0, 0)])
async def test_invalid_arguments_raise(offset, size):
    with pytest.raises(InvalidArgument):
        await fetch_window(_pager(), offset=offset, page_size=size)


@pytest.mark.parametrize(
    "arguments, message",
    [
        ({"offset": -1, "page_size": 20}, "offset must be >= 0"),
        ({"page_size": 0}, "page_size must be >= 1"),
        ({"page_size": 0, "most": 100}, "page_size must be between 1 and 100"),
        ({"page_size": 101, "most": 100}, "page_size must be between 1 and 100"),
        # The offset is checked first.
        ({"offset": -1, "page_size": 0, "most": 100}, "offset must be >= 0"),
    ],
)
def test_check_paging_refuses(arguments, message):
    with pytest.raises(InvalidArgument) as caught:
        check_paging(**arguments)
    assert str(caught.value) == message


@pytest.mark.parametrize(
    "arguments",
    [
        {"page_size": 1},
        {"offset": 0, "page_size": 100, "most": 100},
        {"offset": 40, "page_size": 1000},
    ],
)
def test_check_paging_accepts(arguments):
    assert check_paging(**arguments) is None


@pytest.mark.parametrize(
    "tool",
    [
        "list_work_packages",
        "search_work_packages",
        "list_sprints",
        "list_sprint_work_packages",
        "list_backlog_work_packages",
    ],
)
def test_max_page_size_is_what_the_list_tools_publish(tool):
    """The tools that check page_size against MAX_PAGE_SIZE publish it as
    their schema's maximum."""
    tools = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    (published,) = (t for t in tools if t["name"] == tool)
    page_size = published["inputSchema"]["properties"]["page_size"]
    assert (page_size["minimum"], page_size["maximum"]) == (1, MAX_PAGE_SIZE)


async def test_footer():
    """A window's footer counts items, not pages: their positions, and the
    item offset of the next window."""

    async def footer(offset, page_size=20, noun=""):
        result = await fetch_window(_pager(), offset=offset, page_size=page_size)
        return pagination_footer(page_of_window(result, offset), noun)

    head = "\n📄 **Pagination**: "
    assert await footer(0, 45) == f"{head}Showing 1-45 of 45 total: the whole list\n"
    assert await footer(0) == (
        f"{head}Showing 1-20 of 45 total\n   Use `offset=20` to see the next page\n"
    )
    assert await footer(40) == f"{head}Showing 41-45 of 45 total\n"
    assert await footer(100) == f"{head}offset 100 is past the end (45 total)\n"
    assert "of 45 news entries total" in await footer(0, noun="news entries")


# --- the tools pass page numbers to the client --------------------------------


class _WpClient:
    def __init__(self):
        self.offsets = []

    async def get_statuses(self):
        return hal.statuses_collection()

    async def get_work_packages(
        self,
        project_id=None,
        filters=None,
        offset=None,
        page_size=None,
        sort_by=None,
        scope="projects",
    ):
        self.offsets.append(offset)
        start = (offset - 1) * page_size
        return {
            "total": 45,
            "_embedded": {
                "elements": [
                    hal.listed_work_package(i, f"WP {i}")
                    for i in range(start + 1, min(start + page_size, 45) + 1)
                ]
            },
        }

    async def list_work_package_children(self, parent_id, offset=None, page_size=None):
        return await self.get_work_packages(offset=offset, page_size=page_size)

    async def get_news(self, filters=None, sort_by=None, offset=None, page_size=None):
        self.offsets.append(offset)
        return {
            "total": 45,
            "_embedded": {
                "elements": [{"id": 1, "title": "N", "_links": {}, "_embedded": {}}]
            },
        }

    async def get_sprints(self, project_id=None, offset=None, page_size=None):
        self.offsets.append(offset)
        return {
            "total": 45,
            "_embedded": {"elements": [hal.sprint(1, "S")]},
        }


async def test_list_work_packages_second_page(tool_text):
    fake = _WpClient()

    result = await tool_text("list_work_packages", fake, offset=20, page_size=20)

    assert fake.offsets == [2]  # page 2, not page 20
    assert "Showing 21-40 of 45 work packages total" in result
    assert "`offset=40`" in result


async def test_search_and_children_and_news_and_sprints_use_page_numbers(tool_text):
    fake = _WpClient()

    await tool_text("search_work_packages", fake, query="x", offset=40, page_size=20)
    await tool_text(
        "list_work_package_children", fake, work_package_id=1, offset=20, page_size=20
    )
    await tool_text("list_news", fake, offset=40, page_size=20)
    await tool_text("list_sprints", fake, offset=20, page_size=20)

    assert fake.offsets == [3, 2, 3, 2]


# --- fetch_matching_window: paging over a client-side condition (#173) -------

EVEN = [{"id": i, "even": i % 2 == 0} for i in range(1, 46)]  # 22 even ids


def _is_even(item):
    return item["even"]


async def test_matching_window_pages_over_matching_items_only():
    calls = []
    window = await fetch_matching_window(
        _pager(EVEN, calls), _is_even, offset=5, page_size=4, scan_page_size=10
    )
    assert [e["id"] for e in window.elements] == [12, 14, 16, 18]
    # Reading stops once the window and one more match are in: 10 even ids
    # among 1-20, a lower bound of the 22.
    assert window.total == 10 and not window.complete and not window.capped
    assert (window.scanned, window.server_total) == (20, 45)
    assert calls == [(1, 10), (2, 10)]


async def test_matching_window_counts_all_when_the_window_is_not_full():
    calls = []
    window = await fetch_matching_window(
        _pager(EVEN, calls), _is_even, offset=15, page_size=10, scan_page_size=10
    )
    assert [e["id"] for e in window.elements] == list(range(32, 45, 2))
    assert window.total == 22 and window.complete
    # Every page read once, in order, and nothing past the end.
    assert calls == [(1, 10), (2, 10), (3, 10), (4, 10), (5, 10)]


async def test_matching_window_reads_small_pages_by_default():
    calls = []
    many = [{"id": i, "even": True} for i in range(1, 2001)]
    window = await fetch_matching_window(_pager(many, calls), _is_even, 0, 20)
    assert calls == [(1, 200)]  # one page, not the whole list
    assert len(window.elements) == 20 and window.total == 200


async def test_matching_window_past_the_end_is_empty():
    window = await fetch_matching_window(_pager(EVEN), _is_even, 30, 10)
    assert window.elements == [] and window.total == 22


async def test_matching_window_stops_at_the_cap_and_says_so():
    calls = []
    window = await fetch_matching_window(
        _pager(EVEN, calls),
        _is_even,
        offset=0,
        page_size=100,
        scan_page_size=10,
        max_scanned=25,
    )
    assert window.scanned == 25 and window.server_total == 45
    assert not window.complete and window.capped
    assert window.total == 12  # even ids among 1-25: a lower bound
    assert calls == [(1, 10), (2, 10), (3, 10)]


async def test_matching_window_follows_a_smaller_server_page_size():
    """A server whose maximum page size is below the request returns fewer
    items per page; the next page number continues where it stopped."""

    async def clamped(page, size):
        size = min(size, 7)
        start = (page - 1) * size
        return {"total": 45, "_embedded": {"elements": EVEN[start : start + size]}}

    window = await fetch_matching_window(clamped, _is_even, 0, 100)
    assert window.total == 22 and window.complete


async def test_matching_window_stops_when_the_server_ignores_the_page():
    calls = []

    async def same_page(page, size):
        calls.append(page)
        return {"total": 45, "_embedded": {"elements": EVEN[:10]}}

    window = await fetch_matching_window(same_page, _is_even, 0, 100, 10)
    assert calls == [1, 2]  # page 2 brought nothing new
    assert window.total == 5 and not window.complete


async def test_matching_window_without_total_or_elements():
    async def empty(page, size):
        return {}

    window = await fetch_matching_window(empty, _is_even, 0, 10)
    assert (window.elements, window.total, window.complete) == ([], 0, True)


@pytest.mark.parametrize("offset, size", [(-1, 10), (0, 0)])
async def test_matching_window_invalid_arguments_raise(offset, size):
    with pytest.raises(InvalidArgument):
        await fetch_matching_window(_pager(), _is_even, offset, size)
