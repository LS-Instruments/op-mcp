"""News entries (``api.types.News``) as the news tools' results."""

from datetime import datetime
from typing import Any

from openproject_mcp.api.types import Collection, News
from openproject_mcp.mapping.base import page_of_window, ref_of_link
from openproject_mcp.results.news import (
    CreatedNews,
    NewsEntry,
    NewsItem,
    NewsList,
    UpdatedNews,
)


def _timestamp(value: str | None) -> datetime | None:
    """An OpenProject timestamp ("2025-12-11T10:30:45.123Z"); None for none."""
    return datetime.fromisoformat(value) if value else None


def _item_fields(news: News) -> dict[str, Any]:
    """What every news result has: the fields of ``NewsItem``. OpenProject
    sends "" for an entry without a summary, which is null here."""
    links = news.get("_links") or {}
    return {
        "id": news["id"],
        "title": news["title"],
        "summary": news.get("summary") or None,
        "project": ref_of_link(links.get("project")),
        "author": ref_of_link(links.get("author")),
        "created_at": _timestamp(news.get("createdAt")),
    }


def _entry_fields(news: News) -> dict[str, Any]:
    """The fields of ``NewsEntry``: the item's and the content, null when
    empty."""
    description = (news.get("description") or {}).get("raw") or None
    return {**_item_fields(news), "description": description}


def news_item(news: News) -> NewsItem:
    """A news entry as list_news shows it."""
    return NewsItem(**_item_fields(news))


def news_entry(news: News) -> NewsEntry:
    """A news entry with its content, as get_news shows it."""
    return NewsEntry(**_entry_fields(news))


def news_list(result: Collection[News], offset: int) -> NewsList:
    """The window of news entries list_news fetched from ``offset`` on."""
    elements = (result.get("_embedded") or {}).get("elements") or []
    return NewsList(
        items=[news_item(news) for news in elements],
        page=page_of_window(result, offset),
        notices=[],
    )


def created_news(news: News) -> CreatedNews:
    """The entry create_news published, as OpenProject returned it."""
    return CreatedNews(**_entry_fields(news))


def updated_news(news: News, *, summary_changed: bool) -> UpdatedNews:
    """The entry update_news changed, as OpenProject returned it;
    ``summary_changed`` says whether the call set the summary."""
    return UpdatedNews(**_entry_fields(news), summary_changed=summary_changed)
