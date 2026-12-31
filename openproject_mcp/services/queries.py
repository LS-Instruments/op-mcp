"""Saved queries: which ones are listed, what kind they are, and running one a
page at a time (#54)."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from openproject_mcp.api.errors import OpenProjectError
from openproject_mcp.api.types import Collection, Query, View, WorkPackage
from openproject_mcp.services.filters import Filter, where
from openproject_mcp.services.links import id_of_href
from openproject_mcp.utils.paging import fetch_window

logger = logging.getLogger(__name__)


def project_filters(project_id: int | None) -> list[Filter]:
    """The queries, or the views, saved in one project; every one without."""
    return [] if project_id is None else [where("project_id", "=", [project_id])]


def saved(queries: Sequence[Query]) -> list[Query]:
    """The queries someone saved as a view. The others (``hidden``) have no
    view of their own: a board's columns, tables embedded in a page or a work
    package type. OpenProject's web interface doesn't list them either."""
    return [query for query in queries if not query.get("hidden")]


async def view_types(client: Any, filters: str | None) -> dict[int, str]:
    """The type of each query's view ("Views::Gantt"), by query ID.

    One read for all the queries. It only labels them, so when OpenProject
    refuses it the list goes out without the kinds.
    """
    try:
        views = await client.list_views(filters)
    except OpenProjectError as exc:
        logger.warning("could not read the kinds of the saved queries: %s", exc)
        return {}
    types: dict[int, str] = {}
    elements: Sequence[View] = views["_embedded"]["elements"]
    for view in elements:
        link = (view.get("_links") or {}).get("query") or {}
        query_id = id_of_href(link.get("href"))
        if query_id is not None and view.get("_type"):
            types.setdefault(query_id, view["_type"])
    return types


def in_manual_order(query: Mapping[str, Any]) -> bool:
    """Whether the query's work packages are in an order set by hand."""
    links = (query.get("_links") or {}).get("sortBy") or []
    return any("/manualSorting-" in (link.get("href") or "") for link in links)


@dataclass(frozen=True)
class Run:
    """A window of the work packages a saved query finds."""

    query: Query  # as OpenProject answered, with the groups and the sums
    work_packages: Collection[WorkPackage]  # the window; total: all it finds
    reachable: int  # how many of them paging can reach


async def run(client: Any, query_id: int, offset: int, page_size: int) -> Run:
    """The work packages [offset, offset + page_size) of a saved query.

    A query in manual order isn't paged (15-18): whatever page is asked for,
    OpenProject answers with the first work packages, 250 by default (its
    setting ``forced_single_page_size``). The page is then cut from that
    answer, and what is past it can't be read.
    """
    answers: list[Query] = []
    whole: list[WorkPackage] | None = None

    async def fetch_page(page: int, size: int) -> Mapping[str, Any]:
        nonlocal whole
        if whole is None:
            query: Query = await client.run_query(query_id, offset=page, page_size=size)
            answers.append(query)
            results = query["_embedded"]["results"]
            if not in_manual_order(query):
                return results
            whole = results["_embedded"]["elements"]
        results = answers[0]["_embedded"]["results"]
        start = (page - 1) * size
        return {**results, "_embedded": {"elements": whole[start : start + size]}}

    window = await fetch_window(fetch_page, offset, page_size)
    total = window["total"]
    return Run(
        query=answers[0],
        work_packages=cast(Collection[WorkPackage], window),
        reachable=total if whole is None else min(total, len(whole)),
    )
