"""Unit tests for the news tools (openproject_mcp/tools/news.py), their result
models, mappers and renderers (ADR 0002, #319).

Network-free: each tool test calls the tool over MCP (the ``call_tool``
fixture, in the era the run selects) with a small fake OpenProject client that
records calls and returns OpenProject-shaped HAL data. The SDK client
validates every result against the tool's listed output schema.

Before they returned result models, the news tools wrote their Markdown with
``utils.formatting``'s ``format_news_list`` and ``format_news_detail`` and
lines of their own. The renderers write the same text, byte for byte
(``test_*_is_todays``, ``test_the_text_prints_what_openproject_sent``): the
models hide the hrefs, titles and time the text prints
(``Field(exclude=True)``, maintainer decision of 2026-12-06 on #277). Only
JSON that OpenProject doesn't send reads differently
(``test_where_the_text_still_differs``).
"""

import inspect
import json

import pytest
from pydantic import ValidationError
from tool_args import validate_args

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.mapping import news as news_mapping
from openproject_mcp.presentation import render
from openproject_mcp.results import Notice, Page, Ref, SentLink
from openproject_mcp.results.news import (
    CreatedNews,
    DeletedNews,
    NewsEntry,
    NewsItem,
    NewsList,
    UpdatedNews,
)
from openproject_mcp.tool_errors import OpError
from openproject_mcp.tools import news as news_module
from openproject_mcp.utils import paging
from openproject_mcp.utils.formatting import format_news_detail, format_news_list

UNDISCLOSED = "urn:openproject-org:api:v3:undisclosed"

# The payload of a news entry: the hidden fields add no key.
ENTRY_KEYS = {
    "id",
    "title",
    "summary",
    "project",
    "author",
    "created_at",
    "description",
}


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


def _without(key, **changes):
    """_news() without ``key``."""
    return {k: v for k, v in _news(**changes).items() if k != key}


