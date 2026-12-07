"""Work package tools: find, read, create, update and delete work packages,
comment on them, and list the types, statuses and priorities they use."""

import contextlib
import json
from collections.abc import Awaitable, Callable, Iterable, Mapping
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import Field

from openproject_mcp import compat
from openproject_mcp.api.types import Collection, WorkPackage
from openproject_mcp.arguments import InvalidArgument, nothing_to_update
from openproject_mcp.client import OpenProjectClient, ValidationError
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import id_of_href
from openproject_mcp.params import (
    ADDITIVE,
    DESTRUCTIVE,
    READ_ONLY,
    IdList,
    NameList,
    OptionalWorkPackageRef,
    WorkPackageRef,
    as_list,
)
from openproject_mcp.registry import Area
from openproject_mcp.services import deletion, rescheduling, work_package_refs
from openproject_mcp.services import users as user_queries
from openproject_mcp.services import work_packages as wp_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    answer_id,
    failure,
    missing_item,
    require_created,
    require_updated,
    tool_error,
)
from openproject_mcp.utils.formatting import (
    assignee_label,
    date_fields,
    display_value,
    format_success,
    format_work_package_detail,
    format_work_package_list,
    found_work_packages,
    is_milestone,
    one_line,
    scheduling_mode,
    version_links,
)
from openproject_mcp.utils.paging import (
    MAX_PAGE_SIZE,
    check_paging,
    fetch_matching_window,
    fetch_window,
    pagination_footer,
)

AREA = Area("work_packages", "Work packages")

# All tools take explicit (flat) parameters rather than one wrapped Pydantic
# model: that gives a self-describing schema, and avoids the opaque object
# parameter that some MCP clients serialize as a JSON string (#1, #36).


SortBy = Literal[
    "due_date",
    "-due_date",
    "created_at",
    "-created_at",
    "updated_at",
    "-updated_at",
    "priority",
    "-priority",
    "percentage_done",
    "-percentage_done",
]

# OpenProject's percentageDone filter (>=, <=) never matches a work package
# whose progress is not set (null; the default on 15+ until someone sets it),
# not even for 0-100 (#192). Its filters are AND-combined, so "null or at
# least N" can't be asked for; the answer says so instead.
UNSET_PROGRESS_NOTE = (
    "\nℹ️ Work packages whose progress is not set are not included: "
    "OpenProject's filter leaves them out. List without percentage_done_min "
    "and percentage_done_max to see them too.\n"
)


def _with_days(
    work_packages: list[dict[str, Any]], key: str, days: Callable[[date], int]
) -> list[dict[str, Any]]:
    """Copies of the work packages with ``key`` = days(due date), for the
    listing's "days overdue" / "days left" column (no due date: no value).
    A milestone's due date is its single date."""
    rows = []
    for wp in work_packages:
        row = dict(wp)
        due = wp.get("date") if is_milestone(wp) else wp.get("dueDate")
        with contextlib.suppress(KeyError, TypeError, ValueError):
            row[key] = days(datetime.strptime(str(due), "%Y-%m-%d").date())
        rows.append(row)
    return rows


# update_work_package's clear values -> the update data key set to None.
ClearableField = Literal[
    "assignee", "parent", "version", "start_date", "due_date", "description"
]
_CLEARED_KEYS: dict[str, str] = {
    "assignee": "assignee_id",
    "parent": "parent_id",
    "version": "version_id",
    "start_date": "startDate",
    "due_date": "dueDate",
    "description": "description",
}


