"""Sprint and backlog management tools (OpenProject 17.3+).

Read-only tools over the sprint API. Sprints require the Backlogs module; on
projects without it these tools simply return an empty result. Story points are
intentionally not surfaced: OpenProject 17.5 does not expose them through the
API v3 (no storyPoints attribute or filter), so any total would be meaningless.
"""

from typing import Annotated, Any, Literal, get_args

from pydantic import BeforeValidator, Field

from openproject_mcp import compat
from openproject_mcp.deps import get_client
from openproject_mcp.params import READ_ONLY, IdList
from openproject_mcp.registry import Area
from openproject_mcp.services import sprints as sprint_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import UNAVAILABLE, failure, invalid_input, tool_error
from openproject_mcp.utils.formatting import format_work_package_list
from openproject_mcp.utils.paging import fetch_window, pagination_footer

AREA = Area("sprints", "Sprints and backlog (OpenProject 17.3+)")

SprintStatus = Literal["in_planning", "active", "completed"]
_STATUS_ICONS = {"in_planning": "📋", "active": "🟢", "completed": "✅"}
_VALID_STATUS = set(get_args(SprintStatus))

# Filtering by status reads every sprint, up to this many, and filters here.
# OpenProject 17.4 added a `status` filter to its sprint query
# (modules/backlogs/app/models/queries/sprints.rb); 17.3 has none. The filter
# is not in OpenProject's API docs and no contract fixture records it, so until
# it is checked against a live server the scan is used on every version.
_ALL_SPRINTS_CAP = 1000
_ALL_SPRINTS_PAGE = 100


def _norm_status(value: str | None) -> str:
    """Normalise a status label to the enum form ('In planning' -> 'in_planning')."""
    return (value or "").strip().lower().replace(" ", "_").replace("-", "_")


def _status_arg(value: Any) -> Any:
    """Schema validation: accept the spellings _norm_status accepts ('Active',
    'In planning', 'in-planning') for the enum values."""
    return _norm_status(value) if isinstance(value, str) else value


def _sprint_status(sprint: dict[str, Any]) -> str:
    """Read a sprint's status.

    The API exposes status via ``_links.status`` (title), not a top-level field.
    """
    status = sprint.get("status")
    if not status:
        status = sprint.get("_links", {}).get("status", {}).get("title", "")
    return _norm_status(status) or "unknown"


def _format_sprint(sprint: dict[str, Any]) -> str:
    """Format a single sprint for display."""
    sid = sprint.get("id", "N/A")
    name = sprint.get("name", "Unnamed")
    status = _sprint_status(sprint)
    icon = _STATUS_ICONS.get(status, "❓")
    start = sprint.get("startDate")
    finish = sprint.get("finishDate")
    project = sprint.get("_links", {}).get("definingWorkspace", {}).get("title", "")

    text = f"{icon} **{name}** (ID: {sid})\n"
    text += f"  Status: {status}\n"
    if project:
        text += f"  Project: {project}\n"
    # OpenProject always sends both dates, null when unset. Only an active
    # sprint must have them: one in planning, or a completed one (such as a
    # closed version migrated to a sprint in 17.3), may lack either (#357).
    # No dates: no line. One date: the other is "not set".
    if start or finish:
        text += f"  Dates: {start or 'not set'} → {finish or 'not set'}\n"
    return text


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


@AREA.tool(annotations=READ_ONLY)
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
    try:
        if status is not None and _norm_status(status) not in _VALID_STATUS:
            allowed = ", ".join(sorted(_VALID_STATUS))
            raise invalid_input(f"Invalid status '{status}'. Must be one of: {allowed}")
        if offset < 0:
            raise invalid_input("offset must be >= 0")
        if page_size < 1 or page_size > 100:
            raise invalid_input("page_size must be between 1 and 100")

        client = get_client()
        await compat.require(client, "sprints")
        warning = ""
        at_least = False
        if status is None:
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
            wanted = _norm_status(status)
            matching = [
                s
                for s in everything["_embedded"]["elements"]
                if _sprint_status(s) == wanted
            ]
            sprints = matching[offset : offset + page_size]
            total = len(matching)
            # Fewer scanned than reported (the cap, or a scan that stopped
            # early): total counts the matches among the sprints scanned only,
            # so it is a lower bound (#357). Only the cap is the safety limit,
            # and only then does narrowing to a project help.
            scanned, reported = everything["count"], everything["total"]
            at_least = scanned < reported
            if at_least:
                capped = scanned >= _ALL_SPRINTS_CAP
                why = "safety limit" if capped else "the server returned no more"
                narrow = (
                    " Pass project_id to narrow the search."
                    if capped and not project_id
                    else ""
                )
                warning = (
                    f"⚠️ Only the first {scanned} of {reported} sprints were "
                    f"checked for status '{wanted}' ({why}); {total} of "
                    f"them have it.{narrow}\n\n"
                )

        footer = pagination_footer(offset, len(sprints), total, at_least=at_least)
        if not sprints:
            scope = f"project #{project_id}" if project_id else "all projects"
            note = f" with status '{status}'" if status else ""
            return f"{warning}No sprints found for {scope}{note}.{footer}"

        scope_label = f"Project #{project_id}" if project_id else "All Projects"
        status_label = f" ({status})" if status else ""
        text = (
            f"{warning}🏃 **Sprints — {scope_label}{status_label}** "
            f"({len(sprints)} shown)\n\n"
        )
        for sprint in sprints:
            text += _format_sprint(sprint) + "\n"
        return text + footer

    except compat.FeatureUnavailable as e:
        raise tool_error(e, str(e)) from e
    except Exception as e:
        if explained := await compat.explain_unavailable(get_client(), "sprints", e):
            raise failure(UNAVAILABLE, explained) from e
        raise tool_error(e, f"Failed to list sprints: {str(e)}") from e