def _links(**changes):
    """_news's links with some replaced, or removed (``None``)."""
    links = dict(_news()["_links"])
    for name, link in changes.items():
        if link is None:
            del links[name]
        else:
            links[name] = link
    return links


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
        start = (kwargs["offset"] - 1) * kwargs["page_size"]
        return {
            "_embedded": {
                "elements": self.elements[start : start + kwargs["page_size"]]
            },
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


def _text(result):
    """The one text block of a successful result."""
    assert not result.is_error, result.content
    (block,) = result.content
    return block.text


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


@pytest.mark.parametrize(
    "arguments", [{"project_id": 0}, {"offset": -1}, {"page_size": 0}]
)
def test_list_news_limits(arguments):
    with pytest.raises(ValidationError):
        validate_args(news_module.list_news, **arguments)


# ------------------------------------------------------------------
# Mappers
# ------------------------------------------------------------------


def test_a_news_entry_is_mapped_from_hal():
    entry = news_mapping.news_entry(
        _news(5, "Title", "Short", description={"format": "markdown", "raw": "# Body"})
    )
    assert entry.model_dump(mode="json") == {
        "id": 5,
        "title": "Title",
        "summary": "Short",
        "project": {"id": 1, "name": "My Project"},
        "author": {"id": 2, "name": "Jane Smith"},
        "created_at": "2025-12-11T10:30:45.123000Z",
        "description": "# Body",
    }


def test_absent_values_are_null():
    """OpenProject sends "" for no summary or content; a missing link or
    time is null too."""
    entry = news_mapping.news_entry(
        {
            "id": 3,
            "title": "Bare",
            "summary": "",
            "description": {"format": "markdown", "raw": "", "html": ""},
            "_links": {"author": {"href": None}},
        }
    )
    assert entry.model_dump() == {
        "id": 3,
        "title": "Bare",
        "summary": None,
        "project": None,
        "author": None,
        "created_at": None,
        "description": None,
    }


def test_an_undisclosed_link_is_a_ref_without_id():
    entry = news_mapping.news_item(
        _news(_links=_links(project={"href": UNDISCLOSED, "title": "Undisclosed"}))
    )
    assert entry.project == Ref(id=None, name=None)


def test_a_list_item_has_no_content():
    """A list publishes what lists show; get_news has the content."""
    assert "description" not in NewsItem.model_fields
    window = {"_embedded": {"elements": [_news(description={"raw": "x"})]}}
    (item,) = news_mapping.news_list(window, 0).items
    assert type(item) is NewsItem


def test_a_list_is_mapped_with_its_page():
    window = {"total": 45, "_embedded": {"elements": [_news(i) for i in (21, 22)]}}
    result = news_mapping.news_list(window, 20)
    assert [item.id for item in result.items] == [21, 22]
    assert result.page == Page(
        offset=20, count=2, total=45, total_exact=True, next_offset=22, truncated=False
    )
    assert result.notices == []


def test_what_the_text_prints_is_kept_hidden():
    """The links and createdAt as sent, for the renderer; not in the dump."""
    hal = _news(createdAt="2025-12-11T10:30:45Z")
    entry = news_mapping.news_entry(hal)
    assert entry.self_link == SentLink(href="/api/v3/news/1", title=None)
    assert entry.project_link == SentLink(href="/api/v3/projects/1", title="My Project")
    assert entry.author_link == SentLink(href="/api/v3/users/2", title="Jane Smith")
    assert entry.created_at_text == "2025-12-11T10:30:45Z"
    assert set(entry.model_dump()) == set(entry.model_dump(mode="json")) == ENTRY_KEYS
    bare = news_mapping.news_item({"id": 1, "title": "Bare"})
    assert (bare.self_link, bare.project_link, bare.author_link) == (None, None, None)
    assert bare.created_at_text is None


def test_the_given_summary_of_a_create_is_not_sent():
    created = news_mapping.created_news(_news(), summary_given="Given")
    assert created.summary_given == "Given"
    assert created.model_dump(mode="json")["summary"] == "Summary"
    assert set(created.model_dump(mode="json")) == ENTRY_KEYS


def test_the_summary_flag_of_an_update_is_not_sent():
    updated = news_mapping.updated_news(_news(), summary_changed=True)
    assert updated.summary_changed is True
    assert "summary_changed" not in updated.model_dump(mode="json")


# ------------------------------------------------------------------
# Renderers: today's text, from the result models
# ------------------------------------------------------------------

# OpenProject-shaped entries, and the corner cases the formatters handled.
ENTRIES = {
    "full": _news(5, description={"format": "markdown", "raw": "# Main\n\nBody"}),
    "no-description": _news(),
    "empty-description": _news(description={"format": "markdown", "raw": ""}),
    "empty-summary": _news(summary=""),
    "no-summary": _without("summary"),
    "long-summary": _news(summary="A" * 200),
    "150-summary": _news(summary="B" * 150),
    "151-summary": _news(summary="C" * 151),
    "no-time": _without("createdAt"),
    "offset-time": _news(createdAt="2025-12-11T23:59:59.999+01:00"),
    "untitled-links": _news(
        _links=_links(
            project={"href": "/api/v3/projects/1"},
            author={"href": "/api/v3/users/2"},
        )
    ),
    "no-author": _news(_links=_links(author=None)),
    "null-author": _news(_links=_links(author={"href": None})),
    "no-project": _news(_links=_links(project=None)),
    "markdown": _news(
        title="Ünïcödé 🚀",
        summary="Ça va — **oui**",
        description={"raw": "## H\n\n- a\n- b\n\n```py\nx = 1\n```\n"},
    ),
}


@pytest.mark.parametrize("hal", ENTRIES.values(), ids=ENTRIES.keys())
def test_the_detail_is_todays(hal):
    assert render(news_mapping.news_entry(hal)) == format_news_detail(hal)


def test_the_detail_shows_every_part():
    item = _news(
        5,
        "Detailed News Entry",
        summary="Short summary here",
        description={"raw": "# Main Content\n\nThis is the full content"},
    )
    assert render(news_mapping.news_entry(item)) == (
        "📰 News Entry #5\n\n# Detailed News Entry\n\n"
        "**Project**: My Project\n"
        "**Author**: Jane Smith\n"
        "**Created**: 2025-12-11 10:30:45\n\n"
        "## Summary\n\nShort summary here\n\n"
        "## Description\n\n# Main Content\n\nThis is the full content\n\n"
        "---\n**Links**:\n"
        "- [View in OpenProject](/api/v3/news/5)\n"
        "- [Project](/api/v3/projects/1)\n"
    )


# What the models used to lose, and the text printed (#319, #277).
AS_SENT = {
    "undisclosed-project": _news(
        _links=_links(project={"href": UNDISCLOSED, "title": "Hidden"})
    ),
    "null-project": _news(_links=_links(project={"href": None})),
    "no-self-link": _news(_links=_links(self=None)),
    "no-milliseconds": _news(createdAt="2025-12-11T10:30:45Z"),
    "offset-no-milliseconds": _news(createdAt="2025-12-11T10:30:45+01:00"),
    "empty-time": _news(createdAt=""),
    "empty-titles": _news(
        _links=_links(
            project={"href": "/api/v3/projects/1", "title": ""},
            author={"href": "/api/v3/users/2", "title": ""},
        )
    ),
    "in-a-program": _news(
        _links=_links(project={"href": "/api/v3/programs/1", "title": "My Program"})
    ),
    "in-a-portfolio": _news(
        _links=_links(project={"href": "/api/v3/portfolios/1", "title": "My Portfolio"})
    ),
    "under-a-path-prefix": _news(
        _links=_links(
            self={"href": "/op/api/v3/news/1"},
            project={"href": "/op/api/v3/projects/1", "title": "My Project"},
        )
    ),
}


@pytest.mark.parametrize("hal", AS_SENT.values(), ids=AS_SENT.keys())
def test_the_text_prints_what_openproject_sent(hal):
    """The detail's links are the hrefs OpenProject sent, whatever their path:
    from 17, a news entry in a program or portfolio links its workspace as
    ``/api/v3/programs/N`` or ``/api/v3/portfolios/N`` (checked on 17.9.8),
    and an instance served under a path prefix puts it before ``/api/v3``.
    The names are the links' titles, an undisclosed project's included, and
    the time is createdAt as sent. The payload is unchanged by any of it."""
    entry = news_mapping.news_entry(hal)
    assert render(entry) == format_news_detail(hal)
    window = {"total": 1, "_embedded": {"elements": [hal]}}
    assert render(news_mapping.news_list(window, 0)) == _todays_list(window, 0)
    assert set(entry.model_dump()) == ENTRY_KEYS


def test_a_workspace_link_is_a_ref_whatever_its_path():
    """The payload keeps the ID, not the href: the program of a news entry
    is ``Ref(id=1)`` like a project."""
    entry = news_mapping.news_entry(AS_SENT["in-a-program"])
    assert entry.project == Ref(id=1, name="My Program")
    assert entry.project_link.href == "/api/v3/programs/1"


@pytest.mark.parametrize(
    ("hal", "changes"),
    [
        pytest.param(
            _news(_links=_links(self={"title": "No href"})),
            [("(#)", "(None)")],
            id="link-without-href",
        ),
        pytest.param(
            _news(_links=_links(project={"href": "/api/v3/projects/1", "title": None})),
            [("**Project**: None\n", "**Project**: Unknown Project\n")],
            id="null-title",
        ),
        pytest.param(
            _news(createdAt=None),
            [("**Created**: None\n", "**Created**: Unknown\n")],
            id="null-time",
        ),
    ],
)
def test_where_the_text_still_differs(hal, changes):
    """JSON that OpenProject doesn't send: HAL links always have an href,
    titles are strings or absent, and every news entry has createdAt. A
    model has one null for "absent" and "null" (ADR 0002, part 5), while the
    formatter printed its default for an absent member and Python's ``None``
    for a null one; the renderer prints the default for both."""
    today = format_news_detail(hal)
    expected = today
    for old, new in changes:
        assert old in expected
        expected = expected.replace(old, new)
    assert render(news_mapping.news_entry(hal)) == expected != today


def _todays_list(window, offset):
    """What list_news wrote before #319, for a window fetched from ``offset``."""
    items = window["_embedded"]["elements"]
    if not items:
        return "✅ No news entries found."
    total = window.get("total", len(items))
    return format_news_list(items) + paging.pagination_footer(
        offset, len(items), total, "news entries"
    )


@pytest.mark.parametrize("hal", ENTRIES.values(), ids=ENTRIES.keys())
def test_a_list_of_one_is_todays(hal):
    window = {"total": 1, "_embedded": {"elements": [hal]}}
    assert render(news_mapping.news_list(window, 0)) == _todays_list(window, 0)


async def _window(items, offset, page_size):
    async def fetch_page(page, size):
        start = (page - 1) * size
        return {"total": len(items), "_embedded": {"elements": items[start:][:size]}}

    return await paging.fetch_window(fetch_page, offset, page_size)


@pytest.mark.parametrize(
    ("total", "offset", "page_size"),
    [
        (0, 0, 20),
        (0, 20, 20),
        (2, 0, 20),
        (45, 0, 20),
        (45, 20, 20),
        (45, 40, 20),
        (45, 3, 10),
        (45, 44, 1),
        (45, 45, 20),
        (45, 60, 20),
        (45, 0, 45),
    ],
)
async def test_a_page_of_news_is_todays(total, offset, page_size):
    """Empty lists, the paging footer and a page past the end."""
    entries = list(ENTRIES.values())
    items = [{**entries[i % len(entries)], "id": i + 1} for i in range(total)]
    window = await _window(items, offset, page_size)
    rendered = render(news_mapping.news_list(window, offset))
    assert rendered == _todays_list(window, offset)


def test_a_list_shows_every_part():
    window = {"total": 45, "_embedded": {"elements": [_news(21, "News 21")]}}
    assert render(news_mapping.news_list(window, 20)) == (
        "📰 News List (1 item):\n\n"
        "**21. News 21**\n"
        "   📁 Project: My Project\n"
        "   👤 Author: Jane Smith\n"
        "   📅 Created: 2025-12-11\n"
        "   📝 Summary\n\n"
        "\n📄 **Pagination**: Showing 21-21 of 45 news entries total\n"
        "   Use `offset=21` to see the next page\n"
    )


def test_a_list_renders_its_notices():
    """News has none today; a notice would follow the list."""
    result = news_mapping.news_list({"_embedded": {"elements": [_news()]}}, 0)
    notice = Notice(code="example", field=None, message="Note.")
    noticed = result.model_copy(update={"notices": [notice]})
    assert render(noticed) == render(result) + "\n⚠️ Note.\n"


# ------------------------------------------------------------------
# Tools, over MCP
# ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "model"),
    [
        ("list_news", NewsList),
        ("get_news", NewsEntry),
        ("create_news", CreatedNews),
        ("update_news", UpdatedNews),
        ("delete_news", DeletedNews),
    ],
)
def test_each_tool_returns_its_model(tool, model):
    fn = getattr(news_module, tool)
    assert inspect.signature(fn, eval_str=True).return_annotation is model


