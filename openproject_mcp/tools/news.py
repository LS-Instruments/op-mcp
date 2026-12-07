"""News management tools for OpenProject."""

from typing import Annotated, cast

from pydantic import Field

from openproject_mcp.api.types import Collection, News
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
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
    require_created,
    require_updated,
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
            description="0-based index of the first entry to show; each "
            "answer gives the offset of the next page when there is one",
        ),
    ] = 0,
    page_size: Annotated[
        int, Field(ge=1, description="Number of entries to show")
    ] = 20,
    client: OpenProjectClient = CLIENT,
) -> NewsList:
    """List news entries (project announcements), a page at a time.

    Each answer says which entries of the whole list it holds and how many
    there are in all, and gives the offset of the next page when there is
    one; an answer that holds the whole list says so.
    """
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
    client: OpenProjectClient = CLIENT,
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
    # Prepare data for API
    data = {
        "project": project_id,
        "title": title,
        "summary": summary,
        "description": description,
    }

    # Create news
    news = await client.create_news(data)
    # An answer without the entry: it may be published all the same (#424).
    news_id = require_created(
        news,
        f"created a news entry in project #{project_id}",
        f"Look for it with list_news (project_id={project_id})",
    )

    # A failure of the request is the registry's to report; one reading its
    # answer is not: OpenProject has published the entry by then.
    try:
        return news_mapping.created_news(news)
    except Exception as e:
        # OpenProject created it: say so, so that a retry doesn't publish it
        # twice.
        raise after_write(
            e, f"created news entry #{news_id}", "Check it with get_news"
        ) from e


@AREA.tool(annotations=READ_ONLY, failing="get news entry")
async def get_news(
    news_id: Annotated[int, Field(gt=0, description="News ID (see list_news)")],
    client: OpenProjectClient = CLIENT,
) -> NewsEntry:
    """Get a news entry with its full content."""
    # Fetch news entry
    news = await client.get_news_item(news_id)

    return news_mapping.news_entry(news)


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
    client: OpenProjectClient = CLIENT,
) -> UpdatedNews:
    """Update a news entry. Omitted parameters stay unchanged; at least one
    is needed.

    Needs the "Manage news" permission in the project.
    """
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
    # An answer with no entry: the change may be made all the same (#431).
    require_updated(
        news,
        f"updated news entry #{news_id}",
        f"Check it with get_news (news_id={news_id})",
    )

    try:
        return news_mapping.updated_news(news)
    except Exception as e:
        raise after_write(
            e, f"updated news entry #{news_id}", "Check it with get_news"
        ) from e


@AREA.tool(annotations=DESTRUCTIVE)
async def delete_news(
    news_id: Annotated[
        int, Field(gt=0, description="ID of the news entry to delete (see list_news)")
    ],
    client: OpenProjectClient = CLIENT,
) -> DeletedNews:
    """Delete a news entry permanently. This cannot be undone.

    Needs the "Manage news" permission in the project.
    """
    # Delete news
    await client.delete_news(news_id)

    return DeletedNews(id=news_id)
