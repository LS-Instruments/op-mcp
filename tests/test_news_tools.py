"""Unit tests for the news tools (openproject_mcp/tools/news.py), their result
models, mappers and renderers (ADR 0002, #319).

Network-free: each tool test calls the tool over MCP (the ``call_tool``
fixture, in the era the run selects) with a small fake OpenProject client that
records calls and returns OpenProject-shaped HAL data. The SDK client
validates every result against the tool's listed output schema.

The renderers' text carries every fact of the JSON (ADR 0006; #395, #367,
#368): ``test_*_states_every_fact`` check each one for the corner cases the
1.x formatters handled. News's parity text pull request moved these tests
off ``utils.formatting`` (ADR 0006, Q8): they state the text they expect.
The models still hide the link titles and the time some lines print
(``Field(exclude=True)``, ADR 0004; ``test_the_text_prints_what_openproject_sent``).
No text links to OpenProject (maintainers' decision of 2026-12-06 on #367).
"""

import inspect
import json

import pytest
from pydantic import ValidationError
from tool_args import validate_args

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.mapping import news as news_mapping
from openproject_mcp.presentation import render, sent_time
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
    """The project and author links and createdAt as sent, for the renderer;
    not in the dump. The self link isn't kept: no text prints it."""
    hal = _news(createdAt="2025-12-11T10:30:45Z")
    entry = news_mapping.news_entry(hal)
    assert "self_link" not in type(entry).model_fields
    assert entry.project_link == SentLink(href="/api/v3/projects/1", title="My Project")
    assert entry.author_link == SentLink(href="/api/v3/users/2", title="Jane Smith")
    assert entry.created_at_text == "2025-12-11T10:30:45Z"
    assert set(entry.model_dump()) == set(entry.model_dump(mode="json")) == ENTRY_KEYS
    bare = news_mapping.news_item({"id": 1, "title": "Bare"})
    assert (bare.project_link, bare.author_link) == (None, None)
    assert bare.created_at_text is None


def test_a_write_s_result_is_the_entry_openproject_returned():
    """create_news and update_news map the answer alone: their results hold
    no summary the call gave and no flag for it (#395; ADR 0006, Q4), so
    their text can only print the published entry."""
    for result in (
        news_mapping.created_news(_news()),
        news_mapping.updated_news(_news()),
    ):
        assert set(type(result).model_fields) == set(NewsEntry.model_fields)
        assert result.model_dump(mode="json")["summary"] == "Summary"
        assert set(result.model_dump(mode="json")) == ENTRY_KEYS


# ------------------------------------------------------------------
# Renderers: every fact of the JSON, readable in the text (ADR 0006)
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
    # Line breaks (LF, CRLF, a lone CR) and tabs, which a list joins (#419).
    "multiline-summary": _news(summary="First line\nSecond line\n\n- a point"),
    "crlf-summary": _news(summary="First line\r\nSecond line\rThird line\r\n"),
    "tab-summary": _news(summary="Owner:\tJane\t\tTeam:  Platform"),
    "long-multiline-summary": _news(summary="Line of text.\n" * 20),
    "blank-summary": _news(summary=" \n\t "),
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


def _reference_line(link, ref, unknown):
    """How the text names a project or author: the link's title (OpenProject's
    name for it, "Undisclosed" included), and the reference's ID."""
    name = link.title if link is not None and link.title is not None else unknown
    return f"{name} (ID: {ref.id})" if ref is not None and ref.id is not None else name