async def test_list_news_formats_entries_and_builds_query(call_tool):
    client = _FakeClient([_news(1, "Test News")])

    result = await call_tool("list_news", {"project_id": 1, "page_size": 10}, client)

    text = _text(result)
    assert text.startswith("📰 News List (1 item):")
    assert "Test News" in text
    assert result.structured_content == {
        "items": [
            {
                "id": 1,
                "title": "Test News",
                "summary": "Summary",
                "project": {"id": 1, "name": "My Project"},
                "author": {"id": 2, "name": "Jane Smith"},
                "created_at": "2025-12-11T10:30:45.123000Z",
            }
        ],
        "page": {
            "offset": 0,
            "count": 1,
            "total": 1,
            "total_exact": True,
            "next_offset": None,
            "truncated": False,
        },
        "notices": [],
    }
    ((name, _, kwargs),) = client.calls
    assert name == "get_news"
    assert json.loads(kwargs["filters"]) == [
        {"project_id": {"operator": "=", "values": ["1"]}}
    ]
    assert json.loads(kwargs["sort_by"]) == [["created_at", "desc"]]
    assert kwargs["page_size"] == 10


async def test_list_news_without_project_or_sort_sends_no_filters(call_tool):
    client = _FakeClient([_news()])

    await call_tool("list_news", {"sort_by_created": False}, client)

    kwargs = client.calls[0][2]
    assert kwargs["filters"] is None
    assert kwargs["sort_by"] is None


