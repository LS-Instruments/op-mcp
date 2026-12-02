"""Weekly report generation tools."""

import json
import logging
from datetime import datetime, timedelta
from typing import Annotated, Any

from pydantic import Field

from openproject_mcp.server import get_client, mcp
from openproject_mcp.services import reports as report_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import invalid_input, tool_error
from openproject_mcp.utils.paging import truncation_warning
from openproject_mcp.utils.report_formatter import (
    format_report_data_json,
    format_weekly_report_markdown,
    linked_name,
)

logger = logging.getLogger(__name__)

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
    format: Annotated[
        str, Field(description="Output format: 'markdown' or 'json'")
    ] = "markdown",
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
        import logging

        logger = logging.getLogger(__name__)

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

        # Generate report based on format
        if format.lower() == "json":
            # Return structured JSON data
            data = format_report_data_json(
                project=project,
                work_packages=work_packages,
                time_entries=time_entries,
                members=members,
                relations=relations,
            )
            return json.dumps(data, indent=2, ensure_ascii=False)
        else:
            # Return markdown report (default)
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
            return report

    except Exception as e:
        raise tool_error(e, f"Failed to generate weekly report: {str(e)}") from e


@mcp.tool(output_schema=None, tags={"experimental"})
async def generate_weekly_report(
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
    format: Annotated[
        str, Field(description="Output format: 'markdown' or 'json'")
    ] = "markdown",
) -> str:
    """Experimental (outside semantic versioning; may change in a minor release). Generate comprehensive weekly Agile/Scrum report automatically.

    This tool creates a full weekly report following the Agile/Scrum template with
    8 main sections:
    - A. General information (project, team, sprint)
    - B. Executive summary (progress, deliverables, blockers)
    - C. Delivery & backlog movement (done, in progress, planned)
    - D. Resources & capacity (team size, hours logged)
    - E. Impediments & dependencies (blockers, risks)
    - F. Quality & stability (bugs, incidents)
    - G. Next week plan (priorities)
    - H. Sprint health & improvements (retro signals)

    The tool automatically collects all necessary data from OpenProject including:
    - Project information
    - Work packages filtered by date range
    - Team members
    - Time entries for capacity tracking
    - Work package relations for dependencies

    Args:

    Returns:
        Complete weekly report in markdown or JSON format

    Example:
        {
            "project_id": 5,
            "from_date": "2025-12-02",
            "to_date": "2025-12-08",
            "sprint_goal": "Complete user authentication feature",
            "team_name": "Backend Team Alpha",
            "format": "markdown"
        }
    """
    return await _generate_weekly_report_impl(
        project_id=project_id,
        from_date=from_date,
        to_date=to_date,
        sprint_goal=sprint_goal,
        team_name=team_name,
        format=format,
    )


