"""Saved queries, and the work packages one finds, as the saved-query tools'
results (#54).

OpenProject 15-18 send a filter's name, operator and linked values with their
titles, so its words need no other request.
"""

import re
from collections.abc import Mapping, Sequence
from typing import Any

from openproject_mcp.api.types import (
    Collection,
    Query,
    QueryFilter,
    QueryGroup,
    WorkPackage,
    WorkSums,
)
from openproject_mcp.mapping.base import (
    hours_of,
    id_of_href,
    page_of_window,
    ref_of_link,
)
from openproject_mcp.mapping.work_packages import work_package_item
from openproject_mcp.results import Notice, Ref
from openproject_mcp.results.queries import QueryFilter as QueryFilterResult
from openproject_mcp.results.queries import QueryGroup as QueryGroupResult
from openproject_mcp.results.queries import (
    QueryRun,
    QuerySums,
    SavedQuery,
    SavedQueryItem,
    SavedQueryList,
)

# The most groups a run lists: each page repeats them.
MAX_GROUPS = 50

# View types whose own name isn't the word for them.
_KINDS = {"WorkPackagesTable": "table", "WorkPackagesCalendar": "calendar"}


def kind(view_type: str | None) -> str | None:
    """A view's type in op-mcp's words: "Views::TeamPlanner" ->
    "team_planner"."""
    if view_type is None:
        return None
    name = view_type.rsplit("::", 1)[-1]
    return _KINDS.get(name) or re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


def _linked_value(link: Mapping[str, Any]) -> str:
    """A filter's linked value by its title; without one, by the last part of
    its href (an ID, or the "{id}" of a table embedded in a work package)."""
    href = str(link.get("href") or "")
    return str(link.get("title") or href.rstrip("/").rsplit("/", 1)[-1])


def _filter(item: QueryFilter) -> QueryFilterResult:
    links = item["_links"]
    operator = links["operator"]
    linked = [_linked_value(link) for link in links.get("values") or []]
    plain = [str(value) for value in item.get("values") or []]
    return QueryFilterResult(
        name=item["name"],
        operator=operator.get("title") or _linked_value(operator),
        values=linked + plain,
    )


def _fields(query: Query) -> dict[str, Any]:
    links = query["_links"]
    group_by = links.get("groupBy") or {}
    return {
        "id": query["id"],
        "name": query["name"],
        "project": ref_of_link(links.get("project")),
        "public": query["public"],
        "owner": ref_of_link(links.get("user")),
        "group_by": group_by.get("title") or None,
        "filters": [_filter(item) for item in query["filters"]],
    }


def saved_query_list(
    queries: Sequence[Query],
    offset: int,
    *,
    total: int,
    view_types: Mapping[int, str],
    project_id: int | None,
    left_out: int,
) -> SavedQueryList:
    """The page of saved queries from ``offset`` on, of ``total``, with the
    type of each one's view, by query ID; ``left_out``: how many queries
    aren't saved views."""
    page = page_of_window(
        {"total": total, "_embedded": {"elements": list(queries)}}, offset
    )
    notices = []
    if left_out:
        what = (
            "1 query that isn't a saved view is"
            if left_out == 1
            else f"{left_out} queries that aren't saved views are"
        )
        notices.append(
            Notice(
                code="unsaved_left_out",
                field="items",
                message=f"{what} left out: a board's columns, for example, or "
                "tables embedded in a page. OpenProject doesn't list them "
                "either.",
            )
        )
    return SavedQueryList(
        project_id=project_id,
        items=[
            SavedQueryItem(**_fields(query), kind=kind(view_types.get(query["id"])))
            for query in queries
        ],
        page=page,
        notices=notices,
    )


def _sums(sums: WorkSums | None) -> QuerySums | None:
    if sums is None:
        return None
    return QuerySums(
        estimated_hours=hours_of(sums.get("estimatedTime")),
        remaining_hours=hours_of(sums.get("remainingTime")),
        story_points=sums.get("storyPoints"),
    )


def _group_value(group: QueryGroup) -> Ref | list[Ref] | bool | str | None:
    """What a group's work packages share, as ``FieldValue`` types a value.

    OpenProject 15-18 link it by ID when it is a resource. Only a field that
    takes several values (target versions, a multi-value custom field) sends a
    title in each link; for the others the name is the group's ``value``
    (aggregation_group.rb)."""
    value = group["value"]
    if value is None or isinstance(value, bool):
        return value
    links = (group.get("_links") or {}).get("valueLink") or []
    links = [link for link in links if link.get("href")]
    if not links:
        return str(value)
    if any("title" in link for link in links):
        return [ref for link in links if (ref := ref_of_link(link)) is not None]
    return Ref(id=id_of_href(links[0]["href"]), name=str(value))


def _group(group: QueryGroup) -> QueryGroupResult:
    return QueryGroupResult(
        value=_group_value(group),
        count=group["count"],
        sums=_sums(group.get("sums")),
    )


def query_run(
    query: Query,
    work_packages: Collection[WorkPackage],
    offset: int,
    *,
    reachable: int,
    closed: Mapping[int, bool],
) -> QueryRun:
    """The page of ``work_packages`` the query finds from ``offset`` on, of
    which paging reaches only the first ``reachable``."""
    results = query["_embedded"]["results"]
    page = page_of_window(work_packages, offset)
    notices = []
    total = page.total or 0
    if reachable < total:
        end = offset + page.count
        page = page.model_copy(
            update={
                "next_offset": end if page.count and end < reachable else None,
                "truncated": True,
            }
        )
        notices.append(
            Notice(
                code="manual_order_cut",
                field="items",
                message="This query is in an order set by hand, and OpenProject "
                f"gives only its first {reachable} of {total} work packages. "
                "list_work_packages can find others, in another order, as far "
                "as its filters can match this query's; it leaves closed ones "
                "out unless active_only=false.",
            )
        )
    groups = results.get("groups") or []
    if len(groups) > MAX_GROUPS:
        notices.append(
            Notice(
                code="groups_cut",
                field="groups",
                message=f"Only the first {MAX_GROUPS} of {len(groups)} groups are "
                "listed.",
            )
        )
    return QueryRun(
        query=SavedQuery(**_fields(query)),
        groups=[_group(group) for group in groups[:MAX_GROUPS]],
        sums=_sums(results.get("totalSums")),
        items=[
            work_package_item(wp, closed=closed)
            for wp in work_packages["_embedded"]["elements"]
        ],
        page=page,
        notices=notices,
    )
