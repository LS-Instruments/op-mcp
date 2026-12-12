"""The Markdown of the news results (tools/news.py).

The text carries every fact the structured content carries (ADR 0006, #395):
the IDs of the entry, its project and its author, each labelled as an ID;
the summary OpenProject published, shortened only in a list, which says so,
and printed there on one line, so a line break in it can't start a line
that reads as another entry's (#419): in a list, whitespace is layout, and
the parity check compares a list's values with their whitespace collapsed,
while get_news and the confirmations print the summary exactly as sent and
are compared exactly (maintainers' decisions of 2026-12-06 on #419, which
also have a list print no line for a summary of whitespace only); a list
prints each title and author name on one line too (#423: OpenProject 15-18
keep a line break in both), while get_news's "# title" heading and the
confirmations' print the title as sent;
the creation time to the millisecond in a detail and to the day in a list;
and, in a list, where its page is in the whole list and how many entries
that holds, an empty page past the end included, and whether it is the
whole list. A detail prints the description as OpenProject sent it, as 1.x
did (maintainers' decision of 2026-12-06 on #367: a heading of its own that
clashes with the tool's "## Description" is accepted). The create and
update confirmations show the entry as get_news does.

No result links to OpenProject: get_news's "View in OpenProject" section,
which linked API paths, was dropped (the same decision; the IDs carry the
facts, and web links for every area are #414).

Some lines still print ADR 0004's hidden fields (``results/news.py``): the
project's and author's names are the links' titles, an undisclosed
project's included; and a list's date is createdAt's as sent. ADR 0006, Q8
keeps them until their line is rewritten.
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    list_value,
    notices_block,
    one_line,
    pagination_footer,
    sent_time,
    truncation_warning,
)
from openproject_mcp.results import Ref, SentLink
from openproject_mcp.results.news import (
    CreatedNews,
    DeletedNews,
    NewsEntry,
    NewsList,
    UpdatedNews,
)

# A list shows this much of each summary, on one line.
SUMMARY_PREVIEW = 150
NOUN = "news entries"
SINGULAR = "news entry"


def _name(link: SentLink | None, unknown: str) -> str:
    """The link's title, as the text named the project or author."""
    return link.title if link is not None and link.title is not None else unknown


def _reference(
    link: SentLink | None, ref: Ref | None, unknown: str, *, listed: bool = False
) -> str:
    """A project or author: its name, and its ID when the reference has one
    ("Platform (ID: 7302)"); ``listed``, the name as a list prints it
    (``list_value``: on one line, #423, quoted when it could read as list
    syntax, #463)."""
    name = _name(link, unknown)
    if listed:
        name = list_value(name)
    return f"{name} (ID: {ref.id})" if ref is not None and ref.id is not None else name


def _date(text: str | None) -> str:
    """createdAt's date, as a list shows it ("2025-12-11" of
    "2025-12-11T10:30:45.123Z"); "Unknown" without createdAt."""
    return "Unknown" if text is None else text.split("T")[0]


def _preview(summary: str) -> str:
    """A summary as a list shows it: its lines joined with single spaces, as
    the work-package excerpts are (tools/work_packages.py ``_excerpt``), then
    its first ``SUMMARY_PREVIEW`` characters and "..." if it is longer. A
    detail and the confirmations print it as OpenProject sent it."""
    flat = one_line(summary)
    return flat if len(flat) <= SUMMARY_PREVIEW else flat[:SUMMARY_PREVIEW] + "..."


def _entry(result: NewsEntry) -> str:
    """A news entry with its content, as get_news and the create and update
    confirmations show it."""
    project = _reference(result.project_link, result.project, "Unknown Project")
    author = _reference(result.author_link, result.author, "Unknown Author")
    created = sent_time(result.created_at) if result.created_at else "Unknown"
    text = f"📰 News Entry #{result.id}\n\n# {result.title}\n\n"
    text += f"**Project**: {project}\n"
    text += f"**Author**: {author}\n"
    text += f"**Created**: {created}\n\n"
    if result.summary:
        text += f"## Summary\n\n{result.summary}\n\n"
    if result.description:
        text += f"## Description\n\n{result.description}\n\n"
    return text


@render.register
def _(result: NewsList) -> str:
    footer = pagination_footer(result.page, NOUN, singular=SINGULAR)
    if not result.items:
        # An empty list, or an empty page of a longer one: the footer says
        # where the page is and how many entries the list holds in all.
        head = (
            "✅ No news entries on this page.\n"
            if footer
            else "✅ No news entries found."
        )
        return head + footer + notices_block(result.notices)
    count = len(result.items)
    text = f"📰 News List ({count} item{'s' if count != 1 else ''}):\n\n"
    text += truncation_warning(result.page, NOUN)
    for news in result.items:
        project = _reference(
            news.project_link, news.project, "Unknown Project", listed=True
        )
        author = _reference(
            news.author_link, news.author, "Unknown Author", listed=True
        )
        text += f"**{list_value(news.title)}** (ID: {news.id})\n"
        text += f"   📁 Project: {project}\n"
        text += f"   👤 Author: {author}\n"
        text += f"   📅 Created: {_date(news.created_at_text)}\n"
        if news.summary and (summary := _preview(news.summary)):
            text += f"   📝 {summary}\n"
        text += "\n"
    return text + footer + notices_block(result.notices)


@render.register
def _(result: NewsEntry) -> str:
    return _entry(result)


@render.register
def _(result: CreatedNews) -> str:
    return "✅ News entry created successfully!\n\n" + _entry(result)


@render.register
def _(result: UpdatedNews) -> str:
    return f"✅ News entry #{result.id} updated successfully!\n\n" + _entry(result)


@render.register
def _(result: DeletedNews) -> str:
    return f"✅ News entry #{result.id} has been permanently deleted."
