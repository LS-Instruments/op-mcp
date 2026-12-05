"""The shared pieces of the renderers (ADR 0002, part 2). Network-free.

Each area keeps its Markdown byte-identical when it moves to result models
(ADR 0002, part 6), so the paging text rendered from a ``Page`` must be the
text ``utils/paging.py`` writes today for the same list: these tests compare
the two over every paging form.
"""

import itertools

import pytest

from openproject_mcp import mapping
from openproject_mcp.presentation import (
    display_value,
    has_renderer,
    notices_block,
    pagination_footer,
    render,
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