@mcp.tool(output_schema=None, tags={"experimental"})
async def get_report_data(
    project_id: Annotated[int, Field(description="Project ID", gt=0)],
    from_date: Annotated[str, Field(description="Start date (YYYY-MM-DD)")],
    to_date: Annotated[str, Field(description="End date (YYYY-MM-DD)")],
) -> str:
    """Experimental (outside semantic versioning; may change in a minor release). Get raw data for weekly report in JSON format for custom processing.

    This tool collects all the data needed for a weekly report but returns it
    as structured JSON instead of a formatted report. This allows you to:
    - Create custom report formats
    - Add additional analysis
    - Combine with other data sources
    - Build custom visualizations

    The returned data includes:
    - Project information
    - Work packages grouped by status (done, in_progress, planned, blocked, de_scoped)
    - Time entries with hours breakdown
    - Team members list
    - Calculated metrics (counts, hours, percentages)
    - Identified blockers

    Args:

    Returns:
        JSON string with all report data structured for custom processing

    Example:
        {
            "project_id": 5,
            "from_date": "2025-12-02",
            "to_date": "2025-12-08"
        }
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

        # Collect data (with same fix as generate_weekly_report)
        project = await client.get_project(project_id)

        # Use same improved filtering logic as main report function
        import logging

        logger = logging.getLogger(__name__)

        logger.info(
            f"[get_report_data] Fetching all work packages for project {project_id}"
        )
        all_work_packages = await _fetch_all_project_work_packages(client, project_id)
        logger.info(
            f"[get_report_data] Total work packages fetched: {len(all_work_packages)}"
        )

        work_packages = _relevant_work_packages(all_work_packages, from_dt, to_dt)

        logger.info(
            f"[get_report_data] Relevant work packages after filtering: {len(work_packages)}"
        )

        members_result = await client.get_memberships(project_id=project_id)
        members = members_result.get("_embedded", {}).get("elements", [])

        time_filters = encode(
            report_queries.time_entry_filters(project_id, from_date, to_date)
        )

        te_result = await client.get_time_entries(filters=time_filters)
        time_entries = te_result.get("_embedded", {}).get("elements", [])

        # Format as JSON
        data = format_report_data_json(
            project=project,
            work_packages=work_packages,
            time_entries=time_entries,
            members=members,
        )

        # Add metadata
        result = {
            "metadata": {
                "project_id": project_id,
                "from_date": from_date,
                "to_date": to_date,
                "generated_at": datetime.now().isoformat(),
                "work_packages_count": len(work_packages),
                "time_entries_count": len(time_entries),
                "members_count": len(members),
            },
            "data": data,
        }
        warnings = [
            w.strip()
            for w in (
                truncation_warning(te_result, "time entries", "Hours are incomplete."),
                truncation_warning(members_result, "members"),
            )
            if w
        ]
        if warnings:
            result["metadata"]["warnings"] = warnings

        return json.dumps(result, indent=2, ensure_ascii=False)

    except Exception as e:
        raise tool_error(e, f"Failed to get report data: {str(e)}") from e


@mcp.tool(output_schema=None, tags={"experimental"})
async def generate_this_week_report(
    project_id: int, team_name: str | None = None
) -> str:
    """Experimental (outside semantic versioning; may change in a minor release). Quick shortcut to generate weekly report for the current week (Monday-Sunday).

    This is a convenience tool that automatically calculates the current week's
    date range and generates a report. It uses Monday as the start of the week.

    Args:
        project_id: Project ID to generate report for
        team_name: Optional team/squad name

    Returns:
        Complete weekly report in markdown format for the current week

    Example:
        {
            "project_id": 5,
            "team_name": "Backend Team"
        }
    """
    try:
        # Calculate current week (Monday to Sunday)
        today = datetime.now()

        # Get Monday of current week
        monday = today - timedelta(days=today.weekday())
        from_date = monday.strftime("%Y-%m-%d")

        # Get Sunday of current week
        sunday = monday + timedelta(days=6)
        to_date = sunday.strftime("%Y-%m-%d")

        # Generate report
        return await _generate_weekly_report_impl(
            project_id=project_id,
            from_date=from_date,
            to_date=to_date,
            team_name=team_name,
            sprint_goal=None,
            format="markdown",
        )

    except Exception as e:
        raise tool_error(e, f"Failed to generate this week's report: {str(e)}") from e


@mcp.tool(output_schema=None, tags={"experimental"})
async def generate_last_week_report(
    project_id: int, team_name: str | None = None
) -> str:
    """Experimental (outside semantic versioning; may change in a minor release). Quick shortcut to generate weekly report for last week (Monday-Sunday).

    This is a convenience tool that automatically calculates last week's
    date range and generates a report.

    Args:
        project_id: Project ID to generate report for
        team_name: Optional team/squad name

    Returns:
        Complete weekly report in markdown format for last week

    Example:
        {
            "project_id": 5,
            "team_name": "Backend Team"
        }
    """
    try:
        # Calculate last week (Monday to Sunday)
        today = datetime.now()

        # Get Monday of last week
        last_monday = today - timedelta(days=today.weekday() + 7)
        from_date = last_monday.strftime("%Y-%m-%d")

        # Get Sunday of last week
        last_sunday = last_monday + timedelta(days=6)
        to_date = last_sunday.strftime("%Y-%m-%d")

        # Generate report
        return await _generate_weekly_report_impl(
            project_id=project_id,
            from_date=from_date,
            to_date=to_date,
            team_name=team_name,
            sprint_goal=None,
            format="markdown",
        )

    except Exception as e:
        raise tool_error(e, f"Failed to generate last week's report: {str(e)}") from e
