"""Weekly report generation tools."""

import logging
from datetime import date, datetime, timedelta
from typing import Annotated, Any

from pydantic import Field

from openproject_mcp.params import READ_ONLY
from openproject_mcp.server import get_client, mcp
from openproject_mcp.services import reports as report_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import invalid_input, tool_error
from openproject_mcp.utils.paging import truncation_warning
from openproject_mcp.utils.report_formatter import (
    format_weekly_report_markdown,
    linked_name,
)

logger = logging.getLogger(__name__)

# #225: the tool goes away in 1.1.0 (#224); every report says so first.
DEPRECATION_NOTE = (
    "> ⚠️ **Deprecated:** `generate_weekly_report` will be removed in op-mcp 1.1.0. "
    "Use the work package, time entry and version tools to gather the facts "
    "for a report instead.\n\n"
)

CLOSED_STATUS_KEYWORDS = ("closed", "done", "resolved", "completed", "finished")


def _timestamp(value: str) -> datetime:
    """An OpenProject timestamp ("2026-12-06T13:00:00Z") as a naive UTC datetime."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)


def _relevant_work_packages(
    work_packages: list[Any], from_dt: datetime, to_dt: datetime
) -> list[Any]:
    """The work packages relevant to the report range from_dt..to_dt (whole days).

    A work package is relevant if it was updated or created in the range, or if
    it has a closed status and was updated within the 30 days up to the end of
    the range (or has a closing date in the range). The range covers all of its
    last day: to_dt is that day's midnight, so the bound is the next midnight
    (#90).
    """
    end = to_dt + timedelta(days=1)
    recent_closed_from = to_dt - timedelta(days=30)
    relevant = []
    for wp in work_packages:
        updated_at = wp.get("updatedAt", "")
        created_at = wp.get("createdAt", "")
        status_name = linked_name(wp, "status").lower()
        is_closed_status = any(
            keyword in status_name for keyword in CLOSED_STATUS_KEYWORDS
        )
        try:
            # "or" short-circuits like the elif chain it replaces: a date is
            # only parsed when the checks before it didn't already decide.
            if (updated_at and from_dt <= _timestamp(updated_at) < end) or (
                created_at and from_dt <= _timestamp(created_at) < end
            ):
                relevant.append(wp)  # updated or created in the range
            elif is_closed_status:
                closed_on = wp.get("closedOn", "") or wp.get("closedAt", "")
                if (
                    updated_at and recent_closed_from <= _timestamp(updated_at) < end
                ) or (closed_on and from_dt <= _timestamp(closed_on) < end):
                    relevant.append(wp)  # closed: updated lately, or closed in range
        except (ValueError, TypeError, AttributeError) as e:
            # Unparseable dates: keep closed work packages rather than lose them.
            logger.warning(f"Failed to parse dates for WP #{wp.get('id')}: {e}")
            if is_closed_status:
                relevant.append(wp)
    return relevant


async def _fetch_all_project_work_packages(client: Any, project_id: int) -> list[Any]:
    """Fetch ALL work packages for a project without date filters.

    This helper function retrieves the complete set of work packages for a project
    to ensure we don't miss any closed/completed tasks. The filtering by date
    relevance is done client-side after fetching.

    IMPORTANT: Uses status operator "*" to fetch BOTH open AND closed work packages.
    Without this filter, OpenProject API defaults to returning only open work packages!

    Args:
        client: OpenProject client instance
        project_id: Project ID to fetch work packages for

    Returns:
        List of all work packages for the project (open + closed)
    """
    all_work_packages = []
    page_size = 500
    page = 1  # OpenProject's `offset` is a 1-based page number, not an item index

    # Every status, open and closed (the report filters by date itself)
    filters_json = encode(report_queries.ALL_WORK_PACKAGES)

    while True:
        # Fetch work packages with status="*" filter to include closed tasks
        wp_result = await client.get_work_packages(
            project_id=project_id,
            filters=filters_json,
            offset=page,
            page_size=page_size,
        )

        elements = wp_result.get("_embedded", {}).get("elements", [])
        if not elements:
            break

        all_work_packages.extend(elements)

        # Check if there are more pages
        total = wp_result.get("total", 0)
        if len(all_work_packages) >= total:
            break

        page += 1

    return all_work_packages


async def _generate_weekly_report_impl(
    project_id: Annotated[
        int, Field(description="Project ID to generate report for", gt=0)
    ],
    from_date: Annotated[str, Field(description="Report start date (YYYY-MM-DD)")],
    to_date: Annotated[str, Field(description="Report end date (YYYY-MM-DD)")],
    sprint_goal: Annotated[
        str | None, Field(description="Optional sprint goal text")
    ] = None,
    team_name: Annotated[
        str | None, Field(description="Optional team/squad name")
    ] = None,
) -> str:
    """Internal implementation of weekly report generation.

    This function does the actual work of generating the report.
    It is called by the @mcp.tool wrapper.
    """
    try:
        client = get_client()

        # Validate date format
        try:
            from_dt = datetime.strptime(from_date, "%Y-%m-%d")
            to_dt = datetime.strptime(to_date, "%Y-%m-%d")
        except ValueError:
            raise invalid_input("Invalid date format. Use YYYY-MM-DD") from None

        if from_dt > to_dt:
            raise invalid_input("from_date must be before or equal to to_date")

        # Collect all data in parallel (async)
        # 1. Get project info
        project = await client.get_project(project_id)

        # 2. Get work packages - FETCH ALL PROJECT WPs WITHOUT DATE FILTER
        # IMPORTANT: We fetch ALL work packages for the project to ensure we don't miss
        # closed/completed tasks. OpenProject API v3 has NO closedAt filter, and using
        # updatedAt filter misses tasks that were closed but not updated during the week.
        #
        # Strategy: Fetch everything, then filter client-side for relevance
        logger.info(f"Fetching all work packages for project {project_id}")
        all_work_packages = await _fetch_all_project_work_packages(client, project_id)
        logger.info(f"Total work packages fetched: {len(all_work_packages)}")

        work_packages = _relevant_work_packages(all_work_packages, from_dt, to_dt)

        logger.info(f"Relevant work packages after filtering: {len(work_packages)}")
        logger.info("  - Breakdown by status:")
        status_counts: dict[str, int] = {}
        for wp in work_packages:
            status = linked_name(wp, "status", "Unknown")
            status_counts[status] = status_counts.get(status, 0) + 1
        for status, count in status_counts.items():
            logger.info(f"    {status}: {count}")

        # 3. Get project members
        members_result = await client.get_memberships(project_id=project_id)
        members = members_result.get("_embedded", {}).get("elements", [])

        # 4. Get time entries within date range
        time_filters = encode(
            report_queries.time_entry_filters(project_id, from_date, to_date)
        )

        te_result = await client.get_time_entries(filters=time_filters)
        time_entries = te_result.get("_embedded", {}).get("elements", [])

        # 5. Relations are not loaded: detect_blockers() only looks at statuses.
        # (The previous fetch called a client method that never existed, so it
        # always yielded nothing.) Load them here once blocker detection uses them.
        relations: list[Any] = []

        # The markdown report
        report = format_weekly_report_markdown(
            project=project,
            work_packages=work_packages,
            time_entries=time_entries,
            members=members,
            from_date=from_date,
            to_date=to_date,
            sprint_goal=sprint_goal,
            team_name=team_name,
            relations=relations,
        )

        warnings = truncation_warning(
            te_result, "time entries", "Hours in this report are incomplete."
        ) + truncation_warning(members_result, "members")
        if warnings:
            report = warnings + report
        return DEPRECATION_NOTE + report

    except Exception as e:
        raise tool_error(e, f"Failed to generate weekly report: {str(e)}") from e


@mcp.tool(output_schema=None, tags={"experimental"}, annotations=READ_ONLY)
async def generate_weekly_report(
    project_id: Annotated[
        int,
        Field(description="Project to report on (ID; see list_projects).", gt=0),
    ],
    from_date: Annotated[
        str | None,
        Field(
            description="First day of the period (YYYY-MM-DD), included. Pass "
            "together with to_date; both override weeks_ago."
        ),
    ] = None,
    to_date: Annotated[
        str | None,
        Field(
            description="Last day of the period (YYYY-MM-DD), included. Pass "
            "together with from_date; not before from_date."
        ),
    ] = None,
    weeks_ago: Annotated[
        int,
        Field(
            ge=0,
            le=52,
            description="Used without from_date/to_date: which Monday-Sunday "
            "week, counted back from today (0 = this week, 1 = last week, ...).",
        ),
    ] = 0,
    sprint_goal: Annotated[
        str | None,
        Field(description="Sprint goal shown in the report header. Omitted: N/A."),
    ] = None,
    team_name: Annotated[
        str | None,
        Field(
            description="Team or squad name shown in the report header. Omitted: N/A."
        ),
    ] = None,
) -> str:
    """Experimental and deprecated: removed in op-mcp 1.1.0 (use the work package, time entry and version tools to gather the facts for a report instead). Generate a weekly Agile/Scrum report for a project, in markdown.

    The period is from_date to to_date (both included), or, without them, a
    Monday-Sunday week (weeks_ago: 0 = this week, 1 = last week). The report
    has eight sections: general information, executive summary, delivery and
    backlog movement, resources and capacity (hours logged), impediments,
    quality, next week's plan, and sprint health. It uses the project's
    members and the time logged in the period, and the work packages created
    or last updated in the period plus closed ones updated in the 30 days up
    to to_date (a work package updated again after to_date is left out
    unless it is closed). The Done table dates each work package by its last
    update (OpenProject records no closing date); the other sections give its
    due date (a milestone's date) as ETA, or TBD when it has none. Its
    headings and labels are in Vietnamese.

    Examples:
        Last week: {"project_id": 5, "weeks_ago": 1, "team_name": "Backend"}
        A period: {"project_id": 5, "from_date": "2026-01-05", "to_date": "2026-01-16"}
    """
    if (from_date is None) != (to_date is None):
        raise invalid_input("Pass both from_date and to_date, or neither")
    if from_date is None or to_date is None:
        today = date.today()  # once: two calls could straddle midnight
        monday = today - timedelta(days=today.weekday() + 7 * weeks_ago)
        from_date = monday.isoformat()
        to_date = (monday + timedelta(days=6)).isoformat()
    return await _generate_weekly_report_impl(
        project_id=project_id,
        from_date=from_date,
        to_date=to_date,
        sprint_goal=sprint_goal,
        team_name=team_name,
    )
