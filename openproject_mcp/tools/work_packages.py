"""Work package tools: find, read, create, update and delete work packages,
comment on them, and list the types, categories, statuses and priorities
they use."""

import json
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from datetime import date
from typing import Annotated, Any, Literal, cast

from pydantic import Field

from openproject_mcp import compat
from openproject_mcp.api.errors import (
    AuthError,
    NotFound,
    OpenProjectError,
    ServerError,
    TransportError,
    UnreadableAnswer,
)
from openproject_mcp.api.types import Activity, Collection, WorkPackage
from openproject_mcp.arguments import InvalidArgument, nothing_to_update
from openproject_mcp.client import OpenProjectClient, ValidationError
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import id_of_href, page_of_matching_window, page_of_window
from openproject_mcp.mapping import work_packages as wp_mapping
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
from openproject_mcp.results.work_packages import (
    AllowedValuesReport,
    CreatedWorkPackage,
    CustomFieldList,
    DeletedWorkPackage,
    UpdatedWorkPackage,
    UpdatedWorkPackageComment,
    WorkPackageActivityList,
    WorkPackageCategoryList,
    WorkPackageComment,
    WorkPackageList,
    WorkPackagePriorityList,
    WorkPackageSearchList,
    WorkPackageStatusList,
    WorkPackageTypeList,
)
from openproject_mcp.results.work_packages import WorkPackage as WorkPackageResult
from openproject_mcp.services import deletion, links, rescheduling, work_package_refs
from openproject_mcp.services import statuses as status_queries
from openproject_mcp.services import users as user_queries
from openproject_mcp.services import work_packages as wp_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    after_write,
    answer_id,
    failure,
    missing_item,
    require_created,
    require_updated,
    tool_error,
)
from openproject_mcp.utils.paging import (
    MAX_PAGE_SIZE,
    check_paging,
    fetch_matching_window,
    fetch_window,
)

AREA = Area("work_packages", "Work packages")
logger = logging.getLogger(__name__)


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

