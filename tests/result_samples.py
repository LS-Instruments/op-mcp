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
from datetime import UTC, date, datetime
from pathlib import Path

from pydantic.fields import FieldInfo

import openproject_mcp.results as results
from openproject_mcp.results import Notice, Page, Ref, ResultModel, SentLink
from openproject_mcp.results.connection import Connection, CurrentUser
from openproject_mcp.results.news import (
    CreatedNews,
    DeletedNews,
    NewsEntry,
    NewsItem,
    NewsList,
    UpdatedNews,
)
from openproject_mcp.results.versions import CreatedVersion, Version, VersionList
from openproject_mcp.services.users import SYSTEM_USER_NOTE

# Values are distinctive (IDs such as 7301), so the parity check
# (tests/parity.py, ADR 0006) finds each one in the text by value and not by
# chance.

# What the news models hide (Field(exclude=True)): the links and createdAt as
# OpenProject sent them, which only the Markdown reads.
NEWS_SENT = {
    "project_link": SentLink(href="/api/v3/projects/7302", title="Platform"),
    "author_link": SentLink(href="/api/v3/users/7303", title="Jane Smith"),
    "created_at_text": "2026-12-04T09:30:15.123Z",
}
NO_NEWS_SENT = {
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
# Its description has two heading levels and a fenced block, so a text that
# rewrites it (moving its headings, #367) can't pass the check by holding it
# as a substring.
NEWS_ENTRY = NewsEntry(
    **NEWS_ITEM.model_dump(),
    **NEWS_SENT,
    description=(
        "## Highlights\n\n- Faster search\n\n### Details\n\n```\n# not a heading\n```"
    ),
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
    project_link=SentLink(href="/api/v3/projects/7308", title="Operations"),
    author_link=SentLink(href="/api/v3/users/7309", title="Ann Lee"),
    created_at_text="2026-11-27T08:00:00Z",
)

# versions. What the models hide: the definingProject link as sent, whose
# title the list prints.
VERSION = Version(
    id=7401,
    name="Release 2.0",
    description="The second major release",
    start_date=date(2027, 1, 4),
    due_date=date(2027, 3, 31),
    status="locked",
    project=Ref(id=7402, name="Platform"),
    project_link=SentLink(href="/api/v3/projects/7402", title="Platform"),
)
# A version with what can be null left so: no description, no dates, and a
# defining project the API key can't see, whose link 15 and 16 can leave out:
# a reference without ID or name, as 17 and later report it (#277, decision 1).
BARE_VERSION = Version(
    id=7403,
    name="Hotfix",
    description=None,
    start_date=None,
    due_date=None,
    status="open",
    project=Ref(id=None, name=None),
    project_link=None,
)
# A version shared by a project the API key can't see, as 17 and later send
# it: the reference has no ID or name, and the list prints the link's title.
UNDISCLOSED_VERSION = Version(
    id=7404,
    name="Shared baseline",
    description=None,
    start_date=None,
    due_date=date(2027, 6, 30),
    status="closed",
    project=Ref(id=None, name=None),
    project_link=SentLink(
        href="urn:openproject-org:api:v3:undisclosed",
        title="Undisclosed - The project is invisible because of lacking permissions.",
    ),
)

# connection
SYSTEM_USER = Notice(code="system_user", field=None, message=SYSTEM_USER_NOTE)
UNTESTED = Notice(
    code="version_untested",
    field="supported",
    message="OpenProject 19.7.501 is newer than the tested versions (15–18); "
    "most tools should work, but this version hasn't been tested yet.",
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
    CreatedNews(**NEWS_ENTRY.model_dump(), **NEWS_SENT),
    CreatedNews(**BARE_NEWS.model_dump(), **NO_NEWS_SENT),
    UpdatedNews(**NEWS_ENTRY.model_dump(), **NEWS_SENT),
    UpdatedNews(**BARE_NEWS.model_dump(), **NO_NEWS_SENT),
    DeletedNews(id=7305),
    # versions
    VERSION,
    BARE_VERSION,
    VersionList(
        project_id=7400,
        items=[VERSION, BARE_VERSION, UNDISCLOSED_VERSION],
        page=Page(
            offset=0,
            count=3,
            total=3,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    VersionList(
        project_id=7405,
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
    CreatedVersion(**VERSION.model_dump(), project_link=VERSION.project_link),
    CreatedVersion(**BARE_VERSION.model_dump(), project_link=None),
    # connection: a supported version; a newer one, with the System user's
    # key; and a key OpenProject doesn't tell its version
    Connection(
        instance_name="Example Works",
        openproject_version="18.0.501",
        supported=True,
        notices=[],
    ),
    Connection(
        instance_name="Example Works",
        openproject_version="19.7.501",
        supported=False,
        notices=[UNTESTED, SYSTEM_USER],
    ),
    Connection(
        instance_name=None, openproject_version=None, supported=None, notices=[]
    ),
    CurrentUser(
        id=7501,
        name="Ada Lovelace",
        email="ada@example.test",
        login="ada",
        status="active",
        admin=True,
        notices=[],
    ),
    # The System user: an empty login, no email.
    CurrentUser(
        id=7502,
        name="System",
        email=None,
        login="",
        status="locked",
        admin=False,
        notices=[SYSTEM_USER],
    ),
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
    where it is declared: "news.NewsItem.project_link" (ADR 0004). A field a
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
