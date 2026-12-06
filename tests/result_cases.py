"""The result table: every tool with structured output, run on the responses
recorded from OpenProject 15-18 (``tests/contract/fixtures/<major>/``).

Each ``ResultCase`` is an adapter: which recorded response each client
method the tool calls returns, and the arguments of the call. This module
also holds what runs a tool through it, offline: the recordings (``FIXTURES``,
``VERSIONS``, ``load``), a fake client (``FakeClient``) and ``run_tool``. Two
checks use them:

- the contract test (``tests/contract/test_contract.py``): every result of a
  recorded response fits the tool's published output schema;
- the parity check (``tests/parity.py``, ADR 0006): every published fact
  reaches the text, and the text holds nothing the JSON lacks.

An area's migration to structured output (#277) adds one case per tool here;
``tests/test_parity.py`` fails while a tool with an output schema has none.
A case passes every parameter that shapes the call or the result (paging,
filters, flags), with the value the recorded call used: the parity check
changes only the arguments a case gives, so a parameter left to its default
is never changed. A tool whose arguments may decide what the text shows
has a case per value of that choice, told apart by ``label``: update_news
runs with and without a summary, which its text printed only when the call
changed it until #395. A tool fed by several responses (test_connection: the API root
and /users/me) names one fixture per method: the parity check changes each
in turn.
"""

import copy
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openproject_mcp.api.transport import normalize_collection
from openproject_mcp.mapping import id_of_href
from openproject_mcp.registry import ToolFunction
from openproject_mcp.tools import AREAS

Bodies = Mapping[str, Any]

FIXTURES = Path(__file__).resolve().parent / "contract" / "fixtures"
VERSIONS = sorted((d.name for d in FIXTURES.iterdir() if d.is_dir()), key=int)


def load(version: str, fixture: str) -> Any | None:
    """The body of a recorded response; None when the major lacks it. A
    case runs only on recorded successes: an error recording fails here."""
    path = FIXTURES / version / f"{fixture}.json"
    if not path.exists():
        return None
    recorded = json.loads(path.read_text())
    assert recorded["status"] in (200, 201), (version, fixture, recorded["status"])
    return recorded["body"]


def tools_by_name() -> dict[str, ToolFunction]:
    return {fn.__name__: fn for area in AREAS for fn in area.tools}


class FakeClient:
    """An OpenProject client whose methods return the given bodies: a fresh
    copy on each call, a collection normalized as the gateways do."""

    def __init__(
        self, bodies: Mapping[str, Any], fixed: Mapping[str, Any], collections: set[str]
    ):
        self._bodies, self._fixed, self._collections = bodies, fixed, collections

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_") or name not in {*self._bodies, *self._fixed}:
            raise AttributeError(name)

        async def method(*args: Any, **kwargs: Any) -> Any:
            if name in self._fixed:
                return copy.deepcopy(self._fixed[name])
            body = copy.deepcopy(self._bodies[name])
            return normalize_collection(body) if name in self._collections else body

        return method


def collections_of(bodies: Mapping[str, Any]) -> set[str]:
    """The methods whose recorded response is a collection, which the
    gateways normalize (``normalize_collection``)."""
    return {
        method
        for method, body in bodies.items()
        if isinstance(body, dict) and body.get("_type") == "Collection"
    }


async def run_tool(
    fn: ToolFunction,
    bodies: Mapping[str, Any],
    arguments: Mapping[str, Any],
    *,
    fixed: Mapping[str, Any],
    collections: set[str] | None = None,
) -> tuple[str, Any]:
    """The text and the structured content of one call on ``bodies``
    (``collections``: precomputed ``collections_of(bodies)``)."""
    if collections is None:
        collections = collections_of(bodies)
    client = FakeClient(bodies, fixed, collections)
    result = await fn(**arguments, client=client)
    return result.content[0].text, result.structured_content


def _no_arguments(bodies: Bodies) -> dict[str, Any]:
    return {}


@dataclass(frozen=True)
class ResultCase:
    """One way to call ``tool`` on recorded responses.

    - ``responses``: client method -> fixture name (``<name>.json`` under
      each major's directory); the fake client returns that response's body
      (a collection normalized as the gateway does). A major without the
      fixture is skipped for this case.
    - ``fixed``: client method -> what it returns, unchanged by the parity
      check, for a method whose result isn't a recorded body
      (``delete_news`` returns True).
    - ``arguments``: the call's arguments, from the recorded bodies (keyed
      by method), so they are the ones the recorded call used. The parity
      check holds them while it changes a response, then changes each alone.
      Give every parameter that shapes the call or the result, also one
      whose default is the recorded value: a parameter left out is never
      changed.
    - ``label``: tells cases of one tool apart ("without summary"), for a
      tool whose arguments change what the text shows. It starts the
      "where" of the case's differential findings (tests/parity.py).
    - ``values``: path pattern (``_embedded.elements[].status``) -> the
      other valid values of that leaf, for a leaf whose type has a fixed
      set of values (an enum, a URN): the parity check changes it only to
      those (ADR 0006, Q6). An argument's key is "argument <pattern>"
      ("argument clear[]"); an argument typed as a ``Literal`` or an enum
      needs none, its values come from the tool's signature.
    """

    tool: str
    responses: Mapping[str, str] = field(default_factory=dict)
    arguments: Callable[[Bodies], dict[str, Any]] = _no_arguments
    fixed: Mapping[str, Any] = field(default_factory=dict)
    label: str = ""
    values: Mapping[str, tuple[Any, ...]] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return f"{self.tool} ({self.label})" if self.label else self.tool


