"""Item-offset pagination on top of OpenProject's page-number pagination.

The tools expose ``offset`` as a 0-based item index ("start at the 41st work
package"), which is what callers expect. OpenProject API v3 collections take
``offset`` as a 1-based *page number* instead, so passing the tool's offset
through unchanged skipped whole pages: offset=20 with page_size=20 asked for
page 20, not items 21-40. ``fetch_window`` translates between the two.
"""

from collections.abc import Awaitable, Callable, Mapping
from typing import Any

FetchPage = Callable[[int, int], Awaitable[Mapping[str, Any]]]


async def fetch_window(
    fetch_page: FetchPage, offset: int, page_size: int
) -> dict[str, Any]:
    """Return the items [offset, offset + page_size) of a collection.

    Args:
        fetch_page: Called as fetch_page(page_number, page_size); returns an
            OpenProject collection response (``_embedded.elements``, ``total``).
            page_number is 1-based.
        offset: 0-based index of the first item wanted
        page_size: Number of items wanted

    Returns:
        The first page's response with ``_embedded.elements`` replaced by the
        requested window. ``total`` is the collection size from the API.
        At most two pages are fetched (when offset is not a multiple of
        page_size, the window spans two pages).

    Raises:
        ValueError: if offset < 0 or page_size < 1
    """
    if offset < 0:
        raise ValueError("offset must be >= 0")
    if page_size < 1:
        raise ValueError("page_size must be >= 1")
    page_index, skip = divmod(offset, page_size)
    first = dict(await fetch_page(page_index + 1, page_size))
    embedded = dict(first.get("_embedded") or {})
    first["_embedded"] = embedded
    elements = list(embedded.get("elements") or [])[skip:]

    total = first.get("total")
    more_after_first = total is None or total > (page_index + 1) * page_size
    if skip and len(elements) < page_size and more_after_first:
        second = await fetch_page(page_index + 2, page_size)
        extra = (second.get("_embedded") or {}).get("elements") or []
        elements += extra[: page_size - len(elements)]

    embedded["elements"] = elements[:page_size]
    return first


def pagination_footer(offset: int, shown: int, total: int, noun: str = "") -> str:
    """Footer telling the caller where this window sits and how to get the next one.

    Returns an empty string when the whole collection fits in this window.
    """
    if total <= shown and offset == 0:
        return ""
    label = f" {noun}" if noun else ""
    if shown == 0:
        return f"\n📄 **Pagination**: offset {offset} is past the end ({total}{label} total)\n"
    text = f"\n📄 **Pagination**: Showing {offset + 1}-{offset + shown} of {total}{label} total\n"
    if offset + shown < total:
        text += f"   Use `offset={offset + shown}` to see the next page\n"
    return text


def truncation_warning(result: Mapping[str, Any], noun: str, hint: str = "") -> str:
    """Warning line when a fetch-all collection hit its safety cap, else "".

    ``result`` is a collection dict from a client method that follows
    pagination (``count`` fetched, ``total`` reported by the API).
    """
    elements = (result.get("_embedded") or {}).get("elements") or []
    count = result.get("count", len(elements))
    total = result.get("total", count)
    if total <= count:
        return ""
    text = f"⚠️ Showing {count} of {total} {noun}: the list was cut at the safety limit."
    if hint:
        text += f" {hint}"
    return text + "\n\n"