@AREA.tool(annotations=READ_ONLY)
async def list_work_packages(
    project_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Only work packages of this project and its "
            "subprojects (ID; see list_projects). Omit for all projects you can "
            "see",
        ),
    ] = None,
    assignee_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Only work assigned to this user (ID; see list_users). "
            "Ignored when unassigned_only is set",
        ),
    ] = None,
    active_only: Annotated[
        bool,
        Field(
            description="Only open work packages (default true); false includes "
            "closed ones. Ignored when status_ids or overdue_only is set",
        ),
    ] = True,
    offset: Annotated[
        int,
        Field(ge=0, description="0-based index of the first result to return"),
    ] = 0,
    page_size: Annotated[
        int,
        Field(ge=1, le=100, description="Number of results to return (1-100)"),
    ] = 20,
    # Multi-value filters: lists of IDs
    priority_ids: Annotated[
        IdList, Field(description="Only these priorities (IDs; see list_priorities)")
    ] = None,
    type_ids: Annotated[
        IdList, Field(description="Only these types (IDs; see list_types)")
    ] = None,
    status_ids: Annotated[
        IdList,
        Field(
            description="Only these statuses (IDs; see list_statuses). Replaces "
            "active_only and the open-only condition of overdue_only; an empty "
            "list means every status"
        ),
    ] = None,
    version_ids: Annotated[
        IdList, Field(description="Only these versions (IDs; see list_versions)")
    ] = None,
    due_before: Annotated[
        str | None,
        Field(
            description="Due on or before this date (YYYY-MM-DD, inclusive). "
            "Combines with due_after into a range; ignored when overdue_only or "
            "due_within_days is set",
        ),
    ] = None,
    due_after: Annotated[
        str | None,
        Field(
            description="Due on or after this date (YYYY-MM-DD, inclusive). "
            "Combines with due_before into a range; ignored when overdue_only "
            "or due_within_days is set",
        ),
    ] = None,
    due_within_days: Annotated[
        int | None,
        Field(
            ge=0,
            le=365,
            description="Due from today up to this many days ahead, both included "
            "(0 = due today). Ignored when overdue_only is set",
        ),
    ] = None,
    created_after: Annotated[
        str | None,
        Field(
            description="Created on or after this date (YYYY-MM-DD, inclusive). "
            "Ignored when created_within_days is set",
        ),
    ] = None,
    created_within_days: Annotated[
        int | None,
        Field(
            ge=1,
            le=365,
            description="Created in the last this many days. Takes precedence "
            "over created_after",
        ),
    ] = None,
    updated_after: Annotated[
        str | None,
        Field(description="Updated on or after this date (YYYY-MM-DD, inclusive)"),
    ] = None,
    unassigned_only: Annotated[
        bool,
        Field(
            description="Only work nobody is assigned to. Takes precedence over "
            "assignee_id",
        ),
    ] = False,
    overdue_only: Annotated[
        bool,
        Field(
            description="Only open work due before today; the list shows the "
            "days overdue. Takes precedence over due_within_days, due_before and "
            "due_after; status_ids, if given, replaces its open-only condition",
        ),
    ] = False,
    percentage_done_min: Annotated[
        int | None,
        Field(
            ge=0,
            le=100,
            description="At least this % complete (0-100, inclusive). Work "
            "packages whose progress is not set never match",
        ),
    ] = None,
    percentage_done_max: Annotated[
        int | None,
        Field(
            ge=0,
            le=100,
            description="At most this % complete (0-100, inclusive); not below "
            "percentage_done_min. Work packages whose progress is not set never "
            "match. OpenProject takes only one % complete filter, so for a range "
            "such as 20-80 (min above 0, max below 100, min != max) the tool "
            "applies the maximum itself, reading the matching work packages (up "
            "to 2000) until the page is full; on a long list the total is then a "
            "lower bound",
        ),
    ] = None,
    author_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Only work created by this user (ID; see list_users)",
        ),
    ] = None,
    parent_id: Annotated[
        OptionalWorkPackageRef,
        Field(
            description="Only the direct children of this work package (ID, "
            "or a project-based ID such as 'PROJ-42' on OpenProject 17.4+). "
            "Ignored when no_parent_only is set",
        ),
    ] = None,
    no_parent_only: Annotated[
        bool,
        Field(
            description="Only top-level work packages (without a parent). Takes "
            "precedence over parent_id. OpenProject can't filter for this, so "
            "the tool reads the matching work packages (up to 2000) until the "
            "page is full; on a long list the total is then a lower bound",
        ),
    ] = False,
    sort_by: Annotated[
        SortBy | None,
        Field(
            description="Order of the results, applied by OpenProject before paging: "
            "due_date, created_at, updated_at, priority or percentage_done; prefix "
            "'-' for descending (e.g. '-priority' = highest priority first, "
            "'-created_at' = newest first). Default: due_date when overdue_only or "
            "due_within_days is set, otherwise OpenProject's order",
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> str:
    """List work packages, with any combination of filters (all must match).

    The one tool for finding work packages: overdue work (overdue_only), work
    due soon (due_within_days), unassigned work (unassigned_only), recent work
    (created_within_days), by priority/type/status/version (IDs from
    list_priorities, list_types, list_statuses, list_versions), nearly done
    (percentage_done_min), and more. Results are paged: offset/page_size.

    Args:
        project_id: Only this project and its subprojects (ID)
        assignee_id: Only work assigned to this user (ignored with unassigned_only)
        active_only: Only open work packages (default); ignored with status_ids
            or overdue_only
        offset: 0-based index of the first result (default 0)
        page_size: Results per page (default 20, at most 100)
        priority_ids: Priority IDs, as a list
        type_ids: Type IDs, as a list
        status_ids: Status IDs, as a list (replaces active_only, and the
            open-only condition of overdue_only; [] means every status)
        version_ids: Version IDs, as a list
        due_before: Due on or before this date (YYYY-MM-DD)
        due_after: Due on or after this date (YYYY-MM-DD)
        due_within_days: Due from today up to N days ahead (0 = today)
        created_after: Created on or after this date (YYYY-MM-DD)
        created_within_days: Created in the last N days
        updated_after: Updated on or after this date (YYYY-MM-DD)
        unassigned_only: Only work nobody is assigned to
        overdue_only: Only open work due before today (shows days overdue)
        percentage_done_min: At least this % complete (0-100)
        percentage_done_max: At most this % complete (0-100)
        author_id: Only work created by this user
        parent_id: Only children of this work package
        no_parent_only: Only top-level work packages
        sort_by: Order, e.g. "-priority" or "due_date" (see the parameter)

    Date filters take precedence in this order: overdue_only, then
    due_within_days, then due_before/due_after.

    Examples:
        Overdue work in project 5, most overdue first:
            {"project_id": 5, "overdue_only": true}
        Due in the next 7 days, assigned to user 12:
            {"due_within_days": 7, "assignee_id": 12}
        Nearly done (at least 80%), most complete first:
            {"percentage_done_min": 80, "sort_by": "-percentage_done"}
        Created this week, newest first:
            {"created_within_days": 7, "sort_by": "-created_at"}
    """
    today = date.today()
    dated = overdue_only or due_within_days is not None
    parent = (
        None
        if no_parent_only
        else await work_package_refs.resolve_optional(client, parent_id)
    )

    order = wp_queries.sort_order(sort_by or ("due_date" if dated else None))
    filters = encode(
        wp_queries.list_filters(
            active_only=active_only,
            status_ids=status_ids,
            overdue_only=overdue_only,
            assignee_id=assignee_id,
            unassigned_only=unassigned_only,
            priority_ids=priority_ids,
            type_ids=type_ids,
            version_ids=version_ids,
            due_before=due_before,
            due_after=due_after,
            due_within_days=due_within_days,
            created_after=created_after,
            created_within_days=created_within_days,
            updated_after=updated_after,
            today=today,
            percentage_done_min=percentage_done_min,
            percentage_done_max=percentage_done_max,
            author_id=author_id,
            parent_id=parent,
            no_parent_only=no_parent_only,
        )
    )
    at_most_max = wp_queries.percentage_check(percentage_done_min, percentage_done_max)

    check_paging(offset=offset, page_size=page_size, most=MAX_PAGE_SIZE)

    scope = await compat.project_scope(client) if project_id else "projects"

    def fetch_page(page: int, size: int) -> Awaitable[Collection[WorkPackage]]:
        return client.get_work_packages(
            project_id=project_id,
            filters=filters,
            offset=page,
            page_size=size,
            sort_by=order,
            scope=scope,
        )

    # Conditions OpenProject can't apply, kept here while paging: "no
    # parent" (#173), and the maximum of a percentage range, since only
    # one percentageDone filter can be sent (#228).
    checks: list[tuple[str, Callable[[Mapping[str, Any]], bool]]] = []
    if no_parent_only:
        checks.append(("for a parent", wp_queries.is_top_level))
    if at_most_max is not None:
        checks.append(("against percentage_done_max", at_most_max))

    scan_note = ""
    at_least = False
    if checks:
        # Page over the rows that pass every check only. The scan stops
        # once this page is full, so the total may be a lower bound.
        window = await fetch_matching_window(
            fetch_page,
            lambda row: all(check(row) for _, check in checks),
            offset,
            page_size,
        )
        work_packages = window.elements
        total = window.total
        at_least = not window.complete
        if window.capped:
            checked = " and ".join(what for what, _ in checks)
            kind = " ".join(
                part
                for part, used in (
                    ("top-level ones", no_parent_only),
                    ("in the percentage range", at_most_max is not None),
                )
                if used
            )
            scan_note = (
                f"\n⚠️ Only the first {window.scanned} of {window.server_total} "
                f"matching work packages were checked {checked} (safety "
                f"limit), so there are at least {total} {kind}. Narrow "
                "the other filters (project_id, type_ids, ...) to see them all.\n"
            )
    else:
        result = await fetch_window(fetch_page, offset, page_size)
        work_packages = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", len(work_packages))

    # The header counts the whole result, not this page (#233).
    if overdue_only:
        text = format_work_package_list(
            _with_days(work_packages, "_days_overdue", lambda due: (today - due).days),
            show_days_overdue=True,
            total=total,
            at_least=at_least,
        )
    elif due_within_days is not None:
        text = format_work_package_list(
            _with_days(work_packages, "_days_until", lambda due: (due - today).days),
            show_days_until=True,
            total=total,
            at_least=at_least,
        )
    else:
        text = format_work_package_list(work_packages, total=total, at_least=at_least)

    text += pagination_footer(offset, len(work_packages), total, at_least=at_least)
    if percentage_done_min is not None or percentage_done_max is not None:
        text += UNSET_PROGRESS_NOTE

    return text + scan_note


@AREA.tool(annotations=READ_ONLY)
async def search_work_packages(
    query: Annotated[
        str,
        Field(
            min_length=1,
            description="Text the subject contains, or a work package ID; "
            "surrounding spaces are ignored",
        ),
    ],
    project_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Only search this project and its subprojects (ID; see "
            "list_projects). Omit to search all projects you can see",
        ),
    ] = None,
    active_only: Annotated[
        bool,
        Field(
            description="Only open work packages (default true); false also "
            "searches closed ones",
        ),
    ] = True,
    offset: Annotated[
        int,
        Field(ge=0, description="0-based index of the first result to return"),
    ] = 0,
    page_size: Annotated[
        int,
        Field(ge=1, le=100, description="Number of results to return (1-100)"),
    ] = 20,
    client: OpenProjectClient = CLIENT,
) -> str:
    """Search work packages by subject text or ID.

    The search runs on the OpenProject server: a work package matches when its
    subject contains the query or its ID equals it. Use it to find a work
    package by name or number; use list_work_packages to filter by status,
    assignee, dates and so on. Results are paged: offset/page_size.

    Args:
        query: Text to match against the subject or ID
        project_id: Only search this project and its subprojects (ID)
        active_only: Only open work packages (default: True)
        offset: 0-based index of the first result (default: 0)
        page_size: Number of results per page (default: 20, max: 100)

    Returns:
        Formatted list of matching work packages

    Examples:
        Work packages whose subject contains "login":
            {"query": "login"}
        By ID:
            {"query": "123"}
    """
    filters = encode(wp_queries.search_filters(query, active_only))

    check_paging(offset=offset, page_size=page_size, most=MAX_PAGE_SIZE)

    scope = await compat.project_scope(client) if project_id else "projects"
    result = await fetch_window(
        lambda page, size: client.get_work_packages(
            project_id=project_id,
            filters=filters,
            offset=page,
            page_size=size,
            scope=scope,
        ),
        offset,
        page_size,
    )

    work_packages = result.get("_embedded", {}).get("elements", [])
    total = result.get("total", len(work_packages))

    # Format response with search context. An empty page past the end of a
    # non-empty result isn't "no match": the header gives the total and the
    # footer says where the page is (#233).
    if not work_packages and not total:
        text = f"🔍 No work packages found matching '{query}'"
        if project_id:
            text += f" in project #{project_id}"
        if active_only:
            text += " (active only)"
        return text

    text = format_work_package_list(
        work_packages,
        heading=f"🔍 **Search Results for '{query}'**: {found_work_packages(total)}",
        total=total,
    )

    text += pagination_footer(offset, len(work_packages), total)

    return text


@AREA.tool(annotations=ADDITIVE)
async def create_work_package(
    project_id: Annotated[
        int,
        Field(
            gt=0,
            description="Project to create it in (ID; see list_projects)",
        ),
    ],
    subject: Annotated[
        str,
        Field(min_length=1, max_length=255, description="Work package title/subject"),
    ],
    type_id: Annotated[
        int,
        Field(
            gt=0,
            description="Type ID (see list_types with this project_id for the "
            "types enabled in the project)",
        ),
    ],
    description: Annotated[
        str | None, Field(description="Description text (markdown)")
    ] = None,
    start_date: Annotated[
        str | None, Field(description="Start date (YYYY-MM-DD)")
    ] = None,
    due_date: Annotated[str | None, Field(description="Due date (YYYY-MM-DD)")] = None,
    assignee_id: Annotated[
        int | None, Field(gt=0, description="Assignee (user ID; see list_users)")
    ] = None,
    status_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Status to set after creating it (ID; see "
            "list_statuses). OpenProject creates work in its type's default "
            "status; if the workflow doesn't allow this one, the work package "
            "is still created and the answer says so",
        ),
    ] = None,
    priority_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Priority ID (see list_priorities); omitted: the "
            "default priority",
        ),
    ] = None,
    version_id: Annotated[
        int | None,
        Field(gt=0, description="Version to assign it to (ID; see list_versions)"),
    ] = None,
    parent_id: Annotated[
        OptionalWorkPackageRef,
        Field(
            description="Create it as a child of this work package (ID, or a "
            "project-based ID such as 'PROJ-42' on OpenProject 17.4+)"
        ),
    ] = None,
    custom_fields: Annotated[
        dict[str, Any] | None,
        Field(
            description=(
                'Custom fields as {"customFieldN": value}. Text/number/date '
                "values are sent directly; list/user/version-type values use "
                '{"href": "/api/v3/..."}.'
            )
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> str:
    """Create a work package (task, bug, feature, ...) in a project.

    Only project_id, subject and type_id are required; the other fields are
    left empty or at OpenProject's defaults when omitted. The answer lists
    the fields OpenProject filled in on its own (e.g. a child created without
    dates gets its parent's dates) and, with parent_id, the other work
    packages whose dates or scheduling mode OpenProject changed as a
    consequence (e.g. a parent scheduled automatically takes its dates from
    its children). A milestone has a single date: give it as start_date or
    due_date (if both are given, OpenProject keeps due_date).

    Args:
        project_id: Project to create it in.
        subject: Title.
        type_id: Type ID (see list_types).
        description: Description (markdown).
        start_date: Start date (YYYY-MM-DD).
        due_date: Due date (YYYY-MM-DD).
        assignee_id: Assignee user ID.
        status_id: Status to set right after creating it (see the parameter).
        priority_id: Priority ID.
        version_id: Version ID.
        parent_id: Parent work package ID.
        custom_fields: Custom field values (see the parameter).

    Returns:
        Success message with created work package ID and details
    """
    # Build data dict for API
    data = {
        "project": project_id,
        "subject": subject,
        "type": type_id,
    }

    # Add optional fields
    if description:
        data["description"] = description
    if priority_id:
        data["priority_id"] = priority_id
    if assignee_id:
        data["assignee_id"] = assignee_id
    if version_id:
        data["version_id"] = version_id

    # Add date fields (use camelCase for API)
    if start_date:
        data["startDate"] = start_date
    if due_date:
        data["dueDate"] = due_date

    # OpenProject doesn't resolve a project-based ID in the parent link.
    parent = await work_package_refs.resolve_optional(client, parent_id)
    if parent is not None:
        data["parent_id"] = parent

    # Merge custom fields (customFieldN) into the payload data
    if custom_fields:
        for key, value in custom_fields.items():
            data[key] = value

    # A new child can make OpenProject reschedule its parent chain (#176).
    knock_on = await rescheduling.watch_create(client, parent)

    # Create work package
    result = await client.create_work_package(data)
    created_id = require_created(
        result,
        f"created a work package in project #{project_id}",
        f"Look for it with search_work_packages (query={json.dumps(subject)}, "
        f"project_id={project_id})",
    )

    # OpenProject creates work packages in their type's default status: set
    # the requested one with an update. If the workflow refuses it, the
    # work package exists anyway; say so rather than fail (#143).
    status_note = ""
    status_href = result.get("_links", {}).get("status", {}).get("href")
    if status_id is not None and _href_id(status_href) != str(status_id):
        try:
            updated = await client.update_work_package(
                created_id, {"status_id": status_id}, current=result
            )
        except Exception as e:
            status_note = (
                f"\n⚠️ Created, but the status could not be set to #{status_id}: {e}\n"
            )
        else:
            # An answer with no work package (by the rule require_updated
            # uses) says nothing about the status: keep reporting the created
            # one, and don't claim it was set.
            if answer_id(updated) is not None:
                result = updated
            else:
                status_note = (
                    f"\n⚠️ Created, but OpenProject's answer to setting the "
                    f"status to #{status_id} {missing_item(updated)}: check it "
                    f"with get_work_package (work_package_id={created_id}).\n"
                )

    return (
        _create_answer(result, data)
        + status_note
        + await rescheduling.report(client, knock_on, [created_id])
    )


@AREA.tool(annotations=None)
async def update_work_package(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="Work package to update: its ID, or a project-based ID "
            "such as 'PROJ-42' (OpenProject 17.4+)"
        ),
    ],
    subject: Annotated[
        str | None,
        Field(min_length=1, max_length=255, description="New subject/title"),
    ] = None,
    description: Annotated[
        str | None, Field(description="New description (markdown)")
    ] = None,
    type_id: Annotated[
        int | None, Field(gt=0, description="New type ID (see list_types)")
    ] = None,
    status_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="New status ID; the workflow decides which statuses are "
            "allowed (see get_work_package_allowed_values)",
        ),
    ] = None,
    priority_id: Annotated[
        int | None, Field(gt=0, description="New priority ID (see list_priorities)")
    ] = None,
    assignee_id: Annotated[
        int | None,
        Field(gt=0, description="New assignee (user ID; see list_users)"),
    ] = None,
    start_date: Annotated[
        str | None, Field(description="New start date (YYYY-MM-DD)")
    ] = None,
    due_date: Annotated[
        str | None, Field(description="New due date (YYYY-MM-DD)")
    ] = None,
    percentage_done: Annotated[
        int | None, Field(ge=0, le=100, description="Progress percentage (0-100)")
    ] = None,
    version_id: Annotated[
        int | None,
        Field(gt=0, description="Version/milestone ID to assign work package to"),
    ] = None,
    schedule_manually: Annotated[
        bool | None,
        Field(
            description="Switch the work package to manual scheduling. When True, "
            "its dates are kept as given and are not shifted by its relations "
            "(predecessors) -- needed to pin a date the dependencies would "
            "otherwise push out; when False, it follows automatic scheduling. "
            "From OpenProject 15 on, a predecessor added later switches it back "
            "to automatic: set it after adding the relations."
        ),
    ] = None,
    parent_id: Annotated[
        OptionalWorkPackageRef,
        Field(
            description="Make it a child of this work package (ID, or a "
            "project-based ID such as 'PROJ-42' on OpenProject 17.4+; to remove "
            "the parent, use clear=['parent'])",
        ),
    ] = None,
    clear: Annotated[
        list[ClearableField] | None,
        Field(
            description="Fields to empty: assignee, parent, version, start_date, "
            "due_date, description. (A parameter left out or null is left "
            "unchanged; it never clears.)",
        ),
    ] = None,
    project_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Move the work package to this project. OpenProject "
            "may reject the move (422, e.g. for custom fields that aren't valid "
            "there) or adjust the type or status to fit the target project; the "
            "answer lists any such changes. Preview with "
            "get_work_package_allowed_values(work_package_id, project_id=...).",
        ),
    ] = None,
    custom_fields: Annotated[
        dict[str, Any] | None,
        Field(
            description=(
                'Custom fields as {"customFieldN": value}. Text/number/date '
                "values are sent directly; list/user/version-type values use "
                '{"href": "/api/v3/..."}.'
            )
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> str:
    """Update an existing work package: status, assignee, dates, progress and
    other fields. Only the fields you pass are changed; to empty a field, name
    it in clear. The answer shows every field set or cleared; fields OpenProject
    changes on its own as a consequence (e.g. a type change resetting the
    status) are listed separately. A milestone has a single date: change it
    by passing start_date and due_date as the same day.

    Args:
        work_package_id: Work package to update.
        subject, description, type_id, status_id, priority_id, assignee_id,
        start_date, due_date, percentage_done, version_id, schedule_manually,
        parent_id, custom_fields:
        Optional fields; only provided values are applied.
        clear: Fields to empty.
        project_id: Moves the work package to another project (same work
        package ID; relations and comments are kept). Its child work packages
        move with it and stay attached. The version is cleared if it is not
        available in the target project; check the response.

    Note:
        Whether percentage_done can be written depends on the instance's
        "Progress calculation mode" (OpenProject 14.6+: Administration > Work
        packages > Progress tracking). Status-based: % Complete follows the
        status and is read-only. Work-based (the default): it can be written,
        and if Work is set, OpenProject adjusts Remaining work to match. If the
        server rejects percentage_done as read-only, that field is skipped and
        the other fields are still applied. To check first, call
        get_work_package_allowed_values(work_package_id, fields="percentageDone"):
        it shows "(read-only)" when % Complete can't be written.

    Returns:
        Success message with updated work package details
    """
    # Build data dict for API (only include provided fields)
    data: dict[str, Any] = {}

    if subject is not None:
        data["subject"] = subject
    if description is not None:
        data["description"] = description
    if type_id is not None:
        data["type_id"] = type_id
    if status_id is not None:
        data["status_id"] = status_id
    if priority_id is not None:
        data["priority_id"] = priority_id
    if assignee_id is not None:
        data["assignee_id"] = assignee_id
    if percentage_done is not None:
        data["percentage_done"] = percentage_done
    if version_id is not None:
        data["version_id"] = version_id
    if schedule_manually is not None:
        data["schedule_manually"] = schedule_manually
    if project_id is not None:
        data["project_id"] = project_id
    if parent_id is not None:
        data["parent_id"] = parent_id

    # Add date fields (use camelCase for API)
    if start_date is not None:
        data["startDate"] = start_date
    if due_date is not None:
        data["dueDate"] = due_date

    # Fields to empty: the API's null for each (None clears a link)
    for name in clear or []:
        key = _CLEARED_KEYS[name]
        if key in data:
            raise InvalidArgument(
                f"'{name}' is both set and in clear: pass a new value or clear "
                "it, not both"
            )
        data[key] = None

    # Merge custom fields (customFieldN) into the payload data
    if custom_fields:
        for key, value in custom_fields.items():
            data[key] = value

    if not data:
        raise nothing_to_update(
            "subject",
            "description",
            "type_id",
            "status_id",
            "priority_id",
            "assignee_id",
            "start_date",
            "due_date",
            "percentage_done",
            "version_id",
            "schedule_manually",
            "parent_id",
            "project_id",
            "custom_fields",
            "clear",
        )

    # OpenProject doesn't resolve a project-based ID in the parent link.
    if data.get("parent_id") is not None:
        data["parent_id"] = await work_package_refs.resolve(client, data["parent_id"])

    # Update work package. percentage_done (percentageDone) is read-only on some
    # OpenProject instances (progress is derived from status). If the API rejects
    # it as read-only, drop that field and retry once so the rest of the update
    # still applies rather than failing the whole request.
    # Fetch once: the lock version for the PATCH, and the "before" state for
    # reporting fields OpenProject changed on its own (see _unrequested_changes).
    wp_id, current = await work_package_refs.fetch(client, work_package_id)
    requested_keys = set(data)
    knock_on = await rescheduling.watch_update(client, wp_id, data, current)

    readonly_note = ""
    try:
        result = await client.update_work_package(wp_id, data, current=current)
    except ValidationError as exc:
        # The 422 carries the stable v3 error identifier and the API attribute
        # (checked on OpenProject 15-18), not just a localizable message.
        if percentage_done is None or not exc.has(
            "PropertyIsReadOnly", "percentageDone"
        ):
            hint = _milestone_dates_hint(current, data, exc)
            if hint:
                reason = str(exc).rstrip()
                if not reason.endswith((".", "!", "?", "]")):
                    reason += "."
                raise tool_error(
                    exc, f"Failed to update work package: {reason} {hint}"
                ) from exc
            raise
        data.pop("percentage_done", None)
        if not data:
            raise tool_error(
                exc,
                "Failed to update work package: "
                "percentage_done is read-only on this OpenProject instance "
                "(progress is derived from status), and no other fields were "
                "provided to update.",
            ) from exc
        result = await client.update_work_package(wp_id, data, current=current)
        readonly_note = (
            "\n⚠️ percentage_done is read-only on this instance and was "
            "skipped; the other fields were updated."
        )
    # An answer with no work package: the change may be made all the same
    # (#431).
    require_updated(
        result,
        f"updated work package #{wp_id}",
        f"Check it with get_work_package (work_package_id={wp_id})",
    )

    text = _update_answer(current, result, data, requested_keys, readonly_note)
    # Other work packages OpenProject moved as a consequence (#176).
    text += await rescheduling.report(client, knock_on, {wp_id})
    return text


# --- create/update answers ---------------------------------------------------
#
# The answer shows the work package as OpenProject stored it. A field the call
# set or cleared is always shown ("(cleared)" when empty now), so no second
# read is needed to confirm it (#175); fields OpenProject set or changed on its
# own are listed separately.

DESCRIPTION_EXCERPT = 200


def _excerpt(text: str, limit: int = DESCRIPTION_EXCERPT) -> str:
    """The text on one line, cut to ``limit`` characters."""
    flat = one_line(text)
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def _description(wp: Mapping[str, Any]) -> str:
    desc = wp.get("description")
    raw = desc.get("raw") if isinstance(desc, dict) else desc
    return str(raw or "")


def _version_value(wp: Mapping[str, Any]) -> str | None:
    """The version(s), each once, from ``version`` and ``targetVersions``
    (``version_links``; #161, #350)."""
    return _links_value(version_links(wp.get("_links") or {}))


def _parent_value(wp: Mapping[str, Any]) -> str | None:
    parent = (wp.get("_links") or {}).get("parent") or {}
    if not parent.get("href"):
        return None
    return f"#{_href_id(parent['href'])} {parent.get('title') or ''}".rstrip()


def _work_package_lines(wp: Mapping[str, Any], data: Mapping[str, Any]) -> str:
    """The fields of a created or updated work package, one per line.

    ``data`` is what the call sent (create/update data keys): those fields are
    shown even when empty, as "(cleared)" when the call emptied them.
    """
    embedded = wp.get("_embedded") or {}
    lines = [f"**Subject**: {wp.get('subject')}"]

    def show(label: str, value: Any, *keys: str) -> None:
        sent = [data[k] for k in keys if k in data]
        if value not in (None, ""):
            lines.append(f"**{label}**: {value}")
        elif sent and all(_is_empty(v) for v in sent):
            lines.append(f"**{label}**: (cleared)")
        elif sent:
            lines.append(f"**{label}**: none (OpenProject didn't store it)")

    project = embedded.get("project")
    if isinstance(project, dict):
        lines.append(
            f"**Project**: {project.get('name', 'Unknown')} (ID: {project.get('id')})"
        )
    for name in ("type", "status", "priority"):
        if isinstance(embedded.get(name), dict):
            lines.append(f"**{name.title()}**: {embedded[name].get('name', 'Unknown')}")
    links = wp.get("_links") or {}
    if isinstance(embedded.get("assignee"), dict):
        assignee: str | None = embedded["assignee"].get("name") or "Unknown"
    else:
        assignee = (
            assignee_label(links) if links.get("assignee", {}).get("href") else None
        )
    show("Assignee", assignee, "assignee_id")
    show("Parent", _parent_value(wp), "parent_id")
    show("Version", _version_value(wp), "version_id")
    for label, field, value in date_fields(wp):
        # A milestone's one date is set through either parameter (#174).
        show(label, value, *(("startDate", "dueDate") if field == "date" else (field,)))
    mode = scheduling_mode(wp)
    if mode:
        lines.append(f"**Scheduling mode**: {mode}")
    progress = wp.get("percentageDone")
    show("Progress", None if progress is None else f"{progress}%", "percentage_done")
    if "description" in data:
        show("Description", _excerpt(_description(wp)), "description")
    for key in sorted(k for k in data if k.startswith("customField")):
        show(key, _link_value(wp, key), key)
    return "\n".join(lines) + "\n"


def _is_empty(value: Any) -> bool:
    """Whether a value the call sent empties the field.

    Besides None and "", a custom field is emptied with an empty list (a
    multi-value field), {"raw": ""} (a long-text field) or {"href": null}
    (a link).
    """
    if value in (None, "") or value == []:
        return True
    if isinstance(value, dict):
        for key in ("raw", "href"):
            if key in value:
                return bool(value[key] in (None, ""))
    return False


def _milestone_note(wp: Mapping[str, Any], data: Mapping[str, Any]) -> str:
    """What became of start_date/due_date on a milestone, or "" (#174).

    A milestone has one date. On create, OpenProject (15-18) stores the due
    date, or else the start date, as that date; on update it accepts them
    only as the same day.
    """
    sent = [
        (name, key)
        for name, key in (("start_date", "startDate"), ("due_date", "dueDate"))
        if key in data
    ]
    if not sent or not is_milestone(wp):
        return ""
    stored = wp.get("date")
    given = ", ".join(f"{name} {data[key] or '(cleared)'}" for name, key in sent)
    text = (
        f"\nℹ️ This is a milestone: it has a single date, not a start and a due "
        f"date. From {given}, OpenProject stored the date {stored or '(none)'}."
    )
    dropped = [
        f"{name} {data[key]}" for name, key in sent if data[key] and data[key] != stored
    ]
    if dropped:
        text += f" Not kept: {', '.join(dropped)}."
    return text + "\n"


def _schedule_mode_note(wp: Mapping[str, Any], data: Mapping[str, Any]) -> str:
    """A warning when the requested scheduling mode was not applied, or "" (#174).

    OpenProject 15+ answers 200 to schedule_manually=false but keeps a work
    package without predecessors or children in manual scheduling
    (SetScheduleService#reschedule; checked on 17.9.8, and in the 15.5.1 and
    16.6.10 source; 14 has no such rule).
    """
    wanted = data.get("schedule_manually")
    stored = wp.get("scheduleManually")
    if wanted is None or stored is None or bool(stored) == bool(wanted):
        return ""
    if wanted:
        return (
            "\n⚠️ schedule_manually=true was not applied: OpenProject kept "
            "automatic scheduling.\n"
        )
    return (
        "\n⚠️ schedule_manually=false was not applied: OpenProject kept manual "
        "scheduling. On OpenProject 15 and later, only a work package with "
        "predecessors or children is scheduled automatically.\n"
    )


# The API attributes a rejected milestone date change is reported on: the
# milestone check names dueDate (not_start_date), the duration check duration
# (WorkPackages::BaseContract, seen on 14-17; 18 not checked).
_DATE_ERROR_ATTRIBUTES = frozenset({"startDate", "dueDate", "date", "duration"})


def _milestone_dates_hint(
    current: Mapping[str, Any], data: Mapping[str, Any], exc: ValidationError
) -> str:
    """A hint for a rejected date change on a milestone, or "" (#174).

    Only when the rejection is about the dates: a milestone update that is
    refused for another reason (say, a milestone as parent) gets no hint.
    An error without details can't be told apart and keeps the hint.
    """
    if not ({"startDate", "dueDate"} & set(data)) or not is_milestone(current):
        return ""
    if exc.details and not any(
        d.attribute in _DATE_ERROR_ATTRIBUTES for d in exc.details
    ):
        return ""
    return (
        f"Work package #{current.get('id')} is a milestone, which has a single "
        "date: to change it, pass start_date and due_date as the same day."
    )


# Links OpenProject may fill in on create without being asked, with the
# create data key that would ask for each. Status and priority are always
# the defaults when not given, and the answer shows them anyway.
_CREATE_DEFAULT_LINKS = {
    "assignee": "assignee_id",
    "responsible": None,
    "category": None,
}


def _set_on_create(wp: Mapping[str, Any], data: Mapping[str, Any]) -> list[str]:
    """Fields OpenProject filled in on a new work package that the call didn't set.

    E.g. a child created without dates gets its parent's dates (15-18), and a
    type with a description template fills in the description.
    """
    asked = set(data)
    changes = []
    for _, field, value in date_fields(wp):
        keys = {"startDate", "dueDate"} if field == "date" else {field}
        if value and not keys & asked:
            changes.append(f"{field}: {value}")
    for field, key in _CREATE_DEFAULT_LINKS.items():
        value = _link_value(wp, field)
        if value and key not in asked:
            changes.append(f"{field}: {value}")
    if "version_id" not in asked and _version_value(wp):
        changes.append(f"version: {_version_value(wp)}")
    description = _description(wp)
    if description and "description" not in asked:
        changes.append(f"description: {_excerpt(description, 80)}")
    return changes


def _create_answer(wp: Mapping[str, Any], data: Mapping[str, Any]) -> str:
    text = format_success(f"Work package #{wp.get('id')} created successfully!\n\n")
    text += _work_package_lines(wp, data)
    text += _milestone_note(wp, data)
    defaults = _set_on_create(wp, data)
    if defaults:
        text += "\n⚠️ Set by OpenProject (not requested):\n"
        # One line each: a value can quote a name or a subject that holds a
        # line break (OpenProject 15-18; #423).
        text += "".join(f"  - {one_line(change)}\n" for change in defaults)
        if "parent_id" in data and any(
            c.split(":")[0] in ("startDate", "dueDate", "date") for c in defaults
        ):
            text += (
                "A new child without dates gets its parent's dates; change them "
                "with update_work_package if they don't fit.\n"
            )
    return text


def _update_answer(
    before: Mapping[str, Any],
    after: Mapping[str, Any],
    data: Mapping[str, Any],
    requested: set[str],
    readonly_note: str = "",
) -> str:
    """update_work_package's answer: the stored fields, notes, and side effects."""
    text = format_success(f"Work package #{after.get('id')} updated successfully!\n\n")
    text += _work_package_lines(after, data)
    text += _milestone_note(after, data)
    text += _schedule_mode_note(after, data)
    text += readonly_note

    side_effects = _unrequested_changes(before, after, requested)
    if side_effects:
        text += "\n⚠️ Also changed by OpenProject (not requested):\n"
        for change in side_effects:
            # One line each, as in the create answer (#423).
            text += f"  - {one_line(change)}\n"
        text += (
            "Check these are acceptable; use get_work_package_allowed_values "
            "to see which values are allowed now.\n"
        )
    return text


# Fields compared before/after an update, with the update_work_package
# parameter (data key) that requests a change to each.
_TRACKED_LINK_FIELDS = {
    "status": "status_id",
    "type": "type_id",
    "priority": "priority_id",
    "assignee": "assignee_id",
    "responsible": None,
    "version": "version_id",
    # OpenProject 17.7+ also has a list of target versions; from 17.8 it
    # replaces `version` while the work_package_multiple_versions setting is
    # on, its default (#161, #350).
    "targetVersions": "version_id",
    # On a project move, 17.9+ also drops the observed-in versions the new
    # project can't use (WorkPackages::SetAttributesService). No parameter
    # sets them, so any change is unrequested (#350).
    "observedInVersions": None,
    "project": "project_id",
    "parent": "parent_id",
}
_TRACKED_PLAIN_FIELDS: dict[str, tuple[str, ...]] = {
    "startDate": ("startDate",),
    "dueDate": ("dueDate",),
    # A milestone's single date (#174), set through start_date/due_date.
    "date": ("startDate", "dueDate"),
    "percentageDone": ("percentage_done",),
    "scheduleManually": ("schedule_manually",),
}


def _hrefs(link: Any) -> list[str]:
    """The targets of a link or a list of links, sorted: a list's order is no change."""
    links = link if isinstance(link, list) else [link]
    return sorted(
        str(v["href"]) for v in links if isinstance(v, dict) and v.get("href")
    )


def _differs(before: Mapping[str, Any], after: Mapping[str, Any], field: str) -> bool:
    """Whether a field differs between two work packages or form payloads.

    Decided on what the field holds, not on how it prints: a link or a list
    of links on its targets (``_hrefs``, so a list's order is no change),
    formatted text on its raw text, anything else on its value. Text that
    differs only past the excerpt, or in its spacing, differs.
    """
    before_links = before.get("_links") or {}
    after_links = after.get("_links") or {}
    if field in before_links or field in after_links:
        return _hrefs(before_links.get(field)) != _hrefs(after_links.get(field))

    def value(resource: Mapping[str, Any]) -> Any:
        raw = resource.get(field)
        if isinstance(raw, dict):
            raw = raw.get("raw")
        return None if raw == "" else raw

    return bool(value(before) != value(after))


def _unrequested_changes(
    before: Mapping[str, Any], after: Mapping[str, Any], requested: set[Any]
) -> list[str]:
    """Fields that differ between before and after although the caller did not set them.

    OpenProject applies side effects on update: a type change can reset the
    status, a status change can recompute % complete, a date change can shift
    the other date. These are reported so they are not missed.
    """
    if not isinstance(before, dict) or not isinstance(after, dict):
        return []
    changes = []
    before_links = before.get("_links") or {}
    after_links = after.get("_links") or {}
    old_links: Any
    new_links: Any
    for field, key in _TRACKED_LINK_FIELDS.items():
        if key in requested or field not in after_links:
            continue
        if field == "version" and "targetVersions" in after_links:
            continue  # reported once, with targetVersions (#350)
        if field in ("version", "targetVersions"):
            # OpenProject 17.7, and 17.8+ with the multiple-versions setting
            # off, send both links: each version counts once (#350).
            old_links, new_links = (
                version_links(before_links),
                version_links(after_links),
            )
            old, new = _version_value(before), _version_value(after)
        else:
            old_links, new_links = before_links.get(field), after_links.get(field)
            old, new = _link_value(before, field), _link_value(after, field)
        if _hrefs(old_links) != _hrefs(new_links):
            changes.append(f"{field}: {old or 'none'} → {new or 'none'}")
    for field, keys in _TRACKED_PLAIN_FIELDS.items():
        if requested.intersection(keys) or field not in after:
            continue
        if before.get(field) != after.get(field):
            old_value = before.get(field)
            new_value = after.get(field)
            changes.append(
                f"{field}: {'none' if old_value is None else display_value(old_value)} → "
                f"{'none' if new_value is None else display_value(new_value)}"
            )
    return changes


@AREA.tool(annotations=READ_ONLY, failing="get work package #{work_package_id}")
async def get_work_package(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="Work package to retrieve: its ID, or a project-based "
            "ID such as 'PROJ-42' (OpenProject 17.4+)"
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> str:
    """Get the full details of a single work package by ID.

    Unlike list/search tools (which return summaries), this returns the full
    description plus project (with identifier), parent, version, assignee,
    dates, progress and lock version -- read it before updating a work package.

    Args:
        work_package_id: ID of the work package

    Returns:
        Formatted work package details, or an error message
    """
    _, wp = await work_package_refs.fetch(client, work_package_id)
    return format_work_package_detail(wp)


DEFAULT_ALLOWED_VALUE_FIELDS = ["status", "type", "priority", "assignee", "version"]
ALLOWED_VALUES_LIMIT = 50


def _href_id(href: str | None) -> str:
    return str(href).rstrip("/").split("/")[-1] if href else ""


def _links_value(links: Iterable[Any]) -> str | None:
    """A list of links as "title (ID: n), ...", or None if it has none."""
    values = [
        f"{v.get('title') or '?'} (ID: {_href_id(v['href'])})"
        for v in links
        if isinstance(v, dict) and v.get("href")
    ]
    return ", ".join(values) or None


def _link_value(resource: Mapping[str, Any], field: str) -> str | None:
    """Display value of a field on a work package or form payload, or None if unset.

    A link prints as "title (ID: n)"; a list of links (``targetVersions``,
    OpenProject 17.7+, or a multi-value custom field) as its items. Text, plain
    or formatted ({"raw": ...}), prints on one line, cut by ``_excerpt``: the
    rule depends on the value only, not on the field's kind (#350).

    A multi-value custom field (list, user, version, hierarchy) is a list of
    links under ``_links``, and a long-text one is formattable ({"raw": ...}):
    seen on 17.9.8, and the same in the 15.5.1, 16.6.10, 17.9.10 and 18.0.1
    source (API::V3::Utilities::CustomFieldInjector).
    """
    link = (resource.get("_links") or {}).get(field)
    if isinstance(link, dict):
        if not link.get("href"):
            return None
        return f"{link.get('title') or '?'} (ID: {_href_id(link['href'])})"
    if isinstance(link, list):
        return _links_value(link)
    value = resource.get(field)
    if isinstance(value, dict):
        # Formatted text; any other object has no display value.
        value = value.get("raw")
        if not isinstance(value, str):
            return None
    if isinstance(value, str):
        return _excerpt(value) or None
    return None if value is None else display_value(value)


def _describe_error(error: dict[str, Any]) -> list[str]:
    """Readable lines for an OpenProject error object (single or MultipleErrors)."""
    subs = (error.get("_embedded") or {}).get("errors") or []
    if subs:
        return [line for sub in subs for line in _describe_error(sub)]
    message = error.get("message") or "Invalid value"
    attribute = ((error.get("_embedded") or {}).get("details") or {}).get("attribute")
    return [f"{message} (attribute: {attribute})" if attribute else message]


# Where an allowed value carries its name when not in "name", by its _type,
# on OpenProject 15-18 (#356).
_ALLOWED_VALUE_NAME_KEYS = {
    "CustomOption": "value",  # list custom fields
    "WorkPackage": "subject",  # parent candidates
    "Budget": "subject",
    "HierarchyItem": "label",  # hierarchy and weighted item list custom fields
}


def _allowed_value_name(value: Mapping[str, Any]) -> str | None:
    """The name of an allowed value, or None if it has none.

    A resource carries it in the property its _type names (``name`` for every
    other kind: users, groups, placeholder users, projects, versions, statuses,
    types, priorities, categories, sprints...); a link carries it as its title.
    """
    key = _ALLOWED_VALUE_NAME_KEYS.get(str(value.get("_type")), "name")
    name = value.get(key) or value.get("title")
    return str(name) if name else None


async def _allowed_values(
    client: Any, field_schema: dict[str, Any]
) -> tuple[list[tuple[str, str]], int] | None:
    """Allowed values of a schema field as ([(id, name)], total), or None if unrestricted."""
    embedded = (field_schema.get("_embedded") or {}).get("allowedValues")
    if isinstance(embedded, list):
        return [
            (str(v.get("id", "")), _allowed_value_name(v) or "?") for v in embedded
        ], len(embedded)

    linked = (field_schema.get("_links") or {}).get("allowedValues")
    if isinstance(linked, list):
        return [
            (_href_id(v.get("href")), _allowed_value_name(v) or "?") for v in linked
        ], len(linked)
    if isinstance(linked, dict) and linked.get("href"):
        href = linked["href"]
        href += ("&" if "?" in href else "?") + f"pageSize={ALLOWED_VALUES_LIMIT}"
        collection = await client.get_by_href(href)
        elements = (collection.get("_embedded") or {}).get("elements") or []
        values = [
            (str(v.get("id", "")), _allowed_value_name(v) or "?") for v in elements
        ]
        return values, collection.get("total", len(values))

    plain = field_schema.get("allowedValues")
    if isinstance(plain, list):
        return [("", display_value(v)) for v in plain], len(plain)
    return None


@AREA.tool(annotations=READ_ONLY, failing="get allowed values")
async def get_work_package_allowed_values(
    work_package_id: Annotated[
        OptionalWorkPackageRef,
        Field(
            description="Existing work package to check (uses its edit form): "
            "its ID, or a project-based ID such as 'PROJ-42' (OpenProject "
            "17.4+). Omit to check a new work package in project_id (create "
            "form).",
        ),
    ] = None,
    project_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="With work_package_id: preview moving it to this project. "
            "Without: the project a new work package would be created in.",
        ),
    ] = None,
    type_id: Annotated[
        int | None,
        Field(
            gt=0, description="Preview a change to (or a new work package of) this type"
        ),
    ] = None,
    status_id: Annotated[
        int | None, Field(gt=0, description="Preview a change to this status")
    ] = None,
    fields: Annotated[
        NameList,
        Field(
            description="API field names to report, e.g. ['status', 'type', "
            "'assignee', 'responsible', 'version', 'priority', 'category']. "
            "Default: status, type, priority, assignee, version."
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> str:
    """Show which values a work package's fields accept, before writing them.

    Uses OpenProject's work package form, a dry run that saves nothing. For an
    existing work package the allowed statuses are the workflow transitions
    from its current state, so this answers "which status can I move it to?".

    Pass type_id / status_id / project_id to preview a change: the output shows
    each field's current value and the value OpenProject would set (a type
    change can reset the status, for example), the allowed values in that
    state, and the validation errors an update with these changes would get.
    Use it before update_work_package when changing type, status or project.

    Returns:
        Per field: current value, value after the proposed change, and allowed
        values as "ID: name"; followed by any validation errors
    """
    if work_package_id is None and project_id is None:
        raise InvalidArgument(
            "pass work_package_id, or project_id for a new work package"
        )

    changes: dict[str, Any] = {}
    if type_id is not None:
        changes["type_id"] = type_id
    if status_id is not None:
        changes["status_id"] = status_id

    current: WorkPackage | None = None
    if work_package_id is not None:
        if project_id is not None:
            changes["project_id"] = project_id
        wp_id, current = await work_package_refs.fetch(client, work_package_id)
        form = await client.get_work_package_form(wp_id, changes, current=current)
        text = f"✅ Allowed values for work package #{wp_id}"
    else:
        assert project_id is not None  # checked above: one of the two is given
        form = await client.get_create_form(
            project_id, changes, scope=await compat.project_scope(client)
        )
        text = f"✅ Allowed values for a new work package in project {project_id}"

    if changes:
        text += " with proposed changes: " + ", ".join(
            f"{k}={v}" for k, v in changes.items()
        )
    text += "\n(dry run, nothing was saved)\n\n"

    embedded = form.get("_embedded") or {}
    schema = embedded.get("schema") or {}
    payload = embedded.get("payload") or {}

    requested = (
        [f.strip() for f in as_list(fields) if f.strip()]
        if fields
        else DEFAULT_ALLOWED_VALUE_FIELDS
    )
    unknown = []
    for field in requested:
        if field == "version" and "version" not in schema:
            field = "targetVersions"  # OpenProject 17.8+, by default (#161)
        field_schema = schema.get(field)
        if not isinstance(field_schema, dict):
            unknown.append(field)
            continue

        label = field_schema.get("name") or field
        # The form payload only carries writable fields; a field missing
        # from it is unchanged, not unset.
        in_payload = field in (payload.get("_links") or {}) or field in payload
        # Each value, and each allowed value below, on one line: a name or a
        # subject can hold a line break (OpenProject 15-18), which would
        # start a line that reads as another field (#423).
        after = one_line(_link_value(payload, field) or "") or "none"
        line = f"**{label}** (`{field}`)"
        if current is not None:
            before = one_line(_link_value(current, field) or "") or "none"
            line += f": {before}"
            if in_payload and _differs(current, payload, field):
                line += f" → **{after}** after the change"
                if field == "status":
                    # Observed on OpenProject 17: the allowed statuses are
                    # the transitions from the *saved* status.
                    line += (
                        " (allowed statuses below are the transitions from the "
                        "saved status; re-check after the update)"
                    )
        else:
            line += f": {after}"
        if field_schema.get("writable") is False:
            line += " (read-only)"
        text += line + "\n"

        allowed = await _allowed_values(client, field_schema)
        if allowed is None:
            text += "  Allowed: any value\n"
            continue
        values, total = allowed
        if not values:
            text += "  Allowed: none\n"
            continue
        shown = values[:ALLOWED_VALUES_LIMIT]
        count = f"{len(shown)} of {total}" if total > len(shown) else str(len(shown))
        listed = ", ".join(
            f"{vid}: {one_line(name)}" if vid else one_line(name) for vid, name in shown
        )
        text += f"  Allowed ({count}): {listed}\n"

    if unknown:
        known = sorted(
            k
            for k, v in schema.items()
            if isinstance(v, dict) and "type" in v and not k.startswith("_")
        )
        text += f"\n⚠️ Unknown field(s): {', '.join(unknown)}. Available: {', '.join(known)}\n"

    errors = dict(embedded.get("validationErrors") or {})
    if work_package_id is None:
        # A create-form preview has no subject yet; that error is noise.
        errors.pop("subject", None)
    if errors:
        text += (
            "\n⚠️ Validation errors (an update with these changes would be rejected):\n"
        )
        for field, error in errors.items():
            for message in _describe_error(error if isinstance(error, dict) else {}):
                text += f"  - {field}: {message}\n"
    elif changes:
        text += "\nNo validation errors: OpenProject would accept these changes.\n"

    return text


@AREA.tool(annotations=DESTRUCTIVE)
async def delete_work_package(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="Work package to delete: its ID, or a project-based ID "
            "such as 'PROJ-42' (OpenProject 17.4+)"
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> str:
    """Delete a work package permanently.

    This cannot be undone, and OpenProject also deletes its child work
    packages (and theirs, and so on) and the time logged on them. From
    OpenProject 17.7 on it keeps the descendants you may not delete (in a
    project where you lack that permission), and only removes their parent;
    before 17.7 it deletes them all, also those this API key can't see.
    Check first with list_work_package_children and list_time_entries. The
    answer lists what was deleted with it (the descendants you can see,
    relations to other work packages, logged time), the descendants kept, the
    work packages that lost a predecessor or successor, and those OpenProject
    rescheduled as a consequence.

    Args:
        work_package_id: ID of the work package to delete

    Returns:
        Success or error message
    """
    # Read first what OpenProject deletes with it (#177), and the schedule
    # of the work packages it may reschedule (#176).
    wp_id, read = await work_package_refs.lookup(client, work_package_id)
    subtree = await deletion.collect(client, wp_id, work_package=read)
    knock_on = await rescheduling.watch(client, [wp_id], known=deletion.known(subtree))
    success = await client.delete_work_package(wp_id)

    if success:
        # Which descendants OpenProject kept (17.7+), so that they are
        # neither listed as deleted nor left out of the rescheduling check.
        await deletion.settle(client, subtree)
        return (
            format_success(f"Work package #{wp_id} deleted successfully\n")
            + deletion.format_deleted(subtree)
            + await rescheduling.report(client, knock_on, subtree.deleted_ids)
        )
    else:
        raise failure(OPENPROJECT_ERROR, f"Failed to delete work package #{wp_id}")


@AREA.tool(annotations=READ_ONLY, failing="list work package types")
async def list_types(
    project_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Only the types enabled in this project (ID; see "
            "list_projects). Omit for all types",
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> str:
    """List work package types (e.g. Task, Bug, Milestone) with their IDs.

    Args:
        project_id: Only the types enabled in this project

    Returns:
        List of work package types with IDs
    """
    scope = await compat.project_scope(client) if project_id else "projects"
    result = await client.get_types(project_id, scope=scope)
    types = result.get("_embedded", {}).get("elements", [])

    if not types:
        return "No work package types found."

    text = "✅ **Available Work Package Types:**\n\n"
    for type_item in types:
        # A name on one line: it can hold a line break (#423).
        name = one_line(str(type_item.get("name", "Unnamed")))
        text += f"- **{name}** (ID: {type_item.get('id', 'N/A')})\n"
        if type_item.get("isDefault"):
            text += "  ✓ Default type\n"
        if type_item.get("isMilestone"):
            text += "  ✓ Milestone\n"

    return text


@AREA.tool(annotations=READ_ONLY, failing="list work package statuses")
async def list_statuses(client: OpenProjectClient = CLIENT) -> str:
    """List work package statuses (e.g. New, In progress, Closed) with their IDs.

    Returns:
        List of work package statuses with IDs and properties
    """
    result = await client.get_statuses()
    statuses = result.get("_embedded", {}).get("elements", [])

    if not statuses:
        return "No statuses found."

    text = "✅ **Available Work Package Statuses:**\n\n"
    for status in statuses:
        # A name on one line: it can hold a line break (#423).
        name = one_line(str(status.get("name", "Unnamed")))
        text += f"- **{name}** (ID: {status.get('id', 'N/A')})\n"
        text += f"  Position: {status.get('position', 'N/A')}\n"
        if status.get("isDefault"):
            text += "  ✓ Default status\n"
        if status.get("isClosed"):
            text += "  ✓ Closed status\n"

    return text


@AREA.tool(annotations=READ_ONLY, failing="list work package priorities")
async def list_priorities(client: OpenProjectClient = CLIENT) -> str:
    """List work package priorities (e.g. Low, Normal, High) with their IDs.

    Returns:
        List of work package priorities with IDs
    """
    result = await client.get_priorities()
    priorities = result.get("_embedded", {}).get("elements", [])

    if not priorities:
        return "No priorities found."

    text = "✅ **Available Work Package Priorities:**\n\n"
    for priority in priorities:
        # A name on one line: it can hold a line break (#423).
        name = one_line(str(priority.get("name", "Unnamed")))
        text += f"- **{name}** (ID: {priority.get('id', 'N/A')})\n"
        text += f"  Position: {priority.get('position', 'N/A')}\n"
        if priority.get("isDefault"):
            text += "  ✓ Default priority\n"
        if priority.get("isActive"):
            text += "  ✓ Active\n"

    return text


@AREA.tool(annotations=ADDITIVE, failing="add comment")
async def add_work_package_comment(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="Work package to comment on: its ID, or a project-based "
            "ID such as 'PROJ-42' (OpenProject 17.4+)"
        ),
    ],
    comment: Annotated[str, Field(description="Comment text (markdown)")],
    internal: Annotated[
        bool,
        Field(
            description="Post it as an internal comment, visible only to users "
            "allowed to see internal comments (default false: visible to "
            "everyone who can see the work package). The call fails, and "
            "nothing is posted, where op-mcp can tell OpenProject is older "
            "than 16.1, which would store it publicly (from its version or API "
            "spec; if neither can be read, the comment is posted and the "
            "answer says if it was stored publicly), and where OpenProject "
            "refuses it (it needs its Enterprise plan, the permission to add "
            "internal comments in the project and, from 17.1, internal "
            "comments enabled in the project)",
        ),
    ] = False,
    client: OpenProjectClient = CLIENT,
) -> str:
    """Add a comment to a work package's activity, e.g. a progress update or
    a note for the team.

    Args:
        work_package_id: ID of the work package to comment on
        comment: Comment text (markdown)
        internal: Post it as an internal comment (default: False); fails
            where OpenProject can't store one, or reports that it was posted
            publicly

    Returns:
        Success message with the created comment details

    Example:
        A progress update:
        {
            "work_package_id": 123,
            "comment": "## Progress\\n\\n- Migration done\\n- API integration started"
        }
    """
    if internal:
        # Before 16.1 OpenProject ignores "internal" and posts the comment
        # for everyone to see (#349): refuse first where that is known.
        await compat.require_internal_comments(client)
    wp_id = await work_package_refs.resolve(client, work_package_id)
    result = await client.add_work_package_comment(
        work_package_id=wp_id, comment=comment, internal=internal
    )
    activity_id = require_created(
        result,
        f"posted the comment on work package #{wp_id}",
        f"Look for it with list_work_package_activities (work_package_id={wp_id})",
    )

    comment_data = result.get("comment", {})
    comment_raw = comment_data.get("raw", comment)
    # What OpenProject stored, never the argument: an older server whose
    # version and spec couldn't be read answers without "internal".
    stored_internal = result.get("internal") is True

    text = format_success(f"Comment added to work package #{wp_id} successfully!\n\n")
    if internal and not stored_internal:
        text += (
            "⚠️ The comment was posted publicly: OpenProject didn't store it "
            "as internal (internal comments need OpenProject "
            f"{'.'.join(map(str, compat.INTERNAL_COMMENTS))} or later), so "
            "everyone who can see the work package can read it.\n\n"
        )
    text += f"**Activity ID**: {activity_id}\n"
    text += f"**Internal**: {'Yes' if stored_internal else 'No'}\n"
    text += (
        f"**Comment**: {comment_raw[:200]}{'...' if len(comment_raw) > 200 else ''}\n"
    )

    # Show author info if available
    links = result.get("_links", {})
    user_link = links.get("user") or {}
    if user_link:
        # A failed lookup leaves "Unknown" (user_queries.names): the comment
        # is posted, and a reported failure would invite posting it twice.
        names = await user_queries.names(client, _untitled_user_ids([result]))
        text += f"**Posted by**: {_user_name(user_link, names)}\n"

    if result.get("createdAt"):
        text += f"**Created**: {result['createdAt']}\n"

    return text


def _untitled_user_ids(activities: Iterable[Mapping[str, Any]]) -> list[int]:
    """The users of these activities whose link has no title: on 15-18, all
    of them (OpenProject links an activity's user by its href alone, #355)."""
    ids = []
    for activity in activities:
        link = (activity.get("_links") or {}).get("user") or {}
        user_id = None if link.get("title") else id_of_href(link.get("href"))
        if user_id is not None:
            ids.append(user_id)
    return ids


def _user_name(link: Mapping[str, Any], names: Mapping[int, str]) -> str:
    """Who made an activity: the user link's title, else the name looked up
    (user_queries.names), else "Unknown" (no link, or a user the API key
    can't see)."""
    if link.get("title"):
        return str(link["title"])
    user_id = id_of_href(link.get("href"))
    return names.get(user_id, "Unknown") if user_id is not None else "Unknown"


@AREA.tool(annotations=READ_ONLY, failing="list activities")
async def list_work_package_activities(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="Work package ID, or a project-based ID such as "
            "'PROJ-42' (OpenProject 17.4+)"
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> str:
    """List a work package's activity history: comments, status changes and
    other field updates, with who made them and when.

    Args:
        work_package_id: ID of the work package

    Returns:
        Formatted list of activities with details
    """
    wp_id = await work_package_refs.resolve(client, work_package_id)
    result = await client.get_work_package_activities(wp_id)
    activities = result.get("_embedded", {}).get("elements", [])

    if not activities:
        return f"No activities found for work package #{wp_id}."

    text = format_success(f"Work Package #{wp_id} Activities ({len(activities)}):\n\n")
    names = await user_queries.names(client, _untitled_user_ids(activities))

    for activity in activities:
        activity_id = activity.get("id", "N/A")
        activity_type = activity.get("_type", "Activity")
        created_at = activity.get("createdAt", "Unknown")

        # Get user from _links. A user's name, a comment and a change's text
        # (which quotes the values, a subject included) can hold line breaks
        # (OpenProject 15-18): each is printed on one line, so its next line
        # can't read as another activity (#423).
        links = activity.get("_links", {})
        user_name = one_line(_user_name(links.get("user") or {}, names))

        text += f"**Activity #{activity_id}** - {activity_type}\n"
        text += f"  By: {user_name}\n"
        text += f"  Date: {created_at}\n"

        # Show comment if available
        comment_data = activity.get("comment", {})
        if comment_data:
            comment_raw = one_line(comment_data.get("raw") or "")
            if comment_raw:
                # Truncate long comments, once their lines are joined
                comment_preview = comment_raw[:150]
                if len(comment_raw) > 150:
                    comment_preview += "..."
                text += f"  Comment: {comment_preview}\n"

        # Show if internal
        if activity.get("internal"):
            text += "  🔒 Internal comment\n"

        # Show details of changes (if available). In API v3 each detail is a
        # Formattable ({"format", "raw", "html"}); show its plain text (#93).
        details = activity.get("details") or []
        if details:
            text += "  Changes:\n"
            for detail in details[:3]:  # Show max 3 changes
                if isinstance(detail, dict):
                    detail = detail.get("raw") or ""
                detail = one_line(str(detail or ""))
                if detail:
                    text += f"    - {detail}\n"
            if len(details) > 3:
                text += f"    - ... and {len(details) - 3} more\n"

        text += "\n"

    return text