def _assert_entry_facts(entry, text):
    """Every published fact of a news entry is in ``text``, as a detail
    states it: the IDs labelled, the time to the millisecond, the summary
    and the content whole; and no link to OpenProject, whose API paths the
    1.x text printed (maintainers' decision of 2026-12-06 on #367)."""
    assert f"📰 News Entry #{entry.id}\n\n# {entry.title}\n\n" in text
    project = _reference_line(entry.project_link, entry.project, "Unknown Project")
    author = _reference_line(entry.author_link, entry.author, "Unknown Author")
    assert f"**Project**: {project}\n" in text
    assert f"**Author**: {author}\n" in text
    created = sent_time(entry.created_at) if entry.created_at else "Unknown"
    assert f"**Created**: {created}\n" in text
    if entry.summary:
        assert f"## Summary\n\n{entry.summary}\n\n" in text
    else:
        assert "## Summary" not in text
    if entry.description:
        assert f"## Description\n\n{entry.description}\n" in text
    else:
        assert "## Description" not in text
    assert "..." not in text
    assert "/api/v3" not in text
    assert "View in OpenProject" not in text
    assert "**Links**" not in text


@pytest.mark.parametrize("hal", ENTRIES.values(), ids=ENTRIES.keys())
def test_the_detail_states_every_fact(hal):
    entry = news_mapping.news_entry(hal)
    _assert_entry_facts(entry, render(entry))


def test_the_detail_shows_every_part():
    item = _news(
        5,
        "Detailed News Entry",
        summary="Short summary here",
        description={"raw": "# Main Content\n\nThis is the full content"},
    )
    assert render(news_mapping.news_entry(item)) == (
        "📰 News Entry #5\n\n# Detailed News Entry\n\n"
        "**Project**: My Project (ID: 1)\n"
        "**Author**: Jane Smith (ID: 2)\n"
        "**Created**: 2025-12-11T10:30:45.123Z\n\n"
        "## Summary\n\nShort summary here\n\n"
        "## Description\n\n# Main Content\n\nThis is the full content\n\n"
    )


def test_the_detail_gives_the_time_to_the_payload_s_precision():
    """A detail states createdAt to the millisecond the payload carries
    (ADR 0006, Q2), in the form OpenProject sends it; a list its date."""
    entry = news_mapping.news_entry(_news(createdAt="2025-12-11T10:30:45.123Z"))
    assert "**Created**: 2025-12-11T10:30:45.123Z\n" in render(entry)
    assert entry.model_dump(mode="json")["created_at"].startswith(
        "2025-12-11T10:30:45.123"
    )
    later = news_mapping.news_entry(_news(createdAt="2025-12-11T10:30:45.124Z"))
    assert render(later) != render(entry)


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
    """Whatever the hrefs' path, the text prints none of them: from 17, a news
    entry in a program or portfolio links its workspace as
    ``/api/v3/programs/N`` or ``/api/v3/portfolios/N`` (checked on 17.9.8),
    and an instance served under a path prefix puts it before ``/api/v3``;
    the IDs carry the facts (maintainers' decision of 2026-12-06 on #367).
    The names are the links' titles, an undisclosed project's included, and
    a list's date is createdAt's as sent (ADR 0004's hidden fields, kept by
    ADR 0006, Q8). The payload is unchanged by any of it."""
    entry = news_mapping.news_entry(hal)
    text = render(entry)
    _assert_entry_facts(entry, text)
    window = {"total": 1, "_embedded": {"elements": [hal]}}
    listed = render(news_mapping.news_list(window, 0))
    assert f"   📅 Created: {hal['createdAt'].split('T')[0]}\n" in listed
    assert set(entry.model_dump()) == ENTRY_KEYS


def test_the_names_are_the_links_titles():
    undisclosed = news_mapping.news_entry(AS_SENT["undisclosed-project"])
    assert "**Project**: Hidden\n" in render(undisclosed)
    program = news_mapping.news_entry(AS_SENT["in-a-program"])
    assert "**Project**: My Program (ID: 1)\n" in render(program)
    untitled = news_mapping.news_entry(AS_SENT["empty-titles"])
    assert "**Project**:  (ID: 1)\n" in render(untitled)
    assert "**Author**:  (ID: 2)\n" in render(untitled)