async def test_list_news_empty(call_tool):
    result = await call_tool("list_news", {}, _FakeClient([]))

    assert _text(result) == "✅ No news entries found."
    assert result.structured_content["items"] == []
    assert result.structured_content["page"]["count"] == 0


async def test_list_news_offset_maps_to_page_number(call_tool):
    client = _FakeClient([_news(i) for i in range(1, 46)])

    result = await call_tool("list_news", {"offset": 20, "page_size": 20}, client)

    assert client.calls[0][2]["offset"] == 2  # page 2, not entry 20
    assert _text(result).endswith(
        "\n📄 **Pagination**: Showing 21-40 of 45 news entries total\n"
        "   Use `offset=40` to see the next page\n"
    )
    assert result.structured_content["page"] == {
        "offset": 20,
        "count": 20,
        "total": 45,
        "total_exact": True,
        "next_offset": 40,
        "truncated": False,
    }


async def test_create_news_sends_fields_and_reports_id(call_tool):
    client = _FakeClient()

    result = await call_tool(
        "create_news",
        {
            "project_id": 1,
            "title": "New News Entry",
            "summary": "Summary",
            "description": "Content",
        },
        client,
    )

    assert _text(result) == (
        "✅ News entry created successfully!\n\n"
        "**ID**: 10\n**Title**: New News Entry\n**Summary**: Summary..."
    )
    assert result.structured_content == {
        "id": 10,
        "title": "New News Entry",
        "summary": "Summary",
        "project": None,
        "author": None,
        "created_at": None,
        "description": None,
    }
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


