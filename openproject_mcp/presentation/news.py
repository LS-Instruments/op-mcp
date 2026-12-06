"""The Markdown of the news results (tools/news.py).

The text is the one the news tools wrote before they returned result models
(``utils.formatting.format_news_list`` and ``format_news_detail``, and the
tools' own lines): tests/test_news_tools.py compares the two. The detail's
links are rebuilt from IDs, because the result keeps no hrefs: for a news
entry in a program or portfolio (17+), or on an instance under a path prefix,
they differ from the hrefs the formatter printed but read the same resources.
"""

from datetime import datetime

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import notices_block, pagination_footer
from openproject_mcp.results import Ref
from openproject_mcp.results.news import (
    CreatedNews,
    DeletedNews,
    NewsEntry,
    NewsList,
    UpdatedNews,
)

# A list shows this much of each summary.
SUMMARY_PREVIEW = 150


def _name(ref: Ref | None, unknown: str) -> str:
    return ref.name if ref is not None and ref.name else unknown


def _date(at: datetime | None) -> str:
    return at.strftime("%Y-%m-%d") if at is not None else "Unknown"


def _time(at: datetime | None) -> str:
    return at.strftime("%Y-%m-%d %H:%M:%S") if at is not None else "Unknown"


@render.register
def _(result: NewsList) -> str:
    if not result.items:
        return "✅ No news entries found."
    count = len(result.items)
    text = f"📰 News List ({count} item{'s' if count != 1 else ''}):\n\n"
    for news in result.items:
        text += f"**{news.id}. {news.title}**\n"
        text += f"   📁 Project: {_name(news.project, 'Unknown Project')}\n"
        text += f"   👤 Author: {_name(news.author, 'Unknown Author')}\n"
        text += f"   📅 Created: {_date(news.created_at)}\n"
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
    text += f"**Project**: {_name(result.project, 'Unknown Project')}\n"
    text += f"**Author**: {_name(result.author, 'Unknown Author')}\n"
    text += f"**Created**: {_time(result.created_at)}\n\n"
    if result.summary:
        text += f"## Summary\n\n{result.summary}\n\n"
    if result.description:
        text += f"## Description\n\n{result.description}\n\n"
    text += "---\n**Links**:\n"
    text += f"- [View in OpenProject](/api/v3/news/{result.id})\n"
    if result.project is not None and result.project.id is not None:
        text += f"- [Project](/api/v3/projects/{result.project.id})\n"
    return text


@render.register
def _(result: CreatedNews) -> str:
    return (
        "✅ News entry created successfully!"
        f"\n\n**ID**: {result.id}"
        f"\n**Title**: {result.title}"
        f"\n**Summary**: {(result.summary or '')[:100]}..."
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