def test_a_workspace_link_is_a_ref_whatever_its_path():
    """The payload keeps the ID, not the href: the program of a news entry
    is ``Ref(id=1)`` like a project."""
    entry = news_mapping.news_entry(AS_SENT["in-a-program"])
    assert entry.project == Ref(id=1, name="My Program")
    assert entry.project_link.href == "/api/v3/programs/1"


@pytest.mark.parametrize(
    ("hal", "line"),
    [
        pytest.param(
            _news(_links=_links(author={"title": "No href"})),
            "**Author**: No href\n",
            id="link-without-href",
        ),
        pytest.param(
            _news(_links=_links(project={"href": "/api/v3/projects/1", "title": None})),
            "**Project**: Unknown Project (ID: 1)\n",
            id="null-title",
        ),
        pytest.param(
            _news(createdAt=None),
            "**Created**: Unknown\n",
            id="null-time",
        ),
    ],
)
def test_json_openproject_doesnt_send(hal, line):
    """HAL links always have an href, titles are strings or absent, and
    every news entry has createdAt. A model has one null for "absent" and
    "null" (ADR 0002, part 5), and the text prints the same for both."""
    assert line in render(news_mapping.news_entry(hal))


# --- #367: the description, the ellipsis --------------------------------------


def test_a_description_is_printed_as_openproject_sent_it():
    """Its headings, code and all, byte for byte, so a client that reads only
    the text can send it back unchanged with update_news. Its headings stay
    where OpenProject sent them, as in 1.x: the clash with the tool's
    "## Description" is accepted (maintainers' decision of 2026-12-06 on
    #367)."""
    description = "# Release\n\nIntro\n\n## Details\n\n```\n# not a heading\n```"
    entry = news_mapping.news_entry(_news(description={"raw": description}))
    for result in (
        entry,
        news_mapping.created_news(_news(description={"raw": description})),
        news_mapping.updated_news(_news(description={"raw": description})),
    ):
        assert f"## Description\n\n{description}\n\n" in render(result)
    assert entry.model_dump()["description"] == description


def test_only_a_list_shortens_a_summary_and_says_so():
    """The list shows the first 150 characters and then "..."; a shorter
    summary, and every summary of a detail or confirmation, is whole and has
    no "..." (#367)."""
    summary = "S" * 151
    window = {"_embedded": {"elements": [_news(summary=summary), _news(2)]}}
    listed = render(news_mapping.news_list(window, 0))
    assert f"   📝 {'S' * 150}...\n" in listed
    assert "   📝 Summary\n" in listed
    for result in (
        news_mapping.news_entry(_news(summary=summary)),
        news_mapping.created_news(_news(summary=summary)),
        news_mapping.updated_news(_news(summary=summary)),
        news_mapping.created_news(_news(summary="Short")),
    ):
        text = render(result)
        assert result.summary in text
        assert "..." not in text


@pytest.mark.parametrize(
    "summary",
    [
        "Line one\n**Other news** (ID: 9)\n   📁 Project: Elsewhere (ID: 8)",
        "Line one\r\n**Other news** (ID: 9)\r\n\tindented",
        "Line one\r**Other news** (ID: 9)",
        "Line one\u2028**Other news** (ID: 9)",
    ],
    ids=["LF", "CRLF", "CR", "line separator"],
)
def test_a_list_keeps_each_entry_on_its_own_lines(summary):
    """A summary's line breaks and tabs become single spaces in a list, so
    its second line can't read as another entry (#419); get_news and the
    confirmations print it as OpenProject sent it."""
    window = {"_embedded": {"elements": [_news(1, summary=summary), _news(2)]}}
    listed = render(news_mapping.news_list(window, 0))
    flat = " ".join(summary.split())
    assert f"   📝 {flat}\n" in listed
    assert "\t" not in listed and "\r" not in listed and "\u2028" not in listed
    # Every line is a title, an indented line of its entry, blank, or the
    # footer.
    for line in listed.splitlines():
        assert (
            line == ""
            or line.startswith(("📰 News List", "   ", "📄 **Pagination**"))
            or line in ("**Test News** (ID: 1)", "**Test News** (ID: 2)")
        ), (line, listed)
    for result in (
        news_mapping.news_entry(_news(summary=summary)),
        news_mapping.created_news(_news(summary=summary)),
        news_mapping.updated_news(_news(summary=summary)),
    ):
        assert result.summary == summary
        assert f"## Summary\n\n{summary}\n\n" in render(result)