@AREA.tool(annotations=READ_ONLY)
async def get_sprint(
    sprint_id: Annotated[int, Field(gt=0, description="Sprint ID (see list_sprints).")],
) -> str:
    """Get details of a single sprint by ID.

    Args:
        sprint_id: Sprint ID (see list_sprints).

    Returns:
        Full sprint details including status, dates, and project.
    """
    try:
        client = get_client()
        await compat.require(client, "sprints")
        sprint = await client.get_sprint(sprint_id)

        text = "🏃 **Sprint Details**\n\n"
        text += _format_sprint(sprint)
        text += f"\n**Created**: {sprint.get('createdAt', 'N/A')}\n"
        text += f"**Updated**: {sprint.get('updatedAt', 'N/A')}\n"
        return text

    except compat.FeatureUnavailable as e:
        raise tool_error(e, str(e)) from e
    except Exception as e:
        if explained := await compat.explain_unavailable(get_client(), "sprints", e):
            raise failure(UNAVAILABLE, explained) from e
        raise tool_error(e, f"Failed to get sprint #{sprint_id}: {str(e)}") from e


@AREA.tool(annotations=READ_ONLY)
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
    try:
        if page_size < 1 or page_size > 100:
            raise invalid_input("page_size must be between 1 and 100")

        client = get_client()
        await compat.require(client, "sprints")
        filters = sprint_queries.sprint_work_package_filters(sprint_id, active_only)

        result = await client.get_work_packages(
            project_id=project_id,
            filters=encode(filters),
            page_size=page_size,
            scope=await compat.project_scope(client),
        )
        work_packages = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", len(work_packages))

        if not work_packages:
            return f"No work packages found in sprint #{sprint_id}."

        text = format_work_package_list(
            work_packages,
            heading=f"📋 **Sprint #{sprint_id} Work Packages**: {total} work package(s)",
        )
        if total > page_size:
            text += f"\n📄 Showing first {page_size} of {total}.\n"
        return text

    except compat.FeatureUnavailable as e:
        raise tool_error(e, str(e)) from e
    except Exception as e:
        if explained := await compat.explain_unavailable(get_client(), "sprints", e):
            raise failure(UNAVAILABLE, explained) from e
        raise tool_error(e, f"Failed to list sprint work packages: {str(e)}") from e


@AREA.tool(annotations=READ_ONLY)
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
    try:
        if page_size < 1 or page_size > 100:
            raise invalid_input("page_size must be between 1 and 100")

        client = get_client()
        await compat.require(client, "sprints")
        filters = sprint_queries.backlog_filters(active_only, type_ids, priority_ids)

        result = await client.get_work_packages(
            project_id=project_id,
            filters=encode(filters),
            page_size=page_size,
            scope=await compat.project_scope(client),
        )
        work_packages = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", len(work_packages))

        if not work_packages:
            return f"Product backlog for project #{project_id} is empty."

        text = format_work_package_list(
            work_packages,
            heading=f"📥 **Product Backlog — Project #{project_id}**: "
            f"{total} work package(s)",
        )
        if total > page_size:
            text += f"\n📄 Showing first {page_size} of {total}.\n"
        return text

    except compat.FeatureUnavailable as e:
        raise tool_error(e, str(e)) from e
    except Exception as e:
        if explained := await compat.explain_unavailable(get_client(), "sprints", e):
            raise failure(UNAVAILABLE, explained) from e
        raise tool_error(e, f"Failed to list backlog: {str(e)}") from e
