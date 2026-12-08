"""Sprint and backlog management tools (OpenProject 17.3+).

Read-only tools over the sprint API. Sprints require the Backlogs module; on
projects without it these tools simply return an empty result. Story points are
intentionally not surfaced: OpenProject 17.5 does not expose them through the
API v3 (no storyPoints attribute or filter), so any total would be meaningless.
"""

from typing import Annotated, Any, Literal

from pydantic import BeforeValidator, Field

from openproject_mcp import compat
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.params import READ_ONLY, IdList
from openproject_mcp.registry import Area
from openproject_mcp.services import sprints as sprint_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.utils.formatting import (
    format_backlog_work_packages,
    format_sprint_detail,
    format_sprint_list,
    format_sprint_work_packages,
    sprint_scan_note,
    sprint_status,
)
from openproject_mcp.utils.paging import MAX_PAGE_SIZE, check_paging, fetch_window

AREA = Area("sprints", "Sprints and backlog (OpenProject 17.3+)")

# The schema's form of sprint_queries.STATUSES (a test checks they match).
SprintStatus = Literal["in_planning", "active", "completed"]

# Filtering by status reads every sprint, up to this many, and filters here.
# OpenProject 17.4 added a `status` filter to its sprint query
# (modules/backlogs/app/models/queries/sprints.rb); 17.3 has none. The filter
# is not in OpenProject's API docs and no contract fixture records it, so until
# it is checked against a live server the scan is used on every version.
_ALL_SPRINTS_CAP = 1000
_ALL_SPRINTS_PAGE = 100


def _status_arg(value: Any) -> Any:
    """Schema validation: accept the spellings sprint_queries.normalize_status
    accepts ('Active', 'In planning', 'in-planning') for the enum values."""
    return sprint_queries.normalize_status(value) if isinstance(value, str) else value


async def _all_sprints(client: Any, project_id: int | None) -> dict[str, Any]:
    """Every sprint (up to _ALL_SPRINTS_CAP), following the API's pagination.

    Returns a collection dict: ``_embedded.elements``, ``total`` (the API's
    count) and ``count`` (fetched). ``count`` is lower than ``total`` at the
    cap, or when the scan stopped early: a page came back empty or with
    nothing new (an ignored offset, or sprints removed while paging).
    """
    sprints: list[dict[str, Any]] = []
    seen: set[Any] = set()
    total: int | None = None
    page = 1  # OpenProject's offset is a 1-based page number
    while True:
        result = await client.get_sprints(
            project_id=project_id, offset=page, page_size=_ALL_SPRINTS_PAGE
        )
        batch = (result.get("_embedded") or {}).get("elements") or []
        if total is None:
            total = result.get("total", len(batch))
        new = [s for s in batch if s.get("id") is None or s.get("id") not in seen]
        seen.update(s.get("id") for s in new if s.get("id") is not None)
        sprints.extend(new)
        # Stop on an empty page, a page with nothing new (offset ignored), or
        # once the collection or the cap is reached.
        if not new or len(sprints) >= min(total, _ALL_SPRINTS_CAP):
            break
        page += 1
    sprints = sprints[:_ALL_SPRINTS_CAP]
    return {
        "_embedded": {"elements": sprints},
        "total": max(total or 0, len(sprints)),
        "count": len(sprints),
    }


@AREA.tool(annotations=READ_ONLY, requires="sprints")
async def list_sprints(
    project_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Only sprints of this project (ID; see list_projects). "
            "Omitted: every sprint you can see.",
        ),
    ] = None,
    status: Annotated[
        SprintStatus | None,
        BeforeValidator(_status_arg),
        Field(
            description="Only sprints with this status. Case is ignored, and "
            "spaces or hyphens count as underscores ('In planning' = "
            "'in-planning' = 'in_planning'). Omitted: "
            "every status.",
        ),
    ] = None,
    offset: Annotated[
        int,
        Field(
            ge=0,
            description="0-based index of the first sprint to return (counted "
            "after the status filter); the result says which offset is next.",
        ),
    ] = 0,
    page_size: Annotated[
        int, Field(ge=1, le=100, description="Maximum sprints to return (1-100).")
    ] = 25,
    client: OpenProjectClient = CLIENT,
) -> str:
    """List sprints, optionally of one project and with one status.

    Requires the Backlogs module (OpenProject 17.3+); projects without it return
    no sprints.

    Args:
        project_id: Optional project ID. If omitted, lists all visible sprints.
        status: Optional status filter: 'in_planning', 'active', or 'completed'.
        offset: 0-based index of the first sprint, after the status filter
            (default: 0).
        page_size: Results per page (default: 25, max: 100).

    Returns:
        Formatted list of sprints with status, dates, and project.

    Examples:
        Active sprints in project #5: {"project_id": 5, "status": "active"}
        All sprints: {}
    """
    wanted = None if status is None else sprint_queries.status_value(status)
    check_paging(offset=offset, page_size=page_size, most=MAX_PAGE_SIZE)

    warning = ""
    at_least = False
    if wanted is None:
        result = await fetch_window(
            lambda page, size: client.get_sprints(
                project_id=project_id, offset=page, page_size=size
            ),
            offset,
            page_size,
        )
        sprints = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", len(sprints))
    else:
        # No server-side status filter is used (see _ALL_SPRINTS_CAP):
        # read them all, filter, then cut the requested window. Filtering
        # one fetched page missed the matches on the other pages.
        everything = await _all_sprints(client, project_id)
        matching = [
            s for s in everything["_embedded"]["elements"] if sprint_status(s) == wanted
        ]
        sprints = matching[offset : offset + page_size]
        total = len(matching)
        # Fewer scanned than reported (the cap, or a scan that stopped
        # early): total counts the matches among the sprints scanned only,
        # so it is a lower bound (#357).
        scanned, reported = everything["count"], everything["total"]
        at_least = scanned < reported
        if at_least:
            warning = sprint_scan_note(
                scanned=scanned,
                reported=reported,
                wanted=wanted,
                total=total,
                capped=scanned >= _ALL_SPRINTS_CAP,
                narrow=not project_id,
            )

    return format_sprint_list(
        sprints,
        project_id=project_id,
        status=status,
        offset=offset,
        total=total,
        at_least=at_least,
        warning=warning,
    )


