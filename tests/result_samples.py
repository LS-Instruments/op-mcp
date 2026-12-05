"""A sample of every result model (ADR 0002, part 6).

tests/test_result_samples.py renders each sample and validates its JSON dump
with jsonschema's Draft202012Validator against the output schema its tool
lists, and fails for a model in ``openproject_mcp/results/`` without a
sample here. Each area's migration adds the samples of its models: with
every field set, and again with what can be null or empty left so, when that
renders differently.
"""

import importlib
import pkgutil
from datetime import UTC, datetime
from pathlib import Path

import openproject_mcp.results as results
from openproject_mcp.results import Notice, Page, Ref, ResultModel
from openproject_mcp.results.news import (
    CreatedNews,
    DeletedNews,
    NewsEntry,
    NewsItem,
    NewsList,
    UpdatedNews,
)

NEWS_ITEM = NewsItem(
    id=5,
    title="Release 2.0 shipped",
    summary="Version 2.0 is available",
    project=Ref(id=3, name="Platform"),
    author=Ref(id=2, name="Jane Smith"),
    created_at=datetime(2026, 12, 4, 9, 30, 15, 123000, tzinfo=UTC),
)
# An entry with what can be null left so.
BARE_NEWS = NewsEntry(
    id=6,
    title="Bare",
    summary=None,
    project=None,
    author=None,
    created_at=None,
    description=None,
)
NEWS_ENTRY = NewsEntry(
    **NEWS_ITEM.model_dump(), description="## Highlights\n\n- Faster search"
)

SAMPLES: list[ResultModel] = [
    Ref(id=42, name="Platform"),
    Ref(id=None, name=None),  # one the API key can't see
    Page(
        offset=20, count=20, total=45, total_exact=True, next_offset=40, truncated=False
    ),
    Page(
        offset=0, count=6, total=6, total_exact=False, next_offset=None, truncated=True
    ),
    Notice(code="scan_capped", field=None, message="Only the first 2000 were checked."),
    Notice(code="deprecated", field="status", message="Use status_ids instead."),
    # news
    NEWS_ITEM,
    NEWS_ENTRY,
    BARE_NEWS,
    NewsList(
        items=[NEWS_ITEM, NewsItem(**BARE_NEWS.model_dump(exclude={"description"}))],
        page=Page(
            offset=20,
            count=2,
            total=45,
            total_exact=True,
            next_offset=22,
            truncated=False,
        ),
        notices=[],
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
    CreatedNews(**NEWS_ENTRY.model_dump()),
    UpdatedNews(**NEWS_ENTRY.model_dump(), summary_changed=True),
    UpdatedNews(**BARE_NEWS.model_dump(), summary_changed=False),
    DeletedNews(id=5),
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
