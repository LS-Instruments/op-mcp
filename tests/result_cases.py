"""The result table: every tool with structured output, run on the responses
recorded from OpenProject 15-18 (``tests/contract/fixtures/<major>/``).

Each ``ResultCase`` is an adapter: which recorded response each client
method the tool calls returns, and the arguments of the call. Two checks run
the tools through it, offline:

- the contract test (``tests/contract/test_contract.py``): every result of a
  recorded response fits the tool's published output schema;
- the parity check (``tests/parity.py``, ADR 0006): every published fact
  reaches the text, and the text holds nothing the JSON lacks.

An area's migration to structured output (#277) adds one case per tool here;
``tests/test_parity.py`` fails while a tool with an output schema has none.
A tool whose arguments decide what the text shows (update_news's summary)
has a case per value of that choice, told apart by ``label``. A tool fed by
several responses (test_connection: the API root and /users/me) names one
fixture per method: the parity check changes each in turn.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from openproject_mcp.mapping import id_of_href

Bodies = Mapping[str, Any]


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
      check (``delete_news`` returns True).
    - ``arguments``: the call's arguments, from the recorded bodies (keyed
      by method), so they are the ones the recorded call used. The parity
      check holds them while it changes a response, then changes each alone.
    - ``label``: tells cases of one tool apart ("without summary").
    - ``values``: path pattern (``_embedded.elements[].status``) -> the
      other valid values of that leaf, for a leaf whose type has a fixed
      set of values (an enum, a URN): the parity check changes it only to
      those (ADR 0006, Q6).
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


def _updated_news(*, summary: bool) -> Callable[[Bodies], dict[str, Any]]:
    """An update of the title, and of the summary too when ``summary``: the
    text shows the summary only when the call changed it."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        news = bodies["update_news"]
        given = {"news_id": news["id"], "title": news["title"]}
        return given | {"summary": news["summary"]} if summary else given

    return arguments


RESULT_CASES: tuple[ResultCase, ...] = (
    # news
    ResultCase("list_news", {"get_news": "news_collection"}),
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
)