# update_work_package's clear values -> the update data key set to None.
ClearableField = Literal[
    "assignee",
    "parent",
    "version",
    "category",
    "start_date",
    "due_date",
    "description",
]
_CLEARED_KEYS: dict[str, str] = {
    "assignee": "assignee_id",
    "parent": "parent_id",
    "version": "version_id",
    "category": "category_id",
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
    category_ids: Annotated[
        IdList,
        Field(
            description="Only these categories (IDs; see list_categories). "
            "Needs project_id: OpenProject filters by category only in a "
            "project that has categories"
        ),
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
            description="Only top-level work packages (without a parent; "
            "OpenProject can send a parent the API key can't see as none, so "
            "its children count too). Takes precedence over parent_id. "
            "OpenProject can't filter for this, so the tool reads the matching "
            "work packages (up to 2000) until the page is full; on a long list "
            "the total is then a lower bound",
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
) -> WorkPackageList:
    """List work packages, with any combination of filters (all must match).

    The one tool for finding work packages: overdue work (overdue_only), work
    due soon (due_within_days), unassigned work (unassigned_only), recent work
    (created_within_days), by priority/type/status/version/category (IDs
    from list_priorities, list_types, list_statuses, list_versions,
    list_categories), nearly done (percentage_done_min), and more. Results
    are paged: offset/page_size.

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
        category_ids: Category IDs, as a list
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
    if category_ids and project_id is None:
        # OpenProject offers the category filter only in a project that has
        # categories (CategoryFilter#available?, 15-18; #571).
        raise InvalidArgument(
            "category_ids needs project_id: OpenProject filters by category "
            "only in a project that has categories (see list_categories)"
        )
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
            category_ids=category_ids,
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

    # OpenProject's percentageDone filter leaves out the work packages whose
    # progress is not set (#192): the answer says so.
    notices = []
    if percentage_done_min is not None or percentage_done_max is not None:
        notices.append(wp_mapping.UNSET_PROGRESS)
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
        page = page_of_matching_window(window, offset)
        if window.capped:
            notices.append(
                wp_mapping.scan_capped(
                    scanned=window.scanned,
                    server_total=window.server_total,
                    total=window.total,
                    no_parent_only=no_parent_only,
                    percentage_range=at_most_max is not None,
                )
            )
    else:
        result = await fetch_window(fetch_page, offset, page_size)
        work_packages = result.get("_embedded", {}).get("elements", [])
        # fetch_window keeps the collection's shape: a window of work packages.
        page = page_of_window(cast(Collection[WorkPackage], result), offset)

    # The days overdue, or left until the due date, in those modes (#277, Q20).
    days: wp_mapping.Days = None
    if overdue_only:
        days = "overdue"
    elif due_within_days is not None:
        days = "left"
    return wp_mapping.work_package_list(
        work_packages,
        page,
        closed=await status_queries.closed_statuses(client, work_packages),
        days=days,
        today=today,
        notices=notices,
    )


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
) -> WorkPackageSearchList:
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
        The matching work packages, a page at a time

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

    return wp_mapping.work_package_search_list(
        cast(Collection[WorkPackage], result),
        offset,
        closed=await status_queries.closed_statuses_in(client, result),
        query=query,
        project_id=project_id,
        active_only=active_only,
    )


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
    category_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Category to file it under, one of the project's (ID; "
            "see list_categories). Without assignee_id, OpenProject assigns the "
            "new work package to the category's default assignee, if it has one",
        ),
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
                "values are sent directly; list, user, version and hierarchy "
                'item values use {"href": "/api/v3/..."}, several values a list '
                "of these. list_custom_fields gives a type's fields, their keys, "
                "the values they accept and how to write them."
            )
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> CreatedWorkPackage:
    """Create a work package (task, bug, feature, ...) in a project.

    Only project_id, subject and type_id are required; the other fields are
    left empty or at OpenProject's defaults when omitted. The answer shows
    every field, as get_work_package does, and lists the fields OpenProject
    filled in on its own (e.g. a child created without dates gets its
    parent's dates) and, with parent_id, the other work packages whose dates
    or scheduling mode OpenProject changed as a consequence (e.g. a parent
    scheduled automatically takes its dates from its children). A milestone
    has a single date: give it as start_date or due_date (if both are given,
    OpenProject keeps due_date).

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
        category_id: Category ID.
        parent_id: Parent work package ID.
        custom_fields: Custom field values (see the parameter).

    Returns:
        The work package as created, with the fields OpenProject set on its
        own and the other work packages it rescheduled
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
    if category_id:
        data["category_id"] = category_id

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
    status_notice = None
    status_href = result.get("_links", {}).get("status", {}).get("href")
    if status_id is not None and id_of_href(status_href) != status_id:
        try:
            updated = await client.update_work_package(
                created_id, {"status_id": status_id}, current=result
            )
        except Exception as e:
            status_notice = wp_mapping.status_not_set(
                f"Created, but the status could not be set to #{status_id}: {e}"
            )
        else:
            # An answer with no work package (by the rule require_updated
            # uses) says nothing about the status: keep reporting the created
            # one, and don't claim it was set.
            if answer_id(updated) is not None:
                result = updated
            else:
                status_notice = wp_mapping.status_not_set(
                    f"Created, but OpenProject's answer to setting the "
                    f"status to #{status_id} {missing_item(updated)}: check it "
                    f"with get_work_package (work_package_id={created_id})."
                )

    # Other work packages OpenProject moved as a consequence (#176).
    moved = await rescheduling.outcome(client, knock_on, [created_id])
    # A failure of a request is the registry's to report; one reading the
    # answer is not: OpenProject has created the work package by then.
    try:
        return wp_mapping.created_work_package(
            result,
            data,
            rescheduled=moved,
            status_notice=status_notice,
        )
    except Exception as e:
        # Say that it was created, so that a retry doesn't create it twice.
        raise after_write(
            e,
            f"created work package #{created_id}",
            f"Check it with get_work_package (work_package_id={created_id})",
        ) from e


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
        int | None,
        Field(
            gt=0,
            description="New type ID (see list_types). OpenProject deletes the "
            "values of the custom fields the new type doesn't use; the answer "
            "lists them.",
        ),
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
    category_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="New category, one of its project's (ID; see "
            "list_categories; to remove it, use clear=['category'])",
        ),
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
            description="Fields to empty: assignee, parent, version, category, "
            "start_date, due_date, description. (A parameter left out or null "
            "is left unchanged; it never clears.)",
        ),
    ] = None,
    project_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Move the work package to this project. OpenProject "
            "refuses the move (422) when the target project doesn't have the "
            "work package's type (pass type_id with one it has), and on "
            "OpenProject 15 while a custom field the target requires is empty. "
            "It changes the category to the target project's category of the "
            "same name, or else empties it, and hides the custom fields the "
            "target doesn't use (their values are kept); the answer lists any "
            "such changes. "
            "Preview with "
            "get_work_package_allowed_values(work_package_id, project_id=...).",
        ),
    ] = None,
    custom_fields: Annotated[
        dict[str, Any] | None,
        Field(
            description=(
                'Custom fields as {"customFieldN": value}. Text/number/date '
                "values are sent directly; list, user, version and hierarchy "
                'item values use {"href": "/api/v3/..."}, several values a list '
                "of these. list_custom_fields gives a type's fields, their keys, "
                "the values they accept and how to write them."
            )
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> UpdatedWorkPackage:
    """Update an existing work package: status, assignee, dates, progress and
    other fields. Only the fields you pass are changed; to empty a field, name
    it in clear. The answer shows every field as it is now, as
    get_work_package does; fields OpenProject changes on its own as a
    consequence (e.g. a type change resetting the status) are listed
    separately, and so are the custom fields a move hides (OpenProject keeps
    their values) or a type change removes (OpenProject deletes their
    values). A milestone has a single date: change it by passing start_date
    and due_date as the same day.

    Args:
        work_package_id: Work package to update.
        subject, description, type_id, status_id, priority_id, assignee_id,
        start_date, due_date, percentage_done, version_id, category_id,
        schedule_manually, parent_id, custom_fields:
        Optional fields; only provided values are applied.
        clear: Fields to empty.
        project_id: Moves the work package to another project (same work
        package ID; relations and comments are kept). Its child work packages
        move with it and stay attached; the answer lists the changes to the
        moved work package's own fields only, not its children's. The
        version is cleared if it is not available in the target project,
        and the category is replaced by the target project's category of
        the same name, or cleared if it has none. A custom field the target project doesn't use is hidden, not
        deleted: OpenProject keeps its value, which comes back if the field
        is enabled there. A type change, with a move or not, deletes the
        values of the custom fields the new type doesn't use. On OpenProject
        15, any update, a move or a type change included, is refused while a
        custom field the work package requires is empty; 16-18 check only the
        values the call sets. Check the response.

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
        The work package as updated, with the fields OpenProject changed on
        its own and the other work packages it rescheduled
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
    if category_id is not None:
        data["category_id"] = category_id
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
            "category_id",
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
    # reporting fields OpenProject changed on its own (see
    # mapping.work_packages.updated_changes).
    wp_id, current = await work_package_refs.fetch(client, work_package_id)
    requested_keys = set(data)
    knock_on = await rescheduling.watch_update(client, wp_id, data, current)

    skipped = False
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
        skipped = True
    # An answer with no work package: the change may be made all the same
    # (#431).
    check = f"Check it with get_work_package (work_package_id={wp_id})"
    require_updated(result, f"updated work package #{wp_id}", check)

    # Other work packages OpenProject moved as a consequence (#176).
    moved = await rescheduling.outcome(client, knock_on, {wp_id})
    try:
        names = await _dropped_field_names(client, current, result, requested_keys)
        return wp_mapping.updated_work_package(
            current,
            result,
            data,
            requested_keys,
            rescheduled=moved,
            percentage_done_skipped=skipped,
            custom_field_names=names,
        )
    except Exception as e:
        raise after_write(e, f"updated work package #{wp_id}", check) from e


async def _dropped_field_names(
    client: Any,
    before: Mapping[str, Any],
    after: Mapping[str, Any],
    requested: set[str],
) -> dict[str, str]:
    """The names of the custom fields an update dropped
    (``wp_mapping.dropped_custom_fields``, #568), by key, read only when it
    dropped one: from the schema of the project and type the work package
    had, as its new ones don't have them. {} when it dropped none, and when
    that schema can't be read for any reason: the names are optional, the
    update is made, and the answer then names the fields by key."""
    keys = wp_mapping.dropped_custom_fields(before, after, requested)
    schema_link = (before.get("_links") or {}).get("schema")
    href = schema_link.get("href") if isinstance(schema_link, Mapping) else None
    if not keys or not href:
        return {}
    try:
        schema = await client.get_by_href(href)
    except OpenProjectError, ValueError:
        # Not found or refused, a server or network error, an answer that
        # isn't JSON, a link op-mcp can't follow.
        logger.debug("custom field names unread from %s", href, exc_info=True)
        return {}
    if not isinstance(schema, Mapping):
        return {}
    return wp_mapping.custom_field_names(schema, keys)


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
    if not ({"startDate", "dueDate"} & set(data)) or not wp_mapping.is_milestone(
        current
    ):
        return ""
    if exc.details and not any(
        d.attribute in _DATE_ERROR_ATTRIBUTES for d in exc.details
    ):
        return ""
    return (
        f"Work package #{current.get('id')} is a milestone, which has a single "
        "date: to change it, pass start_date and due_date as the same day."
    )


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
) -> WorkPackageResult:
    """Get the full details of a single work package by ID.

    Unlike list/search tools (which return summaries), this returns the full
    description plus project (with identifier), parent, version, assignee,
    dates, progress and lock version -- read it before updating a work package.

    Args:
        work_package_id: ID of the work package

    Returns:
        The work package's details
    """
    _, wp = await work_package_refs.fetch(client, work_package_id)
    return wp_mapping.work_package(wp)


DEFAULT_ALLOWED_VALUE_FIELDS = ["status", "type", "priority", "assignee", "version"]
# The first allowed values of a field the report gives, and asks for of a
# collection the form links.
ALLOWED_VALUES_LIMIT = wp_mapping.ALLOWED_VALUES_LIMIT


async def _linked_allowed_values(
    client: Any,
    schema: Mapping[str, Any],
    requested: Iterable[str],
    *,
    moving_to: int | None = None,
) -> dict[str, Any]:
    """The collections of the requested fields' allowed values that the form
    links rather than gives, by field: the first ALLOWED_VALUES_LIMIT of
    each, read in the order of the fields. With ``moving_to``, the project a
    move would put the work package in, the assignees are that project's
    (#511): the form links the ones of the project it is in now."""
    scope = await compat.project_scope(client) if moving_to is not None else None
    linked: dict[str, Any] = {}
    for field in requested:
        field = wp_mapping.allowed_field(field, schema)
        field_schema = schema.get(field)
        if not isinstance(field_schema, dict) or field in linked:
            continue
        href = _linked_href(field_schema)
        if href is None:
            continue
        moved = None
        if scope is not None and moving_to is not None:
            moved = links.project_assignees(href, scope, moving_to)
        if moved is None:
            linked[field] = await client.get_by_href(href)
            continue
        try:
            linked[field] = await client.get_by_href(moved)
        except NotFound, AuthError:
            # A project that doesn't exist, or that the caller can't see:
            # nobody may be assigned there, and the form's validation errors
            # say why the move fails.
            linked[field] = {"total": 0, "_embedded": {"elements": []}}
    return linked


def _linked_href(field_schema: Mapping[str, Any], *, whole: bool = False) -> str | None:
    """The href of the collection of a field's allowed values, asking for
    its first ALLOWED_VALUES_LIMIT, or with ``whole`` for as many as
    OpenProject sends at once (its links to users say pageSize=-1, 1,000 by
    default, and a hierarchy has no pages), or None when the form gives the
    values itself (embedded, or linked one by one) or gives none."""
    embedded = (field_schema.get("_embedded") or {}).get("allowedValues")
    if isinstance(embedded, list):
        return None
    linked = (field_schema.get("_links") or {}).get("allowedValues")
    if not (isinstance(linked, dict) and linked.get("href")):
        return None
    href = str(linked["href"])
    if whole:
        return href
    return href + ("&" if "?" in href else "?") + f"pageSize={ALLOWED_VALUES_LIMIT}"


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
            "'assignee', 'responsible', 'version', 'priority', 'category']: "
            "OpenProject's camelCase names (startDate, percentageDone), not the "
            "snake_case names of a write's changes. "
            "Default: status, type, priority, assignee, version."
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> AllowedValuesReport:
    """Show which values a work package's fields accept, before writing them.

    Uses OpenProject's work package form, a dry run that saves nothing. For an
    existing work package the allowed statuses are the workflow transitions
    from its current state, so this answers "which status can I move it to?".

    Pass type_id / status_id / project_id to preview a change: the answer
    gives each field's current value and the value OpenProject would set (a
    type change can reset the status, for example), the allowed values in
    that state, and the validation errors an update with these changes would
    get. Use it before update_work_package when changing type, status or
    project. To find a custom field's key, or every custom field of a type,
    use list_custom_fields.

    Returns:
        Per field: its current value, its value after the proposed change and
        the values it accepts; then any validation errors
    """
    changes: dict[str, Any] = {}
    if type_id is not None:
        changes["type_id"] = type_id
    if status_id is not None:
        changes["status_id"] = status_id

    current: WorkPackage | None = None
    wp_id: int | None = None
    moving_to: int | None = None
    if work_package_id is not None:
        if project_id is not None:
            changes["project_id"] = project_id
        wp_id, current = await work_package_refs.fetch(client, work_package_id)
        form = await client.get_work_package_form(wp_id, changes, current=current)
        project_now = id_of_href(
            ((current.get("_links") or {}).get("project") or {}).get("href")
        )
        if project_id is not None and project_id != project_now:
            moving_to = project_id
    elif project_id is not None:
        form = await client.get_create_form(
            project_id, changes, scope=await compat.project_scope(client)
        )
    else:
        raise InvalidArgument(
            "pass work_package_id, or project_id for a new work package"
        )

    requested = (
        [f.strip() for f in as_list(fields) if f.strip()]
        if fields
        else DEFAULT_ALLOWED_VALUE_FIELDS
    )
    schema = (form.get("_embedded") or {}).get("schema") or {}
    return wp_mapping.allowed_values_report(
        form,
        current=current,
        requested=requested,
        linked=await _linked_allowed_values(
            client, schema, requested, moving_to=moving_to
        ),
        work_package_id=wp_id,
        project_id=project_id,
        type_id=type_id,
        status_id=status_id,
    )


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
) -> DeletedWorkPackage:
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
        What OpenProject deleted with it, the descendants it kept, and the
        other work packages it rescheduled
    """
    # Read first what OpenProject deletes with it (#177), and the schedule
    # of the work packages it may reschedule (#176).
    wp_id, read = await work_package_refs.lookup(client, work_package_id)
    subtree = await deletion.collect(client, wp_id, work_package=read)
    knock_on = await rescheduling.watch(client, [wp_id], known=deletion.known(subtree))
    success = await client.delete_work_package(wp_id)

    if not success:
        raise failure(OPENPROJECT_ERROR, f"Failed to delete work package #{wp_id}")
    # Which descendants OpenProject kept (17.7+), so that they are neither
    # listed as deleted nor left out of the rescheduling check.
    await deletion.settle(client, subtree)
    moved = await rescheduling.outcome(client, knock_on, subtree.deleted_ids)
    try:
        return wp_mapping.deleted_work_package(wp_id, deletion.outcome(subtree), moved)
    except Exception as e:
        # Say that it was deleted, so that a retry doesn't fail on it.
        raise after_write(
            e,
            f"deleted work package #{wp_id}",
            f"Check with get_work_package (work_package_id={wp_id}), which "
            "answers Not found once it is gone,",
        ) from e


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
) -> WorkPackageTypeList:
    """List work package types (e.g. Task, Bug, Milestone) with their IDs.

    Args:
        project_id: Only the types enabled in this project

    Returns:
        The work package types, with their IDs
    """
    scope = await compat.project_scope(client) if project_id else "projects"
    result = await client.get_types(project_id, scope=scope)
    return wp_mapping.type_list(result)


@AREA.tool(annotations=READ_ONLY, failing="list categories of project #{project_id}")
async def list_categories(
    project_id: Annotated[
        int,
        Field(
            gt=0, description="Project whose categories to list (ID; see list_projects)"
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> WorkPackageCategoryList:
    """List a project's work package categories, with their IDs and default
    assignees.

    Categories file a project's work packages into groups (an assembly, a
    component): set one with category_id in create_work_package or
    update_work_package, and filter by them with list_work_packages'
    category_ids. Each project has its own. OpenProject assigns a new work
    package filed under a category to the category's default assignee when
    the call gives no assignee; not on later updates or moves. OpenProject's
    API only reads categories: create, rename or delete them in OpenProject's
    web interface (Project settings > Work packages > Categories).

    Args:
        project_id: The project whose categories to list

    Returns:
        The project's categories, with their IDs
    """
    scope = await compat.project_scope(client)
    result = await client.get_categories(project_id, scope=scope)
    return wp_mapping.category_list(result)


@AREA.tool(
    annotations=READ_ONLY,
    failing="list custom fields of type #{type_id} in project #{project_id}",
)
async def list_custom_fields(
    project_id: Annotated[
        int,
        Field(gt=0, description="Project the work packages are in (see list_projects)"),
    ],
    type_id: Annotated[
        int,
        Field(
            gt=0,
            description="Work package type, one the project uses (see list_types "
            "with project_id)",
        ),
    ],
    field: Annotated[
        str | None,
        Field(description="Only this field, by its key ('customField3')"),
    ] = None,
    value_contains: Annotated[
        str | None,
        Field(
            min_length=1,
            description="Only the allowed values with this text in their name, in "
            "any case: finds a value past the first 50",
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> CustomFieldList:
    """List the custom fields that work packages of one type have in a
    project: each field's name, its key (customFieldN), the kind of value it
    holds, whether it is required, and the values it accepts.

    Use it before create_work_package, or to find the key of a field known by
    name: custom_fields in create_work_package and update_work_package takes
    the keys. For an existing work package, get_work_package_allowed_values
    gives a field's value now and what it accepts in that state. Each project
    and type has its own fields: OpenProject has no list of all of them.

    Text, numbers, dates and booleans are set directly. A field that accepts
    only certain values takes a link with the value's ID: {"href":
    "/api/v3/custom_options/7"} for a list, "/api/v3/users/7" for a user or a
    group, "/api/v3/versions/7" for a version,
    "/api/v3/custom_field_items/7" for a hierarchy item; one that takes
    several values also takes a list of such links.

    At most the first 50 values of a field are listed, with how many there
    are: pass field and value_contains to find another. OpenProject gives
    them only to someone who may create work packages in the project: for
    anyone else the fields are listed without them, and the answer says so.
    Reading them creates nothing.
    """
    scope = await compat.project_scope(client)
    try:
        types = await client.get_types(project_id, scope=scope)
    except NotFound as e:
        raise tool_error(
            e,
            f"Failed to list custom fields of type #{type_id} in project "
            f"#{project_id}: the project doesn't exist, or this API key can't see "
            "it (see list_projects).",
        ) from e
    # OpenProject also gives the schema of a type the project doesn't use, and
    # its form falls back to another type for one that doesn't exist.
    used = types["_embedded"]["elements"]
    work_package_type = next((t for t in used if t["id"] == type_id), None)
    if work_package_type is None:
        names = ", ".join(f"{t['name']} (ID: {t['id']})" for t in used) or "none"
        raise InvalidArgument(
            f"the project doesn't use a type #{type_id}. Its types: {names}"
        )
    schema = await client.get_work_package_schema(project_id, type_id)
    fields = wp_mapping.custom_fields_of(schema)
    if field is not None and field not in fields:
        known = ", ".join(f"{key} ({f['name']})" for key, f in fields.items())
        raise InvalidArgument(
            f"the type shows no field {field!r}. Its custom fields: {known or 'none'}"
        )
    restricted = [
        key
        for key, sent in fields.items()
        if wp_mapping.is_restricted(sent) and field in (None, key)
    ]
    form_schema: Mapping[str, Any] = {}
    may_create = True
    if restricted:
        try:
            form = await client.get_create_form(
                project_id, {"type_id": type_id}, scope=scope
            )
            form_schema = (form.get("_embedded") or {}).get("schema") or {}
        except AuthError as e:
            if e.status != 403:
                raise
            may_create = False
    linked, refused = await _custom_field_values(
        client, form_schema, restricted, whole=value_contains is not None
    )
    return wp_mapping.custom_field_list(
        schema,
        form_schema,
        linked,
        project_id=project_id,
        work_package_type=work_package_type,
        may_create=may_create,
        refused=refused,
        field=field,
        value_contains=value_contains,
    )


async def _custom_field_values(
    client: Any, form_schema: Mapping[str, Any], keys: Iterable[str], *, whole: bool
) -> tuple[dict[str, Any], set[str]]:
    """The collections of values the form links for the custom fields
    ``keys``, by field: the first ALLOWED_VALUES_LIMIT of each, or, to search
    them (``whole``), as many as OpenProject sends at once; and the fields
    whose collection it refused (403). A field whose collection isn't there
    (404) is in neither, so that it doesn't hide the others. Each link is read
    once: every user field of a project has the same."""
    read: dict[str, Any] = {}
    linked: dict[str, Any] = {}
    refused: set[str] = set()
    forbidden: set[str] = set()
    for key in keys:
        href = _linked_href(form_schema.get(key) or {}, whole=whole)
        if href is None:
            continue
        if href not in read:
            try:
                read[href] = await client.get_by_href(href)
            except NotFound:
                read[href] = None
            except AuthError as e:
                if e.status != 403:
                    raise
                read[href] = None
                forbidden.add(href)
        if href in forbidden:
            refused.add(key)
        elif read[href] is not None:
            linked[key] = read[href]
    return linked, refused


@AREA.tool(annotations=READ_ONLY, failing="list work package statuses")
async def list_statuses(client: OpenProjectClient = CLIENT) -> WorkPackageStatusList:
    """List work package statuses (e.g. New, In progress, Closed) with their IDs.

    Returns:
        The work package statuses, with their IDs and properties
    """
    result = await client.get_statuses()
    return wp_mapping.status_list(result)


@AREA.tool(annotations=READ_ONLY, failing="list work package priorities")
async def list_priorities(
    client: OpenProjectClient = CLIENT,
) -> WorkPackagePriorityList:
    """List work package priorities (e.g. Low, Normal, High) with their IDs.

    Returns:
        The work package priorities, with their IDs
    """
    result = await client.get_priorities()
    return wp_mapping.priority_list(result)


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
) -> WorkPackageComment:
    """Add a comment to a work package's activity, e.g. a progress update or
    a note for the team.

    Args:
        work_package_id: ID of the work package to comment on
        comment: Comment text (markdown)
        internal: Post it as an internal comment (default: False); fails
            where OpenProject can't store one, or reports that it was posted
            publicly

    Returns:
        The comment as posted, with its activity ID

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

    # Show author info if available: a failed lookup leaves "Unknown"
    # (user_queries.names), as the comment is posted.
    user_link = (result.get("_links") or {}).get("user") or {}
    names = (
        await user_queries.names(client, _untitled_user_ids([result]))
        if user_link
        else {}
    )
    try:
        return wp_mapping.work_package_comment(
            cast(Activity, result), wp_id, names, comment=comment, internal=internal
        )
    except Exception as e:
        # Say that it was posted, so that a retry doesn't post it twice.
        raise after_write(
            e,
            f"posted comment #{activity_id} on work package #{wp_id}",
            f"Look for it with list_work_package_activities (work_package_id={wp_id})",
        ) from e


async def _comment_to_edit(
    client: OpenProjectClient, wp_id: int, activity_id: int, doing: str
) -> tuple[str, bool]:
    """The text of comment ``activity_id`` of work package ``wp_id``, and
    whether it is internal, read before an edit (#59).

    OpenProject takes the edit by the activity's ID alone, and keeps no copy
    of the text it replaces, so this refuses another work package's comment,
    a likely slip with two IDs. It also refuses an activity that only records
    changes: OpenProject would add the text to it, for whoever may edit it."""
    look = f"list_work_package_activities (work_package_id={wp_id})"
    try:
        before = await client.get_activity(activity_id)
    except NotFound as e:
        raise tool_error(
            e,
            f"Failed to {doing}: activity #{activity_id} doesn't exist, or this "
            f"API key can't see it. {look} lists the comments with their IDs.",
        ) from e
    except ServerError as e:
        if e.status != 500:
            raise
        # OpenProject 15-18 fail on the activity of a project, a news entry...
        raise tool_error(
            e,
            f"Failed to {doing}: {e}\n\nOpenProject answers this way for an "
            f"activity that isn't a work package's: check the ID with {look}.",
        ) from e
    link = (before.get("_links") or {}).get("workPackage") or {}
    owner = id_of_href(link.get("href"))
    if owner != wp_id:
        where = "another work package" if owner is None else f"work package #{owner}"
        raise InvalidArgument(
            f"activity #{activity_id} belongs to {where}, not "
            f"#{wp_id}. Nothing was changed. {look} lists the comments with "
            "their IDs."
        )
    entry = wp_mapping.activity(before, {})
    if entry.kind != "comment" or entry.comment is None:
        raise InvalidArgument(
            f"activity #{activity_id} is not a comment: it only records changes, "
            "and this tool edits comments only. Nothing was changed. To say "
            "something about them, use add_work_package_comment."
        )
    return entry.comment, entry.internal


@AREA.tool(
    annotations=None,
    failing="update comment #{activity_id} on work package #{work_package_id}",
)
async def update_work_package_comment(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="Work package the comment is on: its ID, or a "
            "project-based ID such as 'PROJ-42' (OpenProject 17.4+)"
        ),
    ],
    activity_id: Annotated[
        int,
        Field(
            gt=0,
            description="The comment's activity ID (see list_work_package_activities)",
        ),
    ],
    comment: Annotated[
        str,
        Field(
            description="The whole new text (markdown): it replaces the old one. "
            "An empty text is refused"
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> UpdatedWorkPackageComment:
    """Replace the text of a comment on a work package.

    OpenProject keeps no copy of the old text: only this answer gives it, so
    that it can be put back. The comment keeps its author and date, also when
    someone else edits it. OpenProject notifies people as for a new comment:
    those the text mentions, the watchers, the assignee, the accountable and
    others, as their settings say, but not the comment's author.

    The API key's user can edit their own comments; another person's only
    with the permission to moderate comments, which administrators have.
    Only comments are edited, not entries that only record changes. On
    OpenProject 15-17, an entry whose changes were undone reads as a comment,
    with OpenProject's own note as its text: don't edit that one. Comments
    can't be deleted: OpenProject has no delete, and emptying one is refused.
    """
    if not comment.strip():
        raise InvalidArgument(
            "the new text is empty. A comment can't be deleted, and OpenProject "
            "would show an emptied one as retracted. Give the text it should have."
        )
    wp_id = await work_package_refs.resolve(client, work_package_id)
    doing = f"update comment #{activity_id} on work package #{work_package_id}"
    previous, internal = await _comment_to_edit(client, wp_id, activity_id, doing)
    # Nothing else holds the old text once the edit is sent: every failure that
    # may follow an applied edit gives it.
    old = json.dumps(previous, ensure_ascii=False)
    check = f"Check it with list_work_package_activities (work_package_id={wp_id})"
    try:
        result = await client.update_work_package_comment(activity_id, comment)
    except AuthError as e:
        if e.status != 403:
            raise
        own, others = (
            ("Edit own internal comments", "Moderate internal comments")
            if internal
            else ("Edit own comments", "Moderate comments")
        )
        raise tool_error(
            e,
            f"Failed to {doing}: {e}\n\nThis needs a role permission in the work "
            f"package's project: '{own}' for the API key's user's own comment, "
            f"'{others}' for another person's.",
        ) from e
    except (TransportError, ServerError, UnreadableAnswer) as e:
        # An unreadable answer to a write says so itself.
        applied = (
            ""
            if isinstance(e, UnreadableAnswer)
            else "OpenProject may have applied the edit all the same. "
        )
        raise tool_error(
            e,
            f"Failed to {doing}: {e}\n\n{applied}{check} before retrying. The "
            f"text before the edit, which OpenProject doesn't keep: {old}",
        ) from e
    done = (
        f"updated comment #{activity_id} on work package #{wp_id} (its text "
        f"before: {old})"
    )
    require_updated(result, done, check)
    names = await user_queries.names(client, _untitled_user_ids([result]))
    try:
        return wp_mapping.updated_work_package_comment(
            result, wp_id, names, previous_comment=previous
        )
    except Exception as e:
        raise after_write(e, done, check) from e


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
) -> WorkPackageActivityList:
    """List a work package's activity history: comments, status changes and
    other field updates, with who made them and when.

    Args:
        work_package_id: ID of the work package

    Returns:
        The work package's activities, with their comments and changes
    """
    wp_id = await work_package_refs.resolve(client, work_package_id)
    result = await client.get_work_package_activities(wp_id)
    activities = result.get("_embedded", {}).get("elements", [])
    names = await user_queries.names(client, _untitled_user_ids(activities))
    return wp_mapping.activity_list(result, wp_id, names)
