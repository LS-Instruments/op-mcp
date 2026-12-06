"""The results of the news tools (tools/news.py).

The hidden fields (``Field(exclude=True)``) hold what OpenProject sent that
the Markdown prints and the payload doesn't carry: the links' hrefs and
titles, the creation time as written and, for create_news, the summary the
call gave. They keep the text the one the tools wrote before they returned
result models, byte for byte (maintainer decision of 2026-12-06 on #277),
and are never in the payload or the schema.
"""

from datetime import datetime

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel, SentLink


class NewsItem(ResultModel):
    """A news entry as lists show it: without its content (see get_news)."""

    id: int = Field(description="News entry ID.")
    title: str = Field(description="Headline.")
    summary: str | None = Field(
        description="Short summary shown in news lists; null when it has none."
    )
    project: Ref | None = Field(
        description="The project it is published in; null if OpenProject sends none."
    )
    author: Ref | None = Field(
        description="Who published it; null if OpenProject sends none."
    )
    created_at: datetime | None = Field(
        description="When it was published; null if OpenProject sends no time."
    )
    self_link: SentLink | None = Field(
        exclude=True,
        description="The entry's self link as sent; null without one. Not sent.",
    )
    project_link: SentLink | None = Field(
        exclude=True,
        description="The project link as sent; null without one. Not sent.",
    )
    author_link: SentLink | None = Field(
        exclude=True,
        description="The author link as sent; null without one. Not sent.",
    )
    created_at_text: str | None = Field(
        exclude=True,
        description="createdAt as sent; null without one. Not sent.",
    )


class NewsEntry(NewsItem):
    """A news entry with its full content."""

    description: str | None = Field(
        description="Main content, as raw Markdown; null when it has none."
    )


class NewsList(ResultModel):
    """One page of news entries."""

    items: list[NewsItem] = Field(description="The news entries on this page.")
    page: Page = Field(description="Where this page sits in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class CreatedNews(NewsEntry):
    """The news entry create_news published."""

    summary_given: str = Field(
        exclude=True,
        description="The summary the call gave: the text shows its first 100 "
        "characters. Not sent.",
    )


class UpdatedNews(NewsEntry):
    """The news entry update_news changed, as it is now."""

    summary_changed: bool = Field(
        exclude=True,
        description="Whether the call changed the summary: the text shows it "
        "then. Not sent.",
    )


class DeletedNews(ResultModel):
    """The news entry delete_news deleted."""

    id: int = Field(description="ID of the deleted news entry.")