def test_a_summary_of_whitespace_only_prints_no_line_in_a_list():
    """A summary that says nothing prints no summary line in a list; get_news
    prints it as sent (maintainers' decision of 2026-12-06 on #419)."""
    window = {"_embedded": {"elements": [_news(1, summary=" \n\t "), _news(2)]}}
    listed = render(news_mapping.news_list(window, 0))
    assert listed.count("   📝 ") == 1
    assert "   📅 Created: 2025-12-11\n\n**Test News** (ID: 2)" in listed
    detail = render(news_mapping.news_entry(_news(summary=" \n\t ")))
    assert "## Summary\n\n \n\t \n\n" in detail


def test_a_list_joins_a_summary_s_lines_before_it_cuts_it():
    """The 150 characters are those of the joined summary (#419)."""
    summary = ("Word " * 10 + "\r\n\t") * 5
    window = {"_embedded": {"elements": [_news(summary=summary)]}}
    listed = render(news_mapping.news_list(window, 0))
    flat = " ".join(summary.split())
    assert len(flat) > 150
    assert f"   📝 {flat[:150]}...\n" in listed


# --- the confirmations -------------------------------------------------------


@pytest.mark.parametrize("hal", ENTRIES.values(), ids=ENTRIES.keys())
def test_a_confirmation_states_the_published_entry(hal):
    """create_news and update_news show the entry OpenProject returned, as
    get_news does (#395): the summary is the published
    one, never the one the call gave (ADR 0006, Q4)."""
    created = news_mapping.created_news(hal)
    text = render(created)
    assert text.startswith("✅ News entry created successfully!\n\n📰 News Entry #")
    _assert_entry_facts(created, text)
    updated = news_mapping.updated_news(hal)
    text = render(updated)
    assert text.startswith(
        f"✅ News entry #{updated.id} updated successfully!\n\n📰 News Entry #"
    )
    _assert_entry_facts(updated, text)


# --- the list ----------------------------------------------------------------


def _assert_item_facts(item, text):
    """Every published fact of a list item is in ``text``, as a list states
    it: the IDs labelled, the date, the summary (on one line, shortened,
    saying so)."""
    project = _reference_line(item.project_link, item.project, "Unknown Project")
    author = _reference_line(item.author_link, item.author, "Unknown Author")
    date = (
        item.created_at_text.split("T")[0]
        if item.created_at_text is not None
        else "Unknown"
    )
    lines = (
        f"**{item.title}** (ID: {item.id})\n"
        f"   📁 Project: {project}\n"
        f"   👤 Author: {author}\n"
        f"   📅 Created: {date}\n"
    )
    summary = " ".join((item.summary or "").split())
    if summary:
        if len(summary) > 150:
            summary = summary[:150] + "..."
        lines += f"   📝 {summary}\n"
    assert lines + "\n" in text, (lines, text)


@pytest.mark.parametrize("hal", ENTRIES.values(), ids=ENTRIES.keys())
def test_a_list_of_one_states_every_fact(hal):
    window = {"total": 1, "_embedded": {"elements": [hal]}}
    result = news_mapping.news_list(window, 0)
    text = render(result)
    (item,) = result.items
    _assert_item_facts(item, text)
    assert text.startswith("📰 News List (1 item):\n\n")
    assert text.endswith(
        "\n📄 **Pagination**: Showing 1-1 of 1 news entry total: the whole list\n"
    )


async def _window(items, offset, page_size):
    async def fetch_page(page, size):
        start = (page - 1) * size
        return {"total": len(items), "_embedded": {"elements": items[start:][:size]}}

    return await paging.fetch_window(fetch_page, offset, page_size)


