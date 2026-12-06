"""A sample of every result model (ADR 0002, part 6).

tests/test_result_samples.py renders each sample and validates its JSON dump
with jsonschema's Draft202012Validator against the output schema its tool
lists, and fails for a model in ``openproject_mcp/results/`` without a
sample here. Each area's migration adds the samples of its models: with
every field set, and again with what can be null or empty left so, when that
renders differently.
"""

import importlib
import inspect
import pkgutil
from datetime import UTC, datetime
from pathlib import Path

from pydantic.fields import FieldInfo

import openproject_mcp.results as results
from openproject_mcp.results import Notice, Page, Ref, ResultModel, SentLink
from openproject_mcp.results.news import (
    CreatedNews,
    DeletedNews,
    NewsEntry,
    NewsItem,
    NewsList,
    UpdatedNews,
)

# Values are distinctive (IDs such as 7301), so the parity check
# (tests/parity.py, ADR 0006) finds each one in the text by value and not by
# chance.

# What the news models hide (Field(exclude=True)): the links and createdAt as
# OpenProject sent them, which only the Markdown reads.
NEWS_SENT = {
    "self_link": SentLink(href="/api/v3/news/7301", title="Release 2.0 shipped"),
    "project_link": SentLink(href="/api/v3/projects/7302", title="Platform"),
    "author_link": SentLink(href="/api/v3/users/7303", title="Jane Smith"),
    "created_at_text": "2026-12-04T09:30:15.123Z",
}
NO_NEWS_SENT = {
    "self_link": None,
    "project_link": None,
    "author_link": None,
    "created_at_text": None,
}
NEWS_ITEM = NewsItem(
    id=7301,
    title="Release 2.0 shipped",
    summary="Version 2.0 is available",
    project=Ref(id=7302, name="Platform"),
    author=Ref(id=7303, name="Jane Smith"),
    created_at=datetime(2026, 12, 4, 9, 30, 15, 123000, tzinfo=UTC),
    **NEWS_SENT,
)
# An entry with what can be null left so.
BARE_NEWS = NewsEntry(
    id=7304,
    title="Bare",
    summary=None,
    project=None,
    author=None,
    created_at=None,
    description=None,
    **NO_NEWS_SENT,
)
NEWS_ENTRY = NewsEntry(
    **NEWS_ITEM.model_dump(),
    **NEWS_SENT,
    description="## Highlights\n\n- Faster search",
)
# A summary longer than a list shows (presentation/news.py, SUMMARY_PREVIEW):
# the list shortens it and says so. Its project, author and time are its own,
# so a value a list prints for its first item only is caught.
LONG_SUMMARY = "Every team moves to the new release train this quarter. " * 4
LONG_NEWS_ITEM = NewsItem(
    **{
        **NEWS_ITEM.model_dump(),
        "id": 7306,
        "title": "Release train",
        "summary": LONG_SUMMARY,
        "project": Ref(id=7308, name="Operations"),
        "author": Ref(id=7309, name="Ann Lee"),
        "created_at": datetime(2026, 11, 27, 8, 0, 0, tzinfo=UTC),
    },
    self_link=SentLink(href="/api/v3/news/7306", title="Release train"),
    project_link=SentLink(href="/api/v3/projects/7308", title="Operations"),
    author_link=SentLink(href="/api/v3/users/7309", title="Ann Lee"),
    created_at_text="2026-11-27T08:00:00Z",
)

SAMPLES: list[ResultModel] = [
    Ref(id=42, name="Platform"),
    Ref(id=None, name=None),  # one the API key can't see
    Page(
        offset=20, count=20, total=45, total_exact=True, next_offset=40, truncated=False
    ),
    # A list read whole and cut at the safety limit, as page_of_fetch_all
    # builds it: count read of the total OpenProject reports.
    Page(
        offset=0, count=6, total=9, total_exact=True, next_offset=None, truncated=True
    ),
    Notice(code="scan_capped", field=None, message="Only the first 2000 were checked."),
    Notice(code="deprecated", field="status", message="Use status_ids instead."),
    SentLink(href="/api/v3/projects/3", title="Platform"),
    SentLink(href=None, title=None),  # a null href
    # news
    NEWS_ITEM,
    NEWS_ENTRY,
    BARE_NEWS,
    NewsList(
        items=[
            NEWS_ITEM,
            NewsItem(**BARE_NEWS.model_dump(exclude={"description"}), **NO_NEWS_SENT),
            LONG_NEWS_ITEM,
        ],
        page=Page(
            offset=20,
            count=3,
            total=45,
            total_exact=True,
            next_offset=23,
            truncated=False,
        ),
        notices=[
            Notice(
                code="parity_sample",
                field="project_id",
                message="Notice 7307: only the news of this project are listed.",
            )
        ],
    ),
    NewsList(
        items=[],
        page=Page(
            offset=0,
            count=0,
            total=0,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    CreatedNews(
        **NEWS_ENTRY.model_dump(), **NEWS_SENT, summary_given="Version 2.0 is available"
    ),
    # OpenProject stored another summary than the call gave.
    CreatedNews(
        **{**NEWS_ENTRY.model_dump(), "summary": "Version 2.0 is out (stored)"},
        **NEWS_SENT,
        summary_given="Version 2.0 is out (given)",
    ),
    UpdatedNews(**NEWS_ENTRY.model_dump(), **NEWS_SENT, summary_changed=True),
    # A summary the call didn't change.
    UpdatedNews(**NEWS_ENTRY.model_dump(), **NEWS_SENT, summary_changed=False),
    UpdatedNews(**BARE_NEWS.model_dump(), **NO_NEWS_SENT, summary_changed=False),
    DeletedNews(id=7305),
]


def result_models() -> list[type[ResultModel]]:
    """Every result model defined in openproject_mcp/results/."""
    folder = Path(results.__file__).parent
    for module in pkgutil.iter_modules([str(folder)]):
        importlib.import_module(f"{results.__name__}.{module.name}")
    found: set[type[ResultModel]] = set()
    pending = [ResultModel]
    while pending:
        for model in pending.pop().__subclasses__():
            pending.append(model)
            if model.__module__.startswith(results.__name__ + "."):
                found.add(model)
    return sorted(found, key=lambda m: (m.__module__, m.__name__))


def hidden_fields() -> dict[str, FieldInfo]:
    """Every hidden field (``Field(exclude=True)``) of the result models, by
    where it is declared: "news.NewsItem.self_link" (ADR 0004). A field a
    model inherits counts once, at the model that declares it."""
    found = {}
    for model in result_models():
        for name, field in model.model_fields.items():
            if not field.exclude:
                continue
            owner = next(
                cls for cls in model.__mro__ if name in inspect.get_annotations(cls)
            )
            area = owner.__module__.removeprefix(results.__name__ + ".")
            found[f"{area}.{owner.__qualname__}.{name}"] = owner.model_fields[name]
    return found
