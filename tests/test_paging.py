"""Unit coverage for item-offset pagination over OpenProject page numbers.

OpenProject's ``offset`` is a 1-based page number; the tools' ``offset`` is a
0-based item index. Before the fix the tools passed it through unchanged, so
"next page" (offset=20, page_size=20) fetched page 20. Network-free.
"""

import pytest

from openproject_mcp.tools import hierarchy, news, sprints
from openproject_mcp.tools import work_packages as wp
from openproject_mcp.utils.paging import fetch_window, pagination_footer

ITEMS = [{"id": i} for i in range(1, 46)]  # 45 items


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
    with pytest.raises(ValueError):
        await fetch_window(_pager(), offset=offset, page_size=size)


def test_footer():
    assert pagination_footer(0, 45, 45) == ""
    first = pagination_footer(0, 20, 45)
    assert "Showing 1-20 of 45 total" in first and "`offset=20`" in first
    last = pagination_footer(40, 5, 45)
    assert "Showing 41-45 of 45 total" in last and "offset=" not in last
    assert "past the end" in pagination_footer(100, 0, 45)
    assert "45 news entries total" in pagination_footer(0, 20, 45, "news entries")


# --- the tools pass page numbers to the client --------------------------------


class _WpClient:
    def __init__(self):
        self.offsets = []

    async def get_work_packages(
        self, project_id=None, filters=None, offset=None, page_size=None, sort_by=None
    ):
        self.offsets.append(offset)
        start = (offset - 1) * page_size
        return {
            "total": 45,
            "_embedded": {
                "elements": [
                    {"id": i, "subject": f"WP {i}", "_embedded": {}, "_links": {}}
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
            "_embedded": {"elements": [{"id": 1, "name": "S", "_links": {}}]},
        }


async def test_list_work_packages_second_page(monkeypatch):
    fake = _WpClient()
    monkeypatch.setattr(wp, "get_client", lambda: fake)

    result = await wp.list_work_packages.fn(offset=20, page_size=20)

    assert fake.offsets == [2]  # page 2, not page 20
    assert "Showing 21-40 of 45 total" in result
    assert "`offset=40`" in result


async def test_search_and_children_and_news_and_sprints_use_page_numbers(monkeypatch):
    fake = _WpClient()
    for module in (wp, hierarchy, news, sprints):
        monkeypatch.setattr(module, "get_client", lambda: fake)

    await wp.search_work_packages.fn(query="x", offset=40, page_size=20)
    await hierarchy.list_work_package_children.fn(
        work_package_id=1, offset=20, page_size=20
    )
    await news.list_news.fn(offset=40, page_size=20)
    await sprints.list_sprints.fn(offset=20, page_size=20)

    assert fake.offsets == [3, 2, 3, 2]