@pytest.mark.parametrize(
    ("total", "offset", "page_size", "footer"),
    [
        (0, 0, 20, None),
        (0, 20, 20, "offset 20 is past the end (0 news entries total)\n"),
        (1, 0, 20, "Showing 1-1 of 1 news entry total: the whole list\n"),
        (1, 1, 20, "offset 1 is past the end (1 news entry total)\n"),
        (1, 20, 20, "offset 20 is past the end (1 news entry total)\n"),
        (2, 0, 20, "Showing 1-2 of 2 news entries total: the whole list\n"),
        (
            45,
            0,
            20,
            "Showing 1-20 of 45 news entries total\n"
            "   Use `offset=20` to see the next page\n",
        ),
        (
            45,
            20,
            20,
            "Showing 21-40 of 45 news entries total\n"
            "   Use `offset=40` to see the next page\n",
        ),
        (45, 40, 20, "Showing 41-45 of 45 news entries total\n"),
        (
            45,
            3,
            10,
            "Showing 4-13 of 45 news entries total\n"
            "   Use `offset=13` to see the next page\n",
        ),
        (45, 44, 1, "Showing 45-45 of 45 news entries total\n"),
        (45, 45, 20, "offset 45 is past the end (45 news entries total)\n"),
        (45, 60, 20, "offset 60 is past the end (45 news entries total)\n"),
        (45, 0, 45, "Showing 1-45 of 45 news entries total: the whole list\n"),
    ],
)
async def test_a_page_of_news_says_where_it_is(total, offset, page_size, footer):
    """An empty list, the paging footer, a page past the end, which gives the
    total, and a first page that holds the whole list, which says so
    (#368); a total of 1 is "1 news entry" (#418)."""
    entries = list(ENTRIES.values())
    items = [{**entries[i % len(entries)], "id": i + 1} for i in range(total)]
    window = await _window(items, offset, page_size)
    result = news_mapping.news_list(window, offset)
    text = render(result)
    if footer is None:
        assert text == "✅ No news entries found."
        return
    assert text.endswith(f"\n📄 **Pagination**: {footer}")
    if not result.items:
        assert (
            text == f"✅ No news entries on this page.\n\n📄 **Pagination**: {footer}"
        )
    for item in result.items:
        _assert_item_facts(item, text)


def test_a_list_shows_every_part():
    window = {"total": 45, "_embedded": {"elements": [_news(21, "News 21")]}}
    assert render(news_mapping.news_list(window, 20)) == (
        "📰 News List (1 item):\n\n"
        "**News 21** (ID: 21)\n"
        "   📁 Project: My Project (ID: 1)\n"
        "   👤 Author: Jane Smith (ID: 2)\n"
        "   📅 Created: 2025-12-11\n"
        "   📝 Summary\n\n"
        "\n📄 **Pagination**: Showing 21-21 of 45 news entries total\n"
        "   Use `offset=21` to see the next page\n"
    )


def test_a_list_s_ids_read_as_ids_not_positions():
    """#368: "**7. title**" read as the seventh entry; the ID is labelled."""
    window = {"_embedded": {"elements": [_news(7, "Seven")]}}
    text = render(news_mapping.news_list(window, 0))
    assert "**Seven** (ID: 7)\n" in text
    assert "7." not in text


def test_a_list_renders_its_notices():
    """News has none today; a notice would follow the list."""
    result = news_mapping.news_list({"_embedded": {"elements": [_news()]}}, 0)
    notice = Notice(code="example", field=None, message="Note.")
    noticed = result.model_copy(update={"notices": [notice]})
    assert render(noticed) == render(result) + "\n⚠️ Note.\n"