async def test_create_news_shows_the_first_100_characters_of_the_summary(call_tool):
    arguments = {**_VALID_CREATE, "summary": "S" * 120}

    result = await call_tool("create_news", arguments, _FakeClient())

    assert _text(result).endswith(f"\n**Summary**: {'S' * 100}...")
    assert result.structured_content["summary"] == "S" * 120


async def test_create_news_shows_the_summary_it_sent(call_tool):
    """As before #319: the summary given, even if OpenProject stores
    another."""

    class _Storing(_FakeClient):
        async def create_news(self, data):
            return {**await super().create_news(data), "summary": "Stored"}

    result = await call_tool("create_news", _VALID_CREATE, _Storing())

    assert _text(result).endswith(f"\n**Summary**: {_VALID_CREATE['summary']}...")
    assert result.structured_content["summary"] == "Stored"


async def test_get_news_returns_detail(call_tool):
    client = _FakeClient()

    result = await call_tool("get_news", {"news_id": 5}, client)

    text = _text(result)
    assert text == format_news_detail(
        _news(5, "Detailed News", description={"raw": "Full content"})
    )
    assert text.startswith("📰 News Entry #5")
    assert "# Detailed News" in text
    assert "Full content" in text
    assert result.structured_content["description"] == "Full content"
    assert result.structured_content["project"] == {"id": 1, "name": "My Project"}
    assert client.calls == [("get_news_item", (5,), {})]


