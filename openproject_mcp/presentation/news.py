"""The Markdown of the news results (tools/news.py).

The text is the one the news tools wrote before they returned result models
(``utils.formatting.format_news_list`` and ``format_news_detail``, and the
tools' own lines), byte for byte for what OpenProject sends:
tests/test_news_tools.py and the contract tests compare the two. The
project's and author's names, the creation time and the links are printed
from the hidden fields (``results/news.py``), which hold them as OpenProject
sent them: a program's or portfolio's href (17+), a path prefix, an
undisclosed project and a time without milliseconds read as they did. Only
JSON OpenProject doesn't send, such as a null title, reads differently
(``test_where_the_text_still_differs``).
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import notices_block, pagination_footer
from openproject_mcp.results import SentLink
from openproject_mcp.results.news import (
    CreatedNews,
    DeletedNews,
    NewsEntry,
    NewsList,
    UpdatedNews,
)

# A list shows this much of each summary.
SUMMARY_PREVIEW = 150


def _name(link: SentLink | None, unknown: str) -> str:
    """The link's title, as the text named the project or author."""
    return link.title if link is not None and link.title is not None else unknown


def _created(text: str | None, *, with_time: bool) -> str:
    """createdAt as the text shows it: its date ("2025-12-11") and, with the
    time, its time of day up to a fraction ("10:30:45" of
    "2025-12-11T10:30:45.123Z", "10:30:45Z" of "2025-12-11T10:30:45Z").
    "Unknown" without createdAt; an empty one shows as it is."""
    if text is None:
        return "Unknown"
    if not text or text == "Unknown":
        return text
    date, *rest = text.split("T")
    if not with_time:
        return date
    return f"{date} {rest[0].split('.')[0] if rest else ''}"


@render.register
def _(result: NewsList) -> str:
    if not result.items:
        return "✅ No news entries found."
    count = len(result.items)
    text = f"📰 News List ({count} item{'s' if count != 1 else ''}):\n\n"
    for news in result.items:
        text += f"**{news.id}. {news.title}**\n"
        text += f"   📁 Project: {_name(news.project_link, 'Unknown Project')}\n"
        text += f"   👤 Author: {_name(news.author_link, 'Unknown Author')}\n"
        text += f"   📅 Created: {_created(news.created_at_text, with_time=False)}\n"
        if news.summary:
            summary = news.summary
            if len(summary) > SUMMARY_PREVIEW:
                summary = summary[:SUMMARY_PREVIEW] + "..."
            text += f"   📝 {summary}\n"
        text += "\n"
    return (
        text
        + pagination_footer(result.page, "news entries")
        + notices_block(result.notices)
    )


@render.register
def _(result: NewsEntry) -> str:
    text = f"📰 News Entry #{result.id}\n\n# {result.title}\n\n"
    text += f"**Project**: {_name(result.project_link, 'Unknown Project')}\n"
    text += f"**Author**: {_name(result.author_link, 'Unknown Author')}\n"
    text += f"**Created**: {_created(result.created_at_text, with_time=True)}\n\n"
    if result.summary:
        text += f"## Summary\n\n{result.summary}\n\n"
    if result.description:
        text += f"## Description\n\n{result.description}\n\n"
    text += "---\n**Links**:\n"
    if result.self_link is not None:
        text += f"- [View in OpenProject]({result.self_link.href})\n"
    if result.project_link is not None:
        text += f"- [Project]({result.project_link.href})\n"
    return text


@render.register
def _(result: CreatedNews) -> str:
    return (
        "✅ News entry created successfully!"
        f"\n\n**ID**: {result.id}"
        f"\n**Title**: {result.title}"
        f"\n**Summary**: {result.summary_given[:100]}..."
    )


@render.register
def _(result: UpdatedNews) -> str:
    text = f"✅ News entry #{result.id} updated successfully!"
    text += f"\n\n**Title**: {result.title}"
    if result.summary_changed:
        text += f"\n**Summary**: {(result.summary or '')[:100]}..."
    return text


@render.register
def _(result: DeletedNews) -> str:
    return f"✅ News entry #{result.id} has been permanently deleted."