@pytest.mark.parametrize(
    "window",
    [
        {"total": 0, "_embedded": {"elements": []}},
        {"total": 10, "_embedded": {"elements": []}},
    ],
    ids=["empty list", "past the end"],
)
def test_an_empty_page_renders_its_notices(window):
    """With no entries on the page, a notice still follows the text."""
    result = news_mapping.news_list(window, 0 if not window["total"] else 50)
    notice = Notice(code="example", field=None, message="Note.")
    noticed = result.model_copy(update={"notices": [notice]})
    assert render(noticed) == render(result) + "\n⚠️ Note.\n"


def test_a_list_cut_at_the_safety_limit_says_so():
    """list_news pages (page_of_window never cuts), but its renderer prints
    the shared warning for a page that was cut (ADR 0006, (v))."""
    result = news_mapping.news_list({"_embedded": {"elements": [_news()]}}, 0)
    cut = Page(
        offset=0, count=1, total=9, total_exact=True, next_offset=None, truncated=True
    )
    text = render(result.model_copy(update={"page": cut}))
    assert text.startswith(
        "📰 News List (1 item):\n\n"
        "⚠️ Showing 1 of 9 news entries: the list was cut at the safety limit.\n\n"
        "**Test News** (ID: 1)\n"
    )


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
        "📰 News Entry #10\n\n# New News Entry\n\n"
        "**Project**: Unknown Project\n"
        "**Author**: Unknown Author\n"
        "**Created**: Unknown\n\n"
        "## Summary\n\nSummary\n\n"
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


async def test_create_news_shows_the_whole_summary(call_tool):
    """Not its first 100 characters and "...", which read as cut (#367)."""
    arguments = {**_VALID_CREATE, "summary": "S" * 120}

    result = await call_tool("create_news", arguments, _FakeClient())

    assert f"## Summary\n\n{'S' * 120}\n\n" in _text(result)
    assert "..." not in _text(result)
    assert result.structured_content["summary"] == "S" * 120


async def test_create_news_shows_the_summary_openproject_published(call_tool):
    """Not the one the call gave, when OpenProject stores another (ADR 0006,
    Q4: an echoed value is a gap)."""

    class _Storing(_FakeClient):
        async def create_news(self, data):
            return _news(10, data["title"], "Stored", description={"raw": "Body"})

    result = await call_tool("create_news", _VALID_CREATE, _Storing())

    text = _text(result)
    assert "## Summary\n\nStored\n\n" in text
    assert _VALID_CREATE["summary"] not in text
    assert result.structured_content["summary"] == "Stored"
    # and the rest of what OpenProject published
    assert "**Project**: My Project (ID: 1)\n" in text
    assert "**Author**: Jane Smith (ID: 2)\n" in text
    assert "**Created**: 2025-12-11T10:30:45.123Z\n" in text
    assert "## Description\n\nBody\n\n" in text


async def test_get_news_returns_detail(call_tool):
    client = _FakeClient()

    result = await call_tool("get_news", {"news_id": 5}, client)

    text = _text(result)
    _assert_entry_facts(
        news_mapping.news_entry(
            _news(5, "Detailed News", description={"raw": "Full content"})
        ),
        text,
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

    assert _text(result) == (
        "✅ News entry #5 updated successfully!\n\n"
        "📰 News Entry #5\n\n# Updated\n\n"
        "**Project**: Unknown Project\n"
        "**Author**: Unknown Author\n"
        "**Created**: Unknown\n\n"
        "## Summary\n\nOld summary\n\n"
    )
    assert result.structured_content["title"] == "Updated"
    assert result.structured_content["summary"] == "Old summary"
    assert client.calls == [("update_news", (5, {"title": "Updated"}), {})]


async def test_update_news_shows_the_published_summary_whatever_it_changed(
    call_tool,
):
    """The summary as it is now, whether the call changed it or not (#395),
    and with no "..." (#367)."""
    result = await call_tool(
        "update_news", {"news_id": 5, "summary": "New summary"}, _FakeClient()
    )

    assert "# Old Title\n" in _text(result)
    assert "## Summary\n\nNew summary\n\n" in _text(result)
    assert "..." not in _text(result)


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
