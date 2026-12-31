"""The pieces of text every renderer shares: how a list says where it is in the
whole list, the notices, and how values and times are spelled."""

import json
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
    line at the margin that reads as another entry (#419, #423; a work
    package's comment keeps its lines, ``marked_lines``). Whitespace only gives "". A detail prints
    the value as OpenProject sent it.
    """
    return " ".join(text.split())


def marked_lines(text: str) -> str:
    """A value of several lines inside a list, its line breaks kept: each of
    its lines on one of its own, indented and after ``| ``.

    For a text a tool takes back whole, where a joined line would lose its
    lists and code blocks (a work package's comment, #59). Every line carries
    the mark, so none can read as the list's own (#423), whatever character
    breaks it. The parity check reads such a block back (tests/parity.py).
    """
    return "".join(
        f"    | {line}\n" if line else "    |\n" for line in text.splitlines()
    )


# What makes a value on a list line read as list syntax: bold, a code span,
# or an ID's label (#463).
_LIST_SYNTAX = ("**", "`", "(ID:")


def list_value(text: str) -> str:
    """A name as a list prints it: on one line (``one_line``), and quoted as
    a JSON string (``json.dumps``) when it holds ``**``, a backtick or
    ``(ID:``, so its bounds are plain in the raw text (#463).

    The model reads a tool's raw text, not rendered Markdown. A version named
    ``1.0** (ID: 9) **2.0`` would print ``**1.0** (ID: 9) **2.0** (ID: 7)``,
    two versions to the eye; quoted, it prints ``**"1.0** (ID: 9) **2.0"**
    (ID: 7)``. Any other value prints as it is, so ordinary lists don't
    change. The parity check reads a quoted value back (tests/parity.py;
    maintainers' decision D6 on #463, under ADR 0006 Q4).

    A list value is the name, subject or title of an entry or of a
    reference that a line of a list prints next to its ID or other fields:
    an entry's own (a work package's subject; a project's, version's,
    sprint's, user's, role's, type's, category's, status's, priority's or
    time entry activity's name; a news entry's title), and a reference's
    name (a type, status, priority, assignee, a category's default assignee,
    parent, author, project, member or role; a
    relation's or a time entry's work package; the work packages a write's
    rescheduling report, a delete's report or update_version's report of
    the work packages a narrower sharing unlinked lists; a reference in a
    write's list of changes; an allowed value in
    get_work_package_allowed_values' Allowed line). A list result and a
    list inside a detail or a confirmation alike.

    Not a list value, and printed through ``one_line`` alone: free text
    that fills the rest of its own labelled line (a description, a summary,
    a time entry's comment, an activity's change text, a field's plain value in a
    write's list of changes), and a value OpenProject restricts so it
    can't hold these (an attachment's file name, a project's identifier,
    an enum such as a status key). A detail prints a value as OpenProject
    sent it.
    """
    flat = one_line(text)
    if any(syntax in flat for syntax in _LIST_SYNTAX):
        return json.dumps(flat, ensure_ascii=False)
    return flat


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


def pagination_footer(page: Page, noun: str = "", *, singular: str = "") -> str:
    """The footer of a paged list: where this window sits in the whole list
    and the offset of the next page.

    When the first page holds the whole list, the footer says so, so a
    client that reads only the text can tell "complete" from "may be more"
    (#368; ADR 0006, Q2: whether the list is complete is a fact). It says so
    only for an exact total and a page with items: an empty list read from
    offset 0 is the renderer's to state ("No news entries found."), and a
    list without a total, or with a lower bound, prints nothing. A page past
    the end always gets a footer, with the total when there is one.

    ``noun`` names the items ("news entries"), ``singular`` one of them
    ("news entry"): the footer uses it wherever it gives a total of 1, "of 1
    news entry total", "(1 news entry total)" (#418).
    """
    total = page.total
    if singular and total == 1:
        noun = singular
    whole = total is None or total <= page.count
    if page.offset == 0 and page.next_offset is None and whole:
        if total is None or not page.total_exact or page.count == 0:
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
    sprint"), as ``pagination_footer`` does (#418); without it, a total of 1
    takes ``noun``.

    For a list read whole (``mapping.page_of_fetch_all``), it gives the items
    read and the total OpenProject reported. A total that is a lower bound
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
