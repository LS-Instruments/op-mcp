"""News management tools for OpenProject."""

from collections.abc import Mapping
from typing import Annotated, cast

from pydantic import Field

from openproject_mcp.api.types import Collection, News
from openproject_mcp.deps import get_client
from openproject_mcp.mapping import news as news_mapping
from openproject_mcp.params import ADDITIVE, DESTRUCTIVE, READ_ONLY
from openproject_mcp.registry import Area
from openproject_mcp.results.news import (
    CreatedNews,
    DeletedNews,
    NewsEntry,
    NewsList,
    UpdatedNews,
)
from openproject_mcp.services import news as news_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import (
    after_write,
    invalid_input,
    tool_error,
)
from openproject_mcp.utils.paging import fetch_window

AREA = Area("news", "News")


@AREA.tool(annotations=READ_ONLY)
async def list_news(
    project_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Only this project's news (project ID). Omit for the "
            "news of all projects.",
        ),
    ] = None,
    sort_by_created: Annotated[
        bool,
        Field(
            description="Newest first (true, the default); false uses "
            "OpenProject's default order"
        ),
    ] = True,
    offset: Annotated[
        int,
        Field(
            ge=0,
            description="0-based index of the first entry to show; the "
            "result's page.next_offset (the footer, in the text) gives the "
            "offset of the next page",
        ),
    ] = 0,
    page_size: Annotated[
        int, Field(ge=1, description="Number of entries to show")
    ] = 20,
) -> NewsList:
    """List news entries (project announcements), a page at a time."""
    try:
        client = get_client()

        filters = encode(news_queries.list_filters(project_id))
        sort_by = news_queries.NEWEST_FIRST if sort_by_created else None

        # Fetch news
        result = await fetch_window(
            lambda page, size: client.get_news(
                filters=filters, sort_by=sort_by, offset=page, page_size=size
            ),
            offset,
            page_size,
        )

        # fetch_window keeps the collection's shape: a window of news entries.
        return news_mapping.news_list(cast(Collection[News], result), offset)

    except Exception as e:
        raise tool_error(e, f"Failed to list news: {str(e)}") from e


@AREA.tool(annotations=ADDITIVE)
async def create_news(
    project_id: Annotated[
        int, Field(description="ID of the project to publish the news in", gt=0)
    ],
    title: Annotated[
        str, Field(description="News headline", min_length=1, max_length=255)
    ],
    summary: Annotated[
        str,
        Field(description="Short summary shown in news lists", min_length=1),
    ],
    description: Annotated[str, Field(description="Main content (Markdown)")],
) -> CreatedNews:
    """Publish a news entry (an announcement) in a project.

    News entries are visible to everyone who can view the project's news:
    its members and, in a public project, non-members (and anonymous users if
    the instance allows them). Needs the "Manage news" permission.

    Example:
        {
            "project_id": 1,
            "title": "Release 2.0 shipped",
            "summary": "Version 2.0 is available",
            "description": "## Highlights\\n\\n- Faster search\\n- New reports"
        }
    """
    try:
        client = get_client()

        # Prepare data for API
        data = {
            "project": project_id,
            "title": title,
            "summary": summary,
            "description": description,
        }

        # Create news
        news = await client.create_news(data)

    except Exception as e:
        raise tool_error(e, f"Failed to create news: {str(e)}") from e

    # Outside the try above: the OpError raised here keeps the mapping error
    # as its cause, rather than becoming its own.
    try:
        return news_mapping.created_news(news, summary_given=summary)
    except Exception as e:
        # OpenProject created it: say so, so that a retry doesn't publish it
        # twice. The answer may not even be a JSON object, and its ID may not
        # be a number (bool is an int in Python).
        news_id = news.get("id") if isinstance(news, Mapping) else None
        if isinstance(news_id, int) and not isinstance(news_id, bool):
            raise after_write(
                e, f"created news entry #{news_id}", "Check it with get_news"
            ) from e
        raise after_write(
            e,
            f"created a news entry in project #{project_id}",
            f"Look for it with list_news (project_id={project_id})",
        ) from e


@AREA.tool(annotations=READ_ONLY)
async def get_news(
    news_id: Annotated[int, Field(gt=0, description="News ID (see list_news)")],
) -> NewsEntry:
    """Get a news entry with its full content."""
    try:
        client = get_client()

        # Fetch news entry
        news = await client.get_news_item(news_id)

        return news_mapping.news_entry(news)

    except Exception as e:
        raise tool_error(e, f"Failed to get news entry: {str(e)}") from e


@AREA.tool(annotations=None)
async def update_news(
    news_id: Annotated[
        int, Field(description="ID of the news entry to update (see list_news)", gt=0)
    ],
    title: Annotated[
        str | None, Field(description="New headline", min_length=1, max_length=255)
    ] = None,
    summary: Annotated[
        str | None, Field(description="New summary", min_length=1)
    ] = None,
    description: Annotated[
        str | None,
        Field(description="New content (Markdown); replaces the current one"),
    ] = None,
) -> UpdatedNews:
    """Update a news entry. Omitted parameters stay unchanged; at least one
    is needed.

    Needs the "Manage news" permission in the project.
    """
    try:
        client = get_client()

        # Build update data (only include provided fields)
        data = {}
        if title is not None:
            data["title"] = title
        if summary is not None:
            data["summary"] = summary
        if description is not None:
            data["description"] = description

        if not data:
            raise invalid_input(
                "No fields provided to update. Please provide at least one field (title, summary, or description)."
            )

        # Update news
        news = await client.update_news(news_id, data)

    except Exception as e:
        raise tool_error(e, f"Failed to update news: {str(e)}") from e

    try:
        return news_mapping.updated_news(news, summary_changed=summary is not None)
    except Exception as e:
        raise after_write(
            e, f"updated news entry #{news_id}", "Check it with get_news"
        ) from e


@AREA.tool(annotations=DESTRUCTIVE)
async def delete_news(
    news_id: Annotated[
        int, Field(gt=0, description="ID of the news entry to delete (see list_news)")
    ],
) -> DeletedNews:
    """Delete a news entry permanently. This cannot be undone.

    Needs the "Manage news" permission in the project.
    """
    try:
        client = get_client()

        # Delete news
        await client.delete_news(news_id)

        return DeletedNews(id=news_id)

    except Exception as e:
        raise tool_error(e, f"Failed to delete news: {str(e)}") from e
