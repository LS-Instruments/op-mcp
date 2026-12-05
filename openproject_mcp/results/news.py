"""The results of the news tools (tools/news.py)."""

from datetime import datetime

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel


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
