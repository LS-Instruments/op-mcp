"""Item-offset pagination on top of OpenProject's page-number pagination.

The tools expose ``offset`` as a 0-based item index ("start at the 41st work
package"), which is what callers expect. OpenProject API v3 collections take
``offset`` as a 1-based *page number* instead, so passing the tool's offset
through unchanged skipped whole pages: offset=20 with page_size=20 asked for
page 20, not items 21-40. ``fetch_window`` translates between the two.
"""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from openproject_mcp.arguments import InvalidArgument

FetchPage = Callable[[int, int], Awaitable[Mapping[str, Any]]]

# The largest page a list tool returns: its schema says so (le=100), and
# check_paging enforces it for a call that skips the schema.
MAX_PAGE_SIZE = 100


def check_paging(*, page_size: int, offset: int = 0, most: int | None = None) -> None:
    """Refuse an ``offset`` or a ``page_size`` the caller got wrong.

    The one place a list tool's paging arguments are checked (#429): it
    raises ``InvalidArgument``, so the tool's registration reports it like
    its other argument errors, "Invalid input: Failed to list ...: <why>".
    A tool calls it before its first request, with ``most`` when its page
    size has a maximum; ``fetch_window`` and ``fetch_matching_window`` call
    it too.

    Raises:
        InvalidArgument: if offset < 0, page_size < 1, or page_size > most
    """
    if offset < 0:
        raise InvalidArgument("offset must be >= 0")
    if most is not None and not 1 <= page_size <= most:
        raise InvalidArgument(f"page_size must be between 1 and {most}")
    if page_size < 1:
        raise InvalidArgument("page_size must be >= 1")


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
        InvalidArgument: if offset < 0 or page_size < 1 (the caller's
            values, passed on by the tool: "Invalid input"; check_paging)
    """
    check_paging(offset=offset, page_size=page_size)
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


@dataclass
class MatchingWindow:
    """A window of the items that passed a client-side test (fetch_matching_window)."""

    elements: list[Any]
    total: int  # matching items among those scanned
    scanned: int  # items the server returned and the test was applied to
    server_total: int  # items the server reported for the query
    capped: bool = False  # stopped at max_scanned before the window was full

    @property
    def complete(self) -> bool:
        """Whether every item of the query was scanned (total is exact)."""
        return self.scanned >= self.server_total


async def fetch_matching_window(
    fetch_page: FetchPage,
    keep: Callable[[Mapping[str, Any]], bool],
    offset: int,
    page_size: int,
    scan_page_size: int = 200,
    max_scanned: int = 2000,
) -> MatchingWindow:
    """The items [offset, offset + page_size) of those that pass ``keep``.

    For a condition the server can't filter on: reads the query's pages in
    the server's order and pages the matching ones here, so ``offset`` and
    ``total`` count matching items only. It stops reading once it has the
    window and one matching item past it (so the caller knows there is a
    next page), or at ``max_scanned`` items (``capped``). Either way,
    ``complete`` is then False and ``total`` is a lower bound. Every page
    is a full work package representation, so it reads no more than it needs.

    Args:
        fetch_page: As for fetch_window (1-based page number, page size)
        keep: The test an item must pass
        offset: 0-based index of the first matching item wanted
        page_size: Number of matching items wanted
        scan_page_size: Items requested per server page (the server may
            return fewer, at most its maximum page size)
        max_scanned: Safety cap on the items read

    Raises:
        InvalidArgument: as fetch_window
    """
    check_paging(offset=offset, page_size=page_size)
    matching: list[Any] = []
    seen: set[Any] = set()
    scanned = 0
    server_total: int | None = None
    page = 1
    while scanned < max_scanned:
        result = await fetch_page(page, scan_page_size)
        batch = (result.get("_embedded") or {}).get("elements") or []
        if server_total is None:
            server_total = int(result.get("total", len(batch)))
        new = [e for e in batch if e.get("id") is None or e.get("id") not in seen]
        if not new:  # past the end, or the server ignored the page number
            break
        new = new[: max_scanned - scanned]
        seen.update(e.get("id") for e in new)
        scanned += len(new)
        matching.extend(e for e in new if keep(e))
        if scanned >= server_total or len(matching) > offset + page_size:
            break
        page += 1
    server_total = max(server_total or 0, scanned)
    return MatchingWindow(
        elements=matching[offset : offset + page_size],
        total=len(matching),
        scanned=scanned,
        server_total=server_total,
        capped=scanned >= max_scanned
        and scanned < server_total
        and len(matching) <= offset + page_size,
    )


def pagination_footer(
    offset: int, shown: int, total: int, noun: str = "", at_least: bool = False
) -> str:
    """Footer telling the caller where this window sits and how to get the next one.

    Returns an empty string when the whole collection fits in this window.
    ``at_least``: ``total`` is a lower bound (not everything was counted).
    """
    if total <= shown and offset == 0:
        return ""
    label = f" {noun}" if noun else ""
    of = f"at least {total}{label}" if at_least else f"{total}{label} total"
    if shown == 0:
        return f"\n📄 **Pagination**: offset {offset} is past the end ({of})\n"
    text = f"\n📄 **Pagination**: Showing {offset + 1}-{offset + shown} of {of}\n"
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
