"""News round-trip against a real OpenProject (replaces the old root script
test_news_integration.py, which only checked imports; issue #3).

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_news.py -v
"""

import re

import pytest

from src.tools.news import (
    CreateNewsInput,
    UpdateNewsInput,
    create_news,
    delete_news,
    get_news,
    list_news,
    update_news,
)

pytestmark = pytest.mark.integration


async def test_news_create_read_update_delete(openproject_target):
    created = await create_news.fn(
        input=CreateNewsInput(
            project_id=openproject_target.project_id,
            title="[news-it] Release 2.0",
            summary="Short summary",
            description="Body with **markdown**",
        )
    )
    match = re.search(r"\*\*ID\*\*: (\d+)", created)  # create_news prints "**ID**: <id>"
    assert match, created
    news_id = int(match.group(1))
    try:
        detail = await get_news.fn(news_id=news_id)
        assert "[news-it] Release 2.0" in detail, detail

        listed = await list_news.fn(project_id=openproject_target.project_id)
        assert "[news-it] Release 2.0" in listed, listed

        updated = await update_news.fn(
            input=UpdateNewsInput(news_id=news_id, title="[news-it] Release 2.0.1")
        )
        assert "❌" not in updated, updated
        assert "[news-it] Release 2.0.1" in await get_news.fn(news_id=news_id)
    finally:
        deleted = await delete_news.fn(news_id=news_id)
        assert "❌" not in deleted, deleted