async def test_update_news_sends_only_provided_fields(call_tool):
    client = _FakeClient()

    result = await call_tool("update_news", {"news_id": 5, "title": "Updated"}, client)

    assert (
        _text(result) == "✅ News entry #5 updated successfully!\n\n**Title**: Updated"
    )
    assert result.structured_content["title"] == "Updated"
    assert result.structured_content["summary"] == "Old summary"
    assert "summary_changed" not in result.structured_content
    assert client.calls == [("update_news", (5, {"title": "Updated"}), {})]


async def test_update_news_shows_summary_when_updated(call_tool):
    result = await call_tool(
        "update_news", {"news_id": 5, "summary": "New summary"}, _FakeClient()
    )

    assert _text(result) == (
        "✅ News entry #5 updated successfully!\n\n"
        "**Title**: Old Title\n**Summary**: New summary..."
    )


async def test_update_news_without_fields_is_rejected_before_calling_api(call_tool):
    client = _FakeClient()

    result = await call_tool("update_news", {"news_id": 5}, client)

    assert result.is_error
    assert result.content[0].text.startswith(
        "Invalid input: No fields provided to update."
    )
    assert client.calls == []


async def test_delete_news(call_tool):
    client = _FakeClient()

    result = await call_tool("delete_news", {"news_id": 5}, client)

    assert _text(result) == "✅ News entry #5 has been permanently deleted."
    assert result.structured_content == {"id": 5}
    assert client.calls == [("delete_news", (5,), {})]


class _Answering(_FakeClient):
    """Writes that OpenProject applies, answered with ``answer``."""

    def __init__(self, answer):
        super().__init__()
        self.answer = answer

    async def create_news(self, data):
        await super().create_news(data)
        return self.answer

    async def update_news(self, news_id, data):
        await super().update_news(news_id, data)
        return self.answer


@pytest.mark.parametrize(
    "name, arguments, answer, message",
    [
        pytest.param(
            "create_news",
            _VALID_CREATE,
            {"id": 12, "title": None},
            "OpenProject created news entry #12, but op-mcp couldn't read its "
            "answer (title: Input should be a valid string). Check it with "
            "get_news before retrying.",
            id="create",
        ),
        pytest.param(
            "create_news",
            _VALID_CREATE,
            {"title": "No ID"},
            "OpenProject created a news entry in project #1, but op-mcp "
            "couldn't read its answer (KeyError: 'id'). Look for it with "
            "list_news (project_id=1) before retrying.",
            id="create-without-id",
        ),
        pytest.param(
            "create_news",
            _VALID_CREATE,
            {"id": True, "title": None},
            "OpenProject created a news entry in project #1, but op-mcp "
            "couldn't read its answer (title: Input should be a valid string). "
            "Look for it with list_news (project_id=1) before retrying.",
            id="create-bool-id",
        ),
        pytest.param(
            "create_news",
            _VALID_CREATE,
            None,
            "OpenProject created a news entry in project #1, but op-mcp "
            "couldn't read its answer (AttributeError: 'NoneType' object has no "
            "attribute 'get'). Look for it with list_news (project_id=1) before "
            "retrying.",
            id="create-null",
        ),
        pytest.param(
            "create_news",
            _VALID_CREATE,
            [],
            "OpenProject created a news entry in project #1, but op-mcp "
            "couldn't read its answer (AttributeError: 'list' object has no "
            "attribute 'get'). Look for it with list_news (project_id=1) before "
            "retrying.",
            id="create-list",
        ),
        pytest.param(
            "update_news",
            {"news_id": 5, "title": "t"},
            {"id": 5},
            "OpenProject updated news entry #5, but op-mcp couldn't read its "
            "answer (KeyError: 'title'). Check it with get_news before retrying.",
            id="update",
        ),
        pytest.param(
            "update_news",
            {"news_id": 5, "title": "t"},
            _news(5, createdAt="yesterday"),
            "OpenProject updated news entry #5, but op-mcp couldn't read its "
            "answer (ValueError: Invalid isoformat string: 'yesterday'). Check "
            "it with get_news before retrying.",
            id="update-bad-time",
        ),
    ],
)
async def test_an_answer_that_cant_be_read_says_the_write_happened(
    call_tool, name, arguments, answer, message
):
    """OpenProject applied the write and answered 2xx, but op-mcp can't map
    the answer: an internal error, which says what was written and how to
    check it, so that a retry doesn't write it twice (#277, Q6)."""
    client = _Answering(answer)

    result = await call_tool(name, arguments, client)

    assert result.is_error
    assert result.structured_content is None
    assert result.content[0].text == f"Internal error: {message}"
    assert [call[0] for call in client.calls] == [name]