def _news_id(method: str) -> Callable[[Bodies], dict[str, Any]]:
    return lambda bodies: {"news_id": bodies[method]["id"]}


def _created_news(bodies: Bodies) -> dict[str, Any]:
    """The arguments that published the recorded entry."""
    news = bodies["create_news"]
    return {
        "project_id": id_of_href(news["_links"]["project"]["href"]),
        "title": news["title"],
        "summary": news["summary"],
        "description": news["description"]["raw"],
    }


def _listed_news(bodies: Bodies) -> dict[str, Any]:
    """The first page of the recorded entry's project, newest first, as
    recorded; the parity check changes each argument alone."""
    first = bodies["get_news"]["_embedded"]["elements"][0]
    return {
        "project_id": id_of_href(first["_links"]["project"]["href"]),
        "sort_by_created": True,
        "offset": 0,
        "page_size": 20,
    }


def _updated_news(*, summary: bool) -> Callable[[Bodies], dict[str, Any]]:
    """An update of the title, and of the summary too when ``summary``: the
    text shows the published summary either way (#395), which both cases
    check."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        news = bodies["update_news"]
        given = {"news_id": news["id"], "title": news["title"]}
        return given | {"summary": news["summary"]} if summary else given

    return arguments


def _listed_versions(method: str) -> Callable[[Bodies], dict[str, Any]]:
    """The versions of the recorded collection's project, whose ID is in
    its self href (".../projects/3/versions", ".../workspaces/3/versions")."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        href = bodies[method]["_links"]["self"]["href"]
        return {"project_id": int(href.rstrip("/").split("/")[-2])}

    return arguments


def _created_version(*, minimal: bool) -> Callable[[Bodies], dict[str, Any]]:
    """The arguments that created the recorded version: its project and
    name, and unless ``minimal`` its description, dates and status."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        version = bodies["create_version"]
        given = {
            "project_id": id_of_href(version["_links"]["definingProject"]["href"]),
            "name": version["name"],
        }
        if minimal:
            return given
        return given | {
            "description": version["description"]["raw"],
            "start_date": version["startDate"],
            "due_date": version["endDate"],
            "status": version["status"],
        }

    return arguments


RESULT_CASES: tuple[ResultCase, ...] = (
    # news
    ResultCase("list_news", {"get_news": "news_collection"}, _listed_news),
    ResultCase("get_news", {"get_news_item": "news"}, _news_id("get_news_item")),
    ResultCase("create_news", {"create_news": "news_created"}, _created_news),
    ResultCase(
        "update_news",
        {"update_news": "news_updated"},
        _updated_news(summary=True),
        label="with summary",
    ),
    ResultCase(
        "update_news",
        {"update_news": "news_updated"},
        _updated_news(summary=False),
        label="without summary",
    ),
    ResultCase(
        "delete_news",
        arguments=lambda bodies: {"news_id": 7},
        fixed={"delete_news": True},
    ),
    # versions: an admin's list, and a member's, which holds a version shared
    # by a project the member can't see
    ResultCase(
        "list_versions",
        {"get_versions": "versions_collection"},
        _listed_versions("get_versions"),
        label="admin key",
    ),
    ResultCase(
        "list_versions",
        {"get_versions": "versions_collection_member"},
        _listed_versions("get_versions"),
        label="member key",
    ),
    ResultCase(
        "create_version",
        {"create_version": "version_created"},
        _created_version(minimal=False),
        label="every field",
    ),
    ResultCase(
        "create_version",
        {"create_version": "version_created_minimal"},
        _created_version(minimal=True),
        label="name only",
    ),
    # connection: an admin's key (the version reported), a member's (not
    # reported), and the System user's
    *(
        ResultCase(
            "test_connection",
            {"test_connection": root, "check_permissions": me},
            label=label,
        )
        for label, root, me in (
            ("admin key", "root", "users_me"),
            ("member key", "root_member", "users_me_member"),
            ("System user", "root", "users_me_system"),
        )
    ),
    *(
        ResultCase("check_permissions", {"check_permissions": me}, label=label)
        for label, me in (
            ("admin key", "users_me"),
            ("member key", "users_me_member"),
            ("System user", "users_me_system"),
        )
    ),
)
