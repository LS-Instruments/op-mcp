"""Sprint and backlog management tools (OpenProject 17.3+).

Read-only tools over the sprint API. Sprints require the Backlogs module; on
projects without it these tools simply return an empty result.

Some sprint facts OpenProject's API v3 sends aren't published yet: a work
package's ``storyPoints``, when its project has the Backlogs module and its
type has the attribute, and its ``sprint`` link, from 17.4 (on 17.3 only with
the scrum-projects feature flag); from 17.9 a sprint's ``startedAt`` and
``completedAt`` (modules/backlogs: patches/api/work_package_representer.rb and
api/v3/sprints/sprint_representer.rb; recorded on 17.9.10 and 18.0.1).
Adding them later is a minor change.
"""

from typing import Annotated, Any, Literal, cast

from pydantic import BeforeValidator, Field

from openproject_mcp import compat
from openproject_mcp.api.types import Collection, Sprint
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import page_of_window
from openproject_mcp.mapping import sprints as sprints_mapping
from openproject_mcp.params import READ_ONLY, IdList
from openproject_mcp.registry import Area
from openproject_mcp.results.sprints import (
    BacklogWorkPackageList,
    SprintList,
    SprintWorkPackageList,
)
from openproject_mcp.results.sprints import Sprint as SprintResult
from openproject_mcp.services import sprints as sprint_queries
from openproject_mcp.services import statuses as status_queries
from openproject_mcp.services.filters import encode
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
) -> SprintList:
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
        The sprints, a page at a time, each with its status, dates and
        project.

    Examples:
        Active sprints in project #5: {"project_id": 5, "status": "active"}
        All sprints: {}
    """
    wanted = None if status is None else sprint_queries.status_value(status)
    check_paging(offset=offset, page_size=page_size, most=MAX_PAGE_SIZE)

    notices = []
    if wanted is None:
        result = await fetch_window(
            lambda page, size: client.get_sprints(
                project_id=project_id, offset=page, page_size=size
            ),
            offset,
            page_size,
        )
        # fetch_window keeps the collection's shape: a window of sprints.
        window = cast(Collection[Sprint], result)
        sprints = list((window.get("_embedded") or {}).get("elements") or [])
        page = page_of_window(window, offset)
    else:
        # No server-side status filter is used (see _ALL_SPRINTS_CAP):
        # read them all, filter, then cut the requested window. Filtering
        # one fetched page missed the matches on the other pages.
        everything = await _all_sprints(client, project_id)
        matching = [
            s
            for s in everything["_embedded"]["elements"]
            if sprints_mapping.status_of(s) == wanted
        ]
        sprints = matching[offset : offset + page_size]
        total = len(matching)
        # Fewer scanned than reported (the cap, or a scan that stopped
        # early): total counts the matches among the sprints scanned only,
        # so it is a lower bound (#357).
        scanned, reported = everything["count"], everything["total"]
        capped = scanned >= _ALL_SPRINTS_CAP
        complete = scanned >= reported
        if not complete:
            notices.append(
                sprints_mapping.scan_notice(
                    scanned=scanned,
                    reported=reported,
                    wanted=wanted,
                    total=total,
                    capped=capped,
                    narrow=not project_id,
                )
            )
        page = sprints_mapping.page_of_matches(
            offset, len(sprints), total, complete=complete, capped=capped
        )

    return sprints_mapping.sprint_list(
        sprints, page, project_id=project_id, status=wanted, notices=notices
    )


@AREA.tool(annotations=READ_ONLY, requires="sprints", failing="get sprint #{sprint_id}")
async def get_sprint(
    sprint_id: Annotated[int, Field(gt=0, description="Sprint ID (see list_sprints).")],
    client: OpenProjectClient = CLIENT,
) -> SprintResult:
    """Get details of a single sprint by ID.

    Args:
        sprint_id: Sprint ID (see list_sprints).

    Returns:
        The sprint's details: its status, dates and project, and when it was
        created and last changed.
    """
    return sprints_mapping.sprint(await client.get_sprint(sprint_id))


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
) -> SprintWorkPackageList:
    """List the work packages assigned to a sprint.

    Args:
        sprint_id: Sprint ID (see list_sprints).
        project_id: Optional project ID to narrow the search.
        active_only: If True, only open (non-closed) work packages
            (default: False).
        page_size: Maximum work packages returned (default: 50, max: 100).

    Returns:
        The first page of the sprint's work packages, and how many there are.
    """
    check_paging(page_size=page_size, most=MAX_PAGE_SIZE)

    filters = sprint_queries.sprint_work_package_filters(sprint_id, active_only)

    result = await client.get_work_packages(
        project_id=project_id,
        filters=encode(filters),
        page_size=page_size,
        scope=await compat.project_scope(client),
    )
    return sprints_mapping.sprint_work_package_list(
        result,
        sprint_id,
        closed=await status_queries.closed_statuses_in(client, result),
    )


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
) -> BacklogWorkPackageList:
    """List the work packages in a project's product backlog (in no sprint).

    Args:
        project_id: Project ID to list the backlog for.
        type_ids: Type IDs, as a list (e.g. [3, 4]).
        priority_ids: Priority IDs, as a list (e.g. [3, 4]).
        active_only: If True, only open work packages (default: True).
        page_size: Maximum work packages returned (default: 50, max: 100).

    Returns:
        The first page of the backlog (work packages in no sprint), and how
        many there are.
    """
    check_paging(page_size=page_size, most=MAX_PAGE_SIZE)

    filters = sprint_queries.backlog_filters(active_only, type_ids, priority_ids)

    result = await client.get_work_packages(
        project_id=project_id,
        filters=encode(filters),
        page_size=page_size,
        scope=await compat.project_scope(client),
    )
    return sprints_mapping.backlog_work_package_list(
        result,
        project_id,
        closed=await status_queries.closed_statuses_in(client, result),
    )