@pytest.mark.parametrize(
    "name, arguments, answer, cause",
    [
        pytest.param(
            "create_news", _VALID_CREATE, {"id": 12, "title": None}, ValidationError
        ),
        pytest.param("create_news", _VALID_CREATE, {"title": "No ID"}, KeyError),
        pytest.param("update_news", {"news_id": 5, "title": "t"}, {"id": 5}, KeyError),
    ],
)
async def test_an_answer_that_cant_be_read_keeps_the_mapping_error_as_cause(
    name, arguments, answer, cause
):
    """The error that says the write happened keeps the mapping error as its
    cause, so the traceback shows where the answer failed to map."""
    # Called directly: over MCP the result carries only the error's text, not
    # the OpError's __cause__.
    tool = getattr(news_module, name)

    with pytest.raises(OpError) as raised:
        await tool(**arguments, client=_Answering(answer))

    # after_write's error, not the registry's "Failed to ..." one, which
    # would have the mapping error as its cause too.
    assert str(raised.value).startswith("Internal error: OpenProject ")
    assert str(raised.value).endswith(" before retrying.")
    assert raised.value.__cause__ is not raised.value
    assert isinstance(raised.value.__cause__, cause)


@pytest.mark.parametrize(
    "name, arguments, prefix",
    [
        pytest.param(
            "create_news", _VALID_CREATE, "Failed to create news", id="create"
        ),
        pytest.param(
            "update_news",
            {"news_id": 5, "title": "t"},
            "Failed to update news",
            id="update",
        ),
    ],
)
async def test_a_write_openproject_refused_keeps_its_error(
    call_tool, name, arguments, prefix
):
    """A failed request wrote nothing: its category and text, as before."""
    refused = OpenProjectAPIError(422, "Title can't be blank.")

    result = await call_tool(name, arguments, _FakeClient(error=refused))

    assert result.is_error
    assert result.content[0].text == (f"Invalid input: {prefix}: Title can't be blank.")


@pytest.mark.parametrize(
    "name, arguments, prefix",
    [
        pytest.param("list_news", {}, "Failed to list news", id="list"),
        pytest.param("get_news", {"news_id": 5}, "Failed to get news entry", id="get"),
        pytest.param(
            "create_news", _VALID_CREATE, "Failed to create news", id="create"
        ),
        pytest.param(
            "update_news",
            {"news_id": 5, "title": "t"},
            "Failed to update news",
            id="update",
        ),
        pytest.param(
            "delete_news", {"news_id": 5}, "Failed to delete news", id="delete"
        ),
    ],
)
async def test_api_errors_are_raised_as_tool_errors(call_tool, name, arguments, prefix):
    # A generic exception is "something went wrong", so: Internal error.
    result = await call_tool(name, arguments, _FakeClient(error=Exception("API Error")))

    assert result.is_error
    assert result.structured_content is None
    assert result.content[0].text == f"Internal error: {prefix}: API Error"
