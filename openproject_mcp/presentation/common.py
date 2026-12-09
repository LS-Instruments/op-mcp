"""The pieces of text every renderer shares: how a list says where it is in the
whole list, the notices, and how values and times are spelled."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from openproject_mcp.results import Notice, Page


def yes_no(value: Any) -> str:
    """A boolean as the output shows it everywhere: "Yes" or "No" (#194)."""
    return "Yes" if value else "No"


def display_value(value: Any) -> str:
    """A plain API value as text; booleans as "Yes"/"No", not Python's True/False."""
    return yes_no(value) if isinstance(value, bool) else str(value)


def one_line(text: str) -> str:
    """A value as a list prints it: its lines joined with single spaces.

    Every run of whitespace (LF, CRLF, a lone CR, U+2028, tabs, spaces)
    becomes one space and the ends lose theirs, so a line break in a value
    (a name, a title, a subject, a description, a comment) can't start a
    line at the margin that reads as another entry (#419, #423). Whitespace only gives "". A detail prints
    the value as OpenProject sent it.
    """
    return " ".join(text.split())


# How much of a text a one-line value shows (#350).
DESCRIPTION_EXCERPT = 200


def excerpt(text: str, limit: int = DESCRIPTION_EXCERPT) -> str:
    """The text on one line (``one_line``), cut to ``limit`` characters, the
    last of them "…" when it was cut."""
    flat = one_line(text)
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def sent_time(value: datetime) -> str:
    """A timestamp in the form OpenProject sends it: Ruby's ``utc.iso8601(3)``,
    in UTC with milliseconds and "Z" ("2026-11-30T21:08:11.501Z").

    OpenProject 15-18 send every ``createdAt``/``updatedAt`` in that form, so
    the text printed from a result's ``datetime`` is the string OpenProject
    sent, byte for byte, and no hidden copy of it is needed (#277, Q2). A
    time with another offset is converted to UTC; a naive one (from a string
    without an offset, which OpenProject doesn't send) is read as UTC, never
    as the machine's local time. Microseconds are cut to milliseconds, as
    Ruby cuts them, not rounded.
    """
    if value.utcoffset() is None:  # naive: no tzinfo, or one without an offset
        value = value.replace(tzinfo=UTC)
    utc = value.astimezone(UTC).isoformat(timespec="milliseconds")
    return utc.removesuffix("+00:00") + "Z"


def pagination_footer(
    page: Page, noun: str = "", *, say_complete: bool = False, singular: str = ""
) -> str:
    """The footer of a paged list: where this window sits in the whole list
    and the offset of the next page.

    When the first page holds the whole list, the footer is empty, unless
    ``say_complete``: then it says that this is the whole list, so a client
    that reads only the text can tell "complete" from "may be more" (#368;
    ADR 0006, Q2: whether the list is complete is a fact). It says so only
    for an exact total and a page with items: an empty list read from offset
    0 is the renderer's to state ("No news entries found."), and a list
    without a total, or with a lower bound, prints nothing, as before. A page
    past the end always gets a footer, with the total when there is one.

    ``noun`` names the items ("news entries"). With ``say_complete``,
    ``singular`` names one ("news entry"), and the footer uses it wherever it
    gives a total of 1: "of 1 news entry total", "(1 news entry total)"
    (#418). Without ``say_complete`` it is ignored, and the text is the one
    ``utils.paging.pagination_footer`` writes for the same window
    (``tests/test_presentation.py``): an area's migration keeps its Markdown
    byte-identical (ADR 0006 Q7, as amended by ADR 0008), and its parity
    text pull request opts in, as news's did (#395).
    """
    total = page.total
    if say_complete and singular and total == 1:
        noun = singular
    whole = total is None or total <= page.count
    if page.offset == 0 and page.next_offset is None and whole:
        if not say_complete or total is None or not page.total_exact:
            return ""
        if page.count == 0:
            return ""
        label = f" {noun}" if noun else ""
        return (
            f"\n📄 **Pagination**: Showing 1-{page.count} of {total}{label} "
            "total: the whole list\n"
        )
    label = f" {noun}" if noun else ""
    if total is None:
        of = ""
    elif page.total_exact:
        of = f"{total}{label} total"
    else:
        of = f"at least {total}{label}"
    if page.count == 0:
        where = f" ({of})" if of else ""
        return f"\n📄 **Pagination**: offset {page.offset} is past the end{where}\n"
    shown = f"{page.offset + 1}-{page.offset + page.count}"
    text = f"\n📄 **Pagination**: Showing {shown}{f' of {of}' if of else ''}\n"
    if page.next_offset is not None:
        text += f"   Use `offset={page.next_offset}` to see the next page\n"
    return text


def truncation_warning(
    page: Page, noun: str, hint: str = "", *, singular: str = ""
) -> str:
    """The warning of a list the safety limit cut (``page.truncated``), else
    "". ``hint`` says how to narrow the list. ``singular`` names one item,
    used when the total, exact or a lower bound, is 1 ("of at least 1
    sprint"), as ``pagination_footer`` does (#418); without it, the text is
    the one it always was.

    For a list read whole (``mapping.page_of_fetch_all``), the text is the one
    ``utils.paging.truncation_warning`` writes for the same collection
    (``tests/test_presentation.py``). A total that is a lower bound
    (``total_exact`` false: list_work_packages' scan stopped at its limit)
    reads as one: "Showing 20 of at least 47 work packages" (#277 area 5,
    decision 4 (d)).
    """
    if not page.truncated:
        return ""
    if singular and page.total == 1:
        noun = singular
    total = page.total if page.total_exact else f"at least {page.total}"
    text = (
        f"⚠️ Showing {page.count} of {total} {noun}: the list was cut at "
        "the safety limit."
    )
    if hint:
        text += f" {hint}"
    return text + "\n\n"


def notices_block(notices: Sequence[Notice]) -> str:
    """The notices, each on a line of its own after a blank line, as the
    tools print a warning today: "\\n⚠️ <message>\\n"."""
    return "".join(f"\n⚠️ {notice.message}\n" for notice in notices)
