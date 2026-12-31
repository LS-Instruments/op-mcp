"""The Markdown of the saved-query results (tools/queries.py, #54).

A query gives where it is saved, who can use it, whose it is and its filters
in words, so two of the same name read apart. A run starts with the same lines,
then the groups and the sums, which cover every page, then the work packages as
every list prints them.
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    list_value,
    notices_block,
    pagination_footer,
    truncation_warning,
)
from openproject_mcp.presentation.work_packages import (
    HIDDEN_USER,
    WORK_PACKAGE,
    WORK_PACKAGES,
    list_end,
    work_package_list,
)
from openproject_mcp.results import Ref
from openproject_mcp.results.queries import (
    QueryFilter,
    QueryGroup,
    QueryRun,
    QuerySums,
    SavedQuery,
    SavedQueryItem,
    SavedQueryList,
)

SAVED_QUERIES = "saved queries"
SAVED_QUERY = "saved query"
HIDDEN_PROJECT = "hidden (a project you can't see)"
NO_FILTERS = "none (every work package, open and closed)"


def _reference(ref: Ref, hidden: str) -> str:
    if ref.id is None and ref.name is None:
        return hidden
    name = list_value(ref.name or "Unknown")
    return name if ref.id is None else f"{name} (ID: {ref.id})"


def _filter(item: QueryFilter) -> str:
    words = [list_value(item.name), list_value(item.operator)]
    if item.values:
        words.append(", ".join(list_value(value) for value in item.values))
    return " ".join(words)


def _query(query: SavedQuery) -> str:
    """A saved query's lines, after its name."""
    project = (
        "none (covers every project)"
        if query.project is None
        else _reference(query.project, HIDDEN_PROJECT)
    )
    owner = "not known" if query.owner is None else _reference(query.owner, HIDDEN_USER)
    text = f"  Project: {project}\n"
    text += f"  Visible to: {'everyone (public)' if query.public else 'its owner only (private)'}\n"
    text += f"  Owner: {owner}\n"
    if isinstance(query, SavedQueryItem):
        text += f"  Kind: {query.kind or 'not known'}\n"
    filters = "; ".join(_filter(item) for item in query.filters) or NO_FILTERS
    text += f"  Filters: {filters}\n"
    if query.group_by is not None:
        text += f"  Grouped by: {list_value(query.group_by)}\n"
    return text


@render.register
def _(result: SavedQueryList) -> str:
    where = f" in project #{result.project_id}" if result.project_id else ""
    end = pagination_footer(
        result.page, SAVED_QUERIES, singular=SAVED_QUERY
    ) + notices_block(result.notices)
    if not result.items:
        return f"No saved queries found{where} that this API key can see.\n{end}"
    hint = "" if result.project_id else "Pass project_id to list one project's."
    text = f"✅ **Saved queries{where}:**\n\n"
    text += truncation_warning(result.page, SAVED_QUERIES, hint)
    for item in result.items:
        text += f"- **{list_value(item.name)}** (ID: {item.id})\n{_query(item)}"
    return text + end


def _hours(hours: float | None) -> str:
    return "not set" if hours is None else f"{hours!r} h"


def _sums(sums: QuerySums) -> str:
    points = "not set" if sums.story_points is None else sums.story_points
    return (
        f"work {_hours(sums.estimated_hours)}, remaining work "
        f"{_hours(sums.remaining_hours)}, story points {points}"
    )


def _group(group: QueryGroup) -> str:
    value = "(no value)" if group.value is None else list_value(group.value)
    noun = WORK_PACKAGE if group.count == 1 else WORK_PACKAGES
    sums = "" if group.sums is None else f"; {_sums(group.sums)}"
    return f"- {value}: {group.count} {noun}{sums}\n"


@render.register
def _(result: QueryRun) -> str:
    query = result.query
    text = f"🔎 **{list_value(query.name)}** (saved query, ID: {query.id})\n"
    text += _query(query)
    if result.groups:
        text += "\n**Groups, over all pages:**\n"
        text += "".join(_group(group) for group in result.groups)
    if result.sums is not None:
        text += f"\n**Sums, over all pages:** {_sums(result.sums)}\n"
    text += "\n" + work_package_list(result.items, result.page)
    return text + list_end(result.page, result.notices)