@AREA.tool(annotations=READ_ONLY, requires="sprints", failing="get sprint #{sprint_id}")
async def get_sprint(
    sprint_id: Annotated[int, Field(gt=0, description="Sprint ID (see list_sprints).")],
    client: OpenProjectClient = CLIENT,
) -> str:
    """Get details of a single sprint by ID.

    Args:
        sprint_id: Sprint ID (see list_sprints).

    Returns:
        Full sprint details including status, dates, and project.
    """
    return format_sprint_detail(await client.get_sprint(sprint_id))


@AREA.tool(annotations=READ_ONLY, requires="sprints")
async def list_sprint_work_packages(
    sprint_id: Annotated[int, Field(gt=0, description="Sprint ID (see list_sprints).")],
    project_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Only work packages of this project and its "
            "subprojects (ID; see list_projects). Omitted: every project.",
        ),
    ] = None,
    active_only: Annotated[
        bool,
        Field(
            description="True: only open work packages (status not closed). "
            "False: open and closed."
        ),
    ] = False,
    page_size: Annotated[
        int,
        Field(
            ge=1,
            le=100,
            description="Maximum work packages to return (1-100). Only the "
            "first page is returned; the result says when there are more.",
        ),
    ] = 50,
    client: OpenProjectClient = CLIENT,
) -> str:
    """List the work packages assigned to a sprint.

    Args:
        sprint_id: Sprint ID (see list_sprints).
        project_id: Optional project ID to narrow the search.
        active_only: If True, only open (non-closed) work packages
            (default: False).
        page_size: Maximum work packages returned (default: 50, max: 100).

    Returns:
        Formatted list of the sprint's work packages.
    """
    check_paging(page_size=page_size, most=MAX_PAGE_SIZE)

    filters = sprint_queries.sprint_work_package_filters(sprint_id, active_only)

    result = await client.get_work_packages(
        project_id=project_id,
        filters=encode(filters),
        page_size=page_size,
        scope=await compat.project_scope(client),
    )
    work_packages = result.get("_embedded", {}).get("elements", [])
    total = result.get("total", len(work_packages))

    return format_sprint_work_packages(work_packages, sprint_id=sprint_id, total=total)


@AREA.tool(annotations=READ_ONLY, requires="sprints", failing="list backlog")
async def list_backlog_work_packages(
    project_id: Annotated[
        int,
        Field(
            gt=0, description="Project whose backlog to list (ID; see list_projects)."
        ),
    ],
    type_ids: Annotated[
        IdList,
        Field(
            description="Only these types (IDs; see list_types). Omitted or "
            "empty: every type."
        ),
    ] = None,
    priority_ids: Annotated[
        IdList,
        Field(
            description="Only these priorities (IDs; see list_priorities). "
            "Omitted or empty: every priority."
        ),
    ] = None,
    active_only: Annotated[
        bool,
        Field(
            description="True: only open work packages (status not closed). "
            "False: open and closed."
        ),
    ] = True,
    page_size: Annotated[
        int,
        Field(
            ge=1,
            le=100,
            description="Maximum work packages to return (1-100). Only the "
            "first page is returned; the result says when there are more.",
        ),
    ] = 50,
    client: OpenProjectClient = CLIENT,
) -> str:
    """List the work packages in a project's product backlog (in no sprint).

    Args:
        project_id: Project ID to list the backlog for.
        type_ids: Type IDs, as a list (e.g. [3, 4]).
        priority_ids: Priority IDs, as a list (e.g. [3, 4]).
        active_only: If True, only open work packages (default: True).
        page_size: Maximum work packages returned (default: 50, max: 100).

    Returns:
        Formatted backlog list (work packages with no sprint).
    """
    check_paging(page_size=page_size, most=MAX_PAGE_SIZE)

    filters = sprint_queries.backlog_filters(active_only, type_ids, priority_ids)

    result = await client.get_work_packages(
        project_id=project_id,
        filters=encode(filters),
        page_size=page_size,
        scope=await compat.project_scope(client),
    )
    work_packages = result.get("_embedded", {}).get("elements", [])
    total = result.get("total", len(work_packages))

    return format_backlog_work_packages(
        work_packages, project_id=project_id, total=total
    )
