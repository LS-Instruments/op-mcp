"""News round-trip against a real OpenProject (replaces the old root script
test_news_integration.py, which only checked imports; issue #3).

Over MCP, so the SDK client validates each result against the tool's listed
output schema (ADR 0002): a response that doesn't map into it fails here.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_news.py -v
"""

import pytest

import openproject_mcp.server as server

pytestmark = pytest.mark.integration


async def test_news_create_read_update_delete(openproject_target, mcp_session):
    async with mcp_session(server.get_client()) as client:

        async def call(name, **arguments):
            result = await client.call_tool(name, arguments)
            return result.content[0].text, result.structured_content

        text, created = await call(
            "create_news",
            project_id=openproject_target.project_id,
            title="[news-it] Release 2.0",
            summary="Short summary",
            description="Body with **markdown**",
        )
        news_id = created["id"]
        assert f"📰 News Entry #{news_id}" in text, text
        project_id = openproject_target.project_id
        assert f"(ID: {project_id})" in text, text
        assert "## Summary\n\nShort summary\n" in text, text
        assert created["summary"] == "Short summary"
        assert created["description"] == "Body with **markdown**"
        assert created["project"]["id"] == openproject_target.project_id
        assert created["author"]["name"]
        assert created["created_at"]
        try:
            text, detail = await call("get_news", news_id=news_id)
            assert "[news-it] Release 2.0" in text, text
            # No link to OpenProject: the 1.x text printed API paths (#367).
            assert "/api/v3" not in text, text
            assert detail == created

            text, listed = await call(
                "list_news", project_id=openproject_target.project_id
            )
            assert "[news-it] Release 2.0" in text, text
            (item,) = [i for i in listed["items"] if i["id"] == news_id]
            assert item == {k: v for k, v in created.items() if k != "description"}

            text, updated = await call(
                "update_news", news_id=news_id, title="[news-it] Release 2.0.1"
            )
            assert "❌" not in text, text
            assert updated["title"] == "[news-it] Release 2.0.1"
            text, _ = await call("get_news", news_id=news_id)
            assert "[news-it] Release 2.0.1" in text
        finally:
            text, deleted = await call("delete_news", news_id=news_id)
            assert "❌" not in text, text
            assert deleted == {"id": news_id}
