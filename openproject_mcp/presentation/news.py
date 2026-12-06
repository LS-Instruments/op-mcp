"""The Markdown of the news results (tools/news.py).

The text carries every fact the structured content carries (ADR 0006, #395):
the IDs of the entry, its project and its author, each labelled as an ID;
the summary OpenProject published, shortened only in a list, which says so;
the creation time to the millisecond in a detail and to the day in a list;
and, in a list, whether it holds the whole list. The create and update
confirmations show the entry as get_news does, without its links.

Some lines still print ADR 0004's hidden fields (``results/news.py``): the
project's and author's names are the links' titles, an undisclosed
project's included; a list's date is createdAt's as sent; and the detail's
links are the hrefs OpenProject sent. ADR 0006, Q8 keeps them until their
line is rewritten.
"""

import re

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    notices_block,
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

# A list shows this much of each summary.
SUMMARY_PREVIEW = 150
NOUN = "news entries"

# The level an entry's own headings start at: below the tool's "## Summary"
# and "## Description" (#367).
ENTRY_HEADING_LEVEL = 3
_ATX_HEADING = re.compile(r"^( {0,3})(#{1,6})(?=[ \t]|$)")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def _name(link: SentLink | None, unknown: str) -> str:
    """The link's title, as the text named the project or author."""
    return link.title if link is not None and link.title is not None else unknown


def _reference(link: SentLink | None, ref: Ref | None, unknown: str) -> str:
    """A project or author: its name, and its ID when the reference has one
    ("Platform (ID: 7302)")."""
    name = _name(link, unknown)
    return f"{name} (ID: {ref.id})" if ref is not None and ref.id is not None else name


def _date(text: str | None) -> str:
    """createdAt's date, as a list shows it ("2025-12-11" of
    "2025-12-11T10:30:45.123Z"); "Unknown" without createdAt."""
    return "Unknown" if text is None else text.split("T")[0]


def nested_headings(markdown: str, level: int = ENTRY_HEADING_LEVEL) -> str:
    """``markdown`` with its ATX headings ("# Title") moved down, so that the
    highest is at ``level`` and none reads as a section of the tool's own
    text (#367). Their order and the rest of the Markdown are kept; none
    goes past level 6. Markdown whose highest heading is at ``level`` or
    below is returned as it is. Lines in a fenced code block are not
    headings. Setext headings (a line underlined with "===") are left as
    they are: OpenProject's editor writes ATX headings."""
    lines = markdown.split("\n")
    fence = ""
    headings: list[tuple[int, re.Match[str]]] = []
    for index, line in enumerate(lines):
        if fence:
            closing = _FENCE.match(line)
            if (
                closing
                and closing[1][0] == fence[0]
                and len(closing[1]) >= len(fence)
                and not line.strip().strip(fence[0])
            ):
                fence = ""
        elif opening := _FENCE.match(line):
            fence = opening[1]
        elif heading := _ATX_HEADING.match(line):
            headings.append((index, heading))
    if not headings:
        return markdown
    shift = level - min(len(heading[2]) for _, heading in headings)
    if shift <= 0:
        return markdown
    for index, heading in headings:
        hashes = "#" * min(len(heading[2]) + shift, 6)
        lines[index] = heading[1] + hashes + lines[index][heading.end() :]
    return "\n".join(lines)


def _entry(result: NewsEntry, *, links: bool) -> str:
    """A news entry with its content, as get_news shows it; the create and
    update confirmations show it without its links."""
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
        text += f"## Description\n\n{nested_headings(result.description)}\n\n"
    if not links:
        return text
    text += "---\n**Links**:\n"
    if result.self_link is not None:
        text += f"- [View in OpenProject]({result.self_link.href})\n"
    if result.project_link is not None:
        text += f"- [Project]({result.project_link.href})\n"
    return text


@render.register
def _(result: NewsList) -> str:
    if not result.items:
        return "✅ No news entries found."
    count = len(result.items)
    text = f"📰 News List ({count} item{'s' if count != 1 else ''}):\n\n"
    text += truncation_warning(result.page, NOUN)
    for news in result.items:
        project = _reference(news.project_link, news.project, "Unknown Project")
        author = _reference(news.author_link, news.author, "Unknown Author")
        text += f"**{news.title}** (ID: {news.id})\n"
        text += f"   📁 Project: {project}\n"
        text += f"   👤 Author: {author}\n"
        text += f"   📅 Created: {_date(news.created_at_text)}\n"
        if news.summary:
            summary = news.summary
            if len(summary) > SUMMARY_PREVIEW:
                summary = summary[:SUMMARY_PREVIEW] + "..."
            text += f"   📝 {summary}\n"
        text += "\n"
    return (
        text
        + pagination_footer(result.page, NOUN, say_complete=True)
        + notices_block(result.notices)
    )


@render.register
def _(result: NewsEntry) -> str:
    return _entry(result, links=True)


@render.register
def _(result: CreatedNews) -> str:
    return "✅ News entry created successfully!\n\n" + _entry(result, links=False)


@render.register
def _(result: UpdatedNews) -> str:
    return f"✅ News entry #{result.id} updated successfully!\n\n" + _entry(
        result, links=False
    )


@render.register
def _(result: DeletedNews) -> str:
    return f"✅ News entry #{result.id} has been permanently deleted."
