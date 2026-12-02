"""Unit tests for the news tools (openproject_mcp/tools/news.py) and their formatters.

Network-free: each tool test swaps the module's ``get_client`` for a small fake
that records calls and returns OpenProject-shaped HAL data.
"""

import json

import pytest
from fastmcp.exceptions import ToolError
from pydantic import ValidationError
from tool_args import validate_args

from openproject_mcp.tools import news as news_module
from openproject_mcp.utils.formatting import format_news_detail, format_news_list


def _news(news_id=1, title="Test News", summary="Summary", **extra):
    return {
        "id": news_id,
        "title": title,
        "summary": summary,
        "createdAt": "2025-12-11T10:30:45.123Z",
        "_links": {
            "self": {"href": f"/api/v3/news/{news_id}"},
            "project": {"href": "/api/v3/projects/1", "title": "My Project"},
            "author": {"href": "/api/v3/users/2", "title": "Jane Smith"},
        },
        **extra,
    }


class _FakeClient:
    def __init__(self, elements=(), error=None):
        self.elements = list(elements)
        self.error = error
        self.calls = []

    def _record(self, name, *args, **kwargs):
        self.calls.append((name, args, kwargs))
        if self.error:
            raise self.error

    async def get_news(self, **kwargs):
        self._record("get_news", **kwargs)
        return {
            "_embedded": {"elements": self.elements},
            "total": len(self.elements),
            "count": len(self.elements),
        }

    async def get_news_item(self, news_id):
        self._record("get_news_item", news_id)
        return _news(news_id, "Detailed News", description={"raw": "Full content"})

    async def create_news(self, data):
        self._record("create_news", data)
        return {"id": 10, "title": data["title"], "summary": data["summary"]}

    async def update_news(self, news_id, data):
        self._record("update_news", news_id, data)
        return {
            "id": news_id,
            "title": data.get("title", "Old Title"),
            "summary": data.get("summary", "Old summary"),
        }

    async def delete_news(self, news_id):
        self._record("delete_news", news_id)
        return True


@pytest.fixture
def use_client(monkeypatch):
    def install(client):
        monkeypatch.setattr(news_module, "get_client", lambda: client)
        return client

    return install


# ------------------------------------------------------------------
# Tool arguments (validated from the flat tool signatures, #36)
# ------------------------------------------------------------------

_VALID_CREATE = {
    "project_id": 1,
    "title": "Test News",
    "summary": "This is a test summary",
    "description": "# Test\n\nThis is a test description",
}


def test_create_input_accepts_valid_data():
    model = validate_args(news_module.create_news, **_VALID_CREATE)
    assert model.project_id == 1
    assert model.title == "Test News"
    assert model.description.startswith("# Test")


def test_create_input_accepts_max_length_title():
    long_title = {**_VALID_CREATE, "title": "A" * 255}
    assert len(validate_args(news_module.create_news, **long_title).title) == 255


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param(
            {"summary": None, "description": None}, id="missing-summary-and-description"
        ),
        pytest.param({"title": "A" * 256}, id="title-too-long"),
        pytest.param({"title": ""}, id="title-empty"),
        pytest.param({"summary": ""}, id="summary-empty"),
        pytest.param({"project_id": 0}, id="project-id-zero"),
        pytest.param({"project_id": -1}, id="project-id-negative"),
    ],
)
def test_create_input_rejects_invalid_data(overrides):
    data = {k: v for k, v in {**_VALID_CREATE, **overrides}.items() if v is not None}
    with pytest.raises(ValidationError):
        validate_args(news_module.create_news, **data)


def test_update_input_allows_partial_updates():
    model = validate_args(
        news_module.update_news, news_id=10, description="New description only"
    )
    assert model.news_id == 10
    assert model.title is None
    assert model.summary is None
    assert model.description == "New description only"


@pytest.mark.parametrize(
    "data",
    [
        pytest.param({"news_id": 0, "title": "x"}, id="news-id-zero"),
        pytest.param({"news_id": 5, "title": ""}, id="title-empty"),
        pytest.param({"news_id": 5, "title": "A" * 256}, id="title-too-long"),
        pytest.param({"news_id": 5, "summary": ""}, id="summary-empty"),
        pytest.param({"title": "x"}, id="missing-news-id"),
    ],
)
def test_update_input_rejects_invalid_data(data):
    with pytest.raises(ValidationError):
        validate_args(news_module.update_news, **data)


# ------------------------------------------------------------------
# Formatters
# ------------------------------------------------------------------


def test_format_news_list_empty():
    assert format_news_list([]) == "No news entries found."


def test_format_news_list_single_item():
    result = format_news_list([_news(1, "Test News Entry")])
    assert result.startswith("📰 News List (1 item):")
    assert "**1. Test News Entry**" in result
    assert "📁 Project: My Project" in result
    assert "👤 Author: Jane Smith" in result
    assert "📅 Created: 2025-12-11\n" in result
    assert "📝 Summary" in result


def test_format_news_list_multiple_items():
    result = format_news_list([_news(1, "News 1"), _news(2, "News 2")])
    assert result.startswith("📰 News List (2 items):")
    assert "**1. News 1**" in result
    assert "**2. News 2**" in result


def test_format_news_list_truncates_long_summary():
    result = format_news_list([_news(summary="A" * 200)])
    assert f"📝 {'A' * 150}...\n" in result
    assert "A" * 151 not in result


def test_format_news_list_defaults_for_missing_links():
    result = format_news_list([{"id": 3, "title": "Bare"}])
    assert "Project: Unknown Project" in result
    assert "Author: Unknown Author" in result
    assert "Created: Unknown" in result


