"""News management tools for OpenProject."""

from typing import Annotated

from pydantic import Field

from openproject_mcp.server import get_client, mcp
from openproject_mcp.services import news as news_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import (
    invalid_input,
    tool_error,
)
from openproject_mcp.utils.formatting import (
    format_news_detail,
    format_news_list,
    format_success,
)
from openproject_mcp.utils.paging import fetch_window, pagination_footer

# ============================================================
# Pydantic Models for Input Validation
# ============================================================


# ============================================================
# News Tools
# ============================================================


@mcp.tool(output_schema=None)
async def list_news(
    project_id: int | None = None,
    sort_by_created: bool = True,
    offset: int = 0,
    page_size: int = 20,
) -> str:
    """List news entries with filtering and pagination.

    Args:
        project_id: Optional project ID to filter news by project
        sort_by_created: If True, sort by creation date descending (newest first)
        offset: 0-based index of the first entry (default: 0)
        page_size: Number of results per page (default: 20)

    Returns:
        Formatted list of news entries

    Example:
        To list news for project #1:
        {
            "project_id": 1,
            "page_size": 10
        }
    """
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

        # Extract news items
        news_items = result.get("_embedded", {}).get("elements", [])

        if not news_items:
            return format_success("No news entries found.")

        # Format and return
        formatted = format_news_list(news_items)
        total = result.get("total", len(news_items))
        formatted += pagination_footer(offset, len(news_items), total, "news entries")

        return formatted

    except Exception as e:
        raise tool_error(e, f"Failed to list news: {str(e)}") from e


@mcp.tool(output_schema=None)
async def create_news(
    project_id: Annotated[int, Field(description="Project ID", gt=0)],
    title: Annotated[
        str, Field(description="News headline", min_length=1, max_length=255)
    ],
    summary: Annotated[str, Field(description="Short summary", min_length=1)],
    description: Annotated[str, Field(description="Main content (supports Markdown)")],
) -> str:
    """Create a new news entry for a project.

    This tool creates a news announcement for a project. News entries are visible
    to all project members and can be used for important announcements, updates,
    or milestone notifications.

    Required permissions: Administrator or "Manage news" permission in the project

    Returns:
        Success message with created news details

    Example:
        {
            "project_id": 1,
            "title": "Weekly Report Published",
            "summary": "Week 50 report is now available",
            "description": "# Weekly Report\\n\\nThe weekly report for week 50 has been completed.\\n\\n**Highlights:**\\n- Feature X completed\\n- Bug fixes deployed"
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

        # Format response
        news_id = news.get("id")
        created_title = news.get("title")

        result = format_success("News entry created successfully!")
        result += f"\n\n**ID**: {news_id}"
        result += f"\n**Title**: {created_title}"
        result += f"\n**Summary**: {summary[:100]}..."

        return result

    except Exception as e:
        raise tool_error(e, f"Failed to create news: {str(e)}") from e


@mcp.tool(output_schema=None)
async def get_news(news_id: int) -> str:
    """Get detailed information about a specific news entry.

    Args:
        news_id: The news entry ID

    Returns:
        Detailed news entry information with full content

    Example:
        To get news entry #5:
        {
            "news_id": 5
        }
    """
    try:
        client = get_client()

        # Fetch news entry
        news = await client.get_news_item(news_id)

        # Format and return
        return format_news_detail(news)

    except Exception as e:
        raise tool_error(e, f"Failed to get news entry: {str(e)}") from e


@mcp.tool(output_schema=None)
async def update_news(
    news_id: Annotated[int, Field(description="News ID to update", gt=0)],
    title: Annotated[
        str | None, Field(description="New headline", min_length=1, max_length=255)
    ] = None,
    summary: Annotated[
        str | None, Field(description="New summary", min_length=1)
    ] = None,
    description: Annotated[
        str | None, Field(description="New content (supports Markdown)")
    ] = None,
) -> str:
    """Update an existing news entry.

    This tool allows you to modify the title, summary, or description of a news entry.
    You only need to provide the fields you want to update.

    Required permissions: Administrator or "Manage news" permission in the project

    Returns:
        Success message with updated news details

    Example:
        To update only the title and description:
        {
            "news_id": 5,
            "title": "Updated: Weekly Report Published",
            "description": "# Updated Weekly Report\\n\\nThe report has been updated with new information."
        }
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

        # Format response
        result = format_success(f"News entry #{news_id} updated successfully!")
        result += f"\n\n**Title**: {news.get('title')}"
        if summary:
            result += f"\n**Summary**: {news.get('summary', '')[:100]}..."

        return result

    except Exception as e:
        raise tool_error(e, f"Failed to update news: {str(e)}") from e


@mcp.tool(output_schema=None)
async def delete_news(news_id: int) -> str:
    """Delete a news entry permanently.

    WARNING: This action cannot be undone. The news entry will be permanently removed
    from the project.

    Required permissions: Administrator or "Manage news" permission in the project

    Args:
        news_id: ID of the news entry to delete

    Returns:
        Success or error message

    Example:
        To delete news entry #5:
        {
            "news_id": 5
        }
    """
    try:
        client = get_client()

        # Delete news
        await client.delete_news(news_id)

        return format_success(f"News entry #{news_id} has been permanently deleted.")

    except Exception as e:
        raise tool_error(e, f"Failed to delete news: {str(e)}") from e