def test_format_news_detail():
    item = _news(
        5,
        "Detailed News Entry",
        summary="Short summary here",
        description={"raw": "# Main Content\n\nThis is the full content"},
    )
    result = format_news_detail(item)
    assert result.startswith("📰 News Entry #5\n\n# Detailed News Entry\n\n")
    assert "**Project**: My Project\n" in result
    assert "**Author**: Jane Smith\n" in result
    assert "**Created**: 2025-12-11 10:30:45\n" in result
    assert "## Summary\n\nShort summary here\n" in result
    assert "## Description\n\n# Main Content\n\nThis is the full content\n" in result
    assert "- [View in OpenProject](/api/v3/news/5)" in result
    assert "- [Project](/api/v3/projects/1)" in result


def test_format_news_detail_accepts_plain_string_description():
    result = format_news_detail(_news(description="plain text body"))
    assert "## Description\n\nplain text body\n" in result


# ------------------------------------------------------------------
# Tools
# ------------------------------------------------------------------


async def test_list_news_formats_entries_and_builds_query(use_client):
    client = use_client(_FakeClient([_news(1, "Test News")]))

    result = await news_module.list_news.fn(project_id=1, page_size=10)

    assert result.startswith("📰 News List (1 item):")
    assert "Test News" in result
    ((name, _, kwargs),) = client.calls
    assert name == "get_news"
    assert json.loads(kwargs["filters"]) == [
        {"project_id": {"operator": "=", "values": ["1"]}}
    ]
    assert json.loads(kwargs["sort_by"]) == [["created_at", "desc"]]
    assert kwargs["page_size"] == 10


async def test_list_news_without_project_or_sort_sends_no_filters(use_client):
    client = use_client(_FakeClient([_news()]))

    await news_module.list_news.fn(sort_by_created=False)

    kwargs = client.calls[0][2]
    assert kwargs["filters"] is None
    assert kwargs["sort_by"] is None


async def test_list_news_empty(use_client):
    use_client(_FakeClient([]))
    assert await news_module.list_news.fn() == "✅ No news entries found."


async def test_list_news_offset_maps_to_page_number(use_client):
    client = use_client(_FakeClient([_news()]))

    await news_module.list_news.fn(offset=20, page_size=20)

    assert client.calls[0][2]["offset"] == 2


async def test_create_news_sends_fields_and_reports_id(use_client):
    client = use_client(_FakeClient())

    result = await news_module.create_news.fn(
        project_id=1, title="New News Entry", summary="Summary", description="Content"
    )

    assert result.startswith("✅ News entry created successfully!")
    assert "**ID**: 10" in result
    assert "**Title**: New News Entry" in result
    assert client.calls == [
        (
            "create_news",
            (
                {
                    "project": 1,
                    "title": "New News Entry",
                    "summary": "Summary",
                    "description": "Content",
                },
            ),
            {},
        )
    ]


async def test_get_news_returns_detail(use_client):
    client = use_client(_FakeClient())

    result = await news_module.get_news.fn(news_id=5)

    assert result.startswith("📰 News Entry #5")
    assert "# Detailed News" in result
    assert "Full content" in result
    assert client.calls == [("get_news_item", (5,), {})]


async def test_update_news_sends_only_provided_fields(use_client):
    client = use_client(_FakeClient())

    result = await news_module.update_news.fn(news_id=5, title="Updated Title")

    assert result.startswith("✅ News entry #5 updated successfully!")
    assert "**Title**: Updated Title" in result
    assert "**Summary**" not in result
    assert client.calls == [("update_news", (5, {"title": "Updated Title"}), {})]


async def test_update_news_shows_summary_when_updated(use_client):
    use_client(_FakeClient())

    result = await news_module.update_news.fn(news_id=5, summary="New summary")

    assert "**Summary**: New summary..." in result


async def test_update_news_without_fields_is_rejected_before_calling_api(use_client):
    client = use_client(_FakeClient())

    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await news_module.update_news.fn(news_id=5)

    assert str(caught.value).startswith("Invalid input: No fields provided to update.")
    assert client.calls == []


async def test_delete_news(use_client):
    client = use_client(_FakeClient())

    result = await news_module.delete_news.fn(news_id=5)

    assert result == "✅ News entry #5 has been permanently deleted."
    assert client.calls == [("delete_news", (5,), {})]


@pytest.mark.parametrize(
    "call, prefix",
    [
        pytest.param(
            lambda: news_module.list_news.fn(), "Failed to list news", id="list"
        ),
        pytest.param(
            lambda: news_module.get_news.fn(news_id=5),
            "Failed to get news entry",
            id="get",
        ),
        pytest.param(
            lambda: news_module.create_news.fn(**_VALID_CREATE),
            "Failed to create news",
            id="create",
        ),
        pytest.param(
            lambda: news_module.update_news.fn(news_id=5, title="t"),
            "Failed to update news",
            id="update",
        ),
        pytest.param(
            lambda: news_module.delete_news.fn(news_id=5),
            "Failed to delete news",
            id="delete",
        ),
    ],
)
async def test_api_errors_are_raised_as_tool_errors(use_client, call, prefix):
    # A generic exception is "something went wrong", so: Internal error.
    # NOTE (#139): the [delete] case fails. delete_news raises
    # failure(OPENPROJECT_ERROR, ...) for every exception instead of
    # tool_error(e, ...), so the category ignores what actually went wrong
    # (a bug becomes "OpenProject error", a 404 is not "Not found").
    use_client(_FakeClient(error=Exception("API Error")))

    with pytest.raises(ToolError, match=r"^Internal error: ") as caught:
        await call()

    assert str(caught.value) == f"Internal error: {prefix}: API Error"
