"""Work package management tools - Priority CRITICAL tools for 12 users."""

from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import Field

from openproject_mcp.api.types import WorkPackage
from openproject_mcp.client import ValidationError
from openproject_mcp.params import IdList, NameList, as_list
from openproject_mcp.server import get_client, mcp
from openproject_mcp.services import work_packages as wp_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    failure,
    invalid_input,
    tool_error,
)
from openproject_mcp.utils.formatting import (
    format_success,
    format_work_package_detail,
    format_work_package_list,
)
from openproject_mcp.utils.paging import fetch_window, pagination_footer

# All tools take explicit (flat) parameters rather than one wrapped Pydantic
# model: that gives a self-describing schema, and avoids the opaque object
# parameter that some MCP clients serialize as a JSON string (#1, #36).


@mcp.tool(output_schema=None)
async def list_work_packages(
    # Existing parameters (backward compatible)
    project_id: int | None = None,
    assignee_id: int | None = None,
    active_only: bool = True,
    offset: int = 0,
    page_size: int = 20,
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
            description="Only these statuses (IDs; see list_statuses). Overrides active_only and overdue_only"
        ),
    ] = None,
    version_ids: Annotated[
        IdList, Field(description="Only these versions (IDs; see list_versions)")
    ] = None,
    # NEW: Date filters
    due_before: str | None = None,  # YYYY-MM-DD
    due_after: str | None = None,  # YYYY-MM-DD
    created_after: str | None = None,  # YYYY-MM-DD
    updated_after: str | None = None,  # YYYY-MM-DD
    # NEW: Boolean filters
    unassigned_only: bool = False,
    overdue_only: bool = False,
    # NEW: Percentage filters
    percentage_done_min: int | None = None,
    percentage_done_max: int | None = None,
    # NEW: Additional filters
    author_id: int | None = None,
    parent_id: int | None = None,
    no_parent_only: bool = False,
) -> str:
    """List work packages (tasks) with advanced filtering - CRITICAL tool for flexible task search.

    This is the most powerful search tool with 20+ filter parameters for finding exactly
    the tasks you need. Supports multiple filters combined with AND logic.

    Args:
        # Basic filters
        project_id: Optional project ID to filter by
        assignee_id: Optional user ID to filter by assignee (ignored if unassigned_only=True)
        active_only: If True, only show open work packages (default: True)
        offset: 0-based index of the first result (default: 0)
        page_size: Number of results per page (default: 20, max: 100)

        # Multi-value filters (lists of IDs)
        priority_ids: Priority IDs, as a list (e.g. [3, 4])
        type_ids: Type IDs, as a list (e.g. [3, 4])
        status_ids: Status IDs, as a list (e.g. [3, 4]) (overrides active_only)
        version_ids: Version/sprint IDs, as a list (e.g. [3, 4])

        # Date filters
        due_before: Due date before this date (YYYY-MM-DD format)
        due_after: Due date after this date (YYYY-MM-DD format)
        created_after: Created after this date (YYYY-MM-DD format)
        updated_after: Updated after this date (YYYY-MM-DD format)

        # Boolean filters
        unassigned_only: If True, only show tasks without assignee
        overdue_only: If True, only show tasks past their due date

        # Percentage filters
        percentage_done_min: Minimum completion percentage (0-100)
        percentage_done_max: Maximum completion percentage (0-100)

        # Additional filters
        author_id: Filter by task creator/author
        parent_id: Filter by parent work package ID (child tasks)
        no_parent_only: If True, only show top-level tasks (no parent)

    Returns:
        Formatted list of work packages matching all specified filters

    Examples:
        Find high-priority bugs due this week:
        {
            "priority_ids": "3",
            "type_ids": "1",
            "due_before": "2025-12-15",
            "due_after": "2025-12-08"
        }

        Find overdue unassigned tasks in project #5:
        {
            "project_id": 5,
            "unassigned_only": true,
            "overdue_only": true
        }

        Find nearly complete tasks (>80%):
        {
            "percentage_done_min": 80,
            "active_only": true
        }
    """
    try:
        client = get_client()

        try:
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
                    created_after=created_after,
                    updated_after=updated_after,
                    percentage_done_min=percentage_done_min,
                    percentage_done_max=percentage_done_max,
                    author_id=author_id,
                    parent_id=parent_id,
                    no_parent_only=no_parent_only,
                )
            )
        except ValueError as e:
            raise tool_error(e, str(e)) from e

        # Validate pagination parameters
        if offset < 0:
            raise invalid_input("offset must be >= 0")
        if page_size < 1 or page_size > 100:
            raise invalid_input("page_size must be between 1 and 100")

        result = await fetch_window(
            lambda page, size: client.get_work_packages(
                project_id=project_id, filters=filters, offset=page, page_size=size
            ),
            offset,
            page_size,
        )

        work_packages = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", len(work_packages))

        # Format response
        text = format_work_package_list(work_packages)

        text += pagination_footer(offset, len(work_packages), total)

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list work packages: {str(e)}") from e


@mcp.tool(output_schema=None)
async def search_work_packages(
    query: str,
    project_id: int | None = None,
    active_only: bool = True,
    offset: int = 0,
    page_size: int = 20,
) -> str:
    """Search work packages by subject or ID - Fast search without pagination.

    This tool provides quick search functionality using OpenProject's server-side filtering.
    Use this when you need to find specific tasks by name or ID instead of listing all tasks.

    Args:
        query: Search text to match against work package subject or ID
        project_id: Optional project ID to limit search to a specific project
        active_only: If True, only search open work packages (default: True)
        offset: 0-based index of the first result (default: 0)
        page_size: Number of results per page (default: 20, max: 100)

    Returns:
        Formatted list of matching work packages

    Example:
        To search for tasks containing "login":
        {
            "query": "login"
        }

        To search by work package ID:
        {
            "query": "123"
        }
    """
    try:
        client = get_client()

        # Validate input
        if not query or not query.strip():
            raise invalid_input("Search query cannot be empty")

        filters = encode(wp_queries.search_filters(query, active_only))

        # Validate pagination parameters
        if offset < 0:
            raise invalid_input("offset must be >= 0")
        if page_size < 1 or page_size > 100:
            raise invalid_input("page_size must be between 1 and 100")

        result = await fetch_window(
            lambda page, size: client.get_work_packages(
                project_id=project_id, filters=filters, offset=page, page_size=size
            ),
            offset,
            page_size,
        )

        work_packages = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", len(work_packages))

        # Format response with search context
        if not work_packages:
            text = f"🔍 No work packages found matching '{query}'"
            if project_id:
                text += f" in project #{project_id}"
            if active_only:
                text += " (active only)"
            return text

        text = f"🔍 **Search Results for '{query}'**: Found {total} work package(s)\n\n"
        text += format_work_package_list(work_packages)

        text += pagination_footer(offset, len(work_packages), total)

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to search work packages: {str(e)}") from e


@mcp.tool(output_schema=None)
async def create_work_package(
    project_id: Annotated[
        int, Field(gt=0, description="Project ID where work package will be created")
    ],
    subject: Annotated[
        str,
        Field(min_length=1, max_length=255, description="Work package title/subject"),
    ],
    type_id: Annotated[
        int, Field(gt=0, description="Type ID (use list_types to see available types)")
    ],
    description: Annotated[
        str | None, Field(description="Detailed description in raw format")
    ] = None,
    start_date: Annotated[
        str | None, Field(description="Start date in ISO format (YYYY-MM-DD)")
    ] = None,
    due_date: Annotated[
        str | None, Field(description="Due date in ISO format (YYYY-MM-DD)")
    ] = None,
    assignee_id: Annotated[
        int | None, Field(gt=0, description="Assignee user ID")
    ] = None,
    status_id: Annotated[int | None, Field(gt=0, description="Status ID")] = None,
    priority_id: Annotated[int | None, Field(gt=0, description="Priority ID")] = None,
    version_id: Annotated[
        int | None,
        Field(gt=0, description="Version/milestone ID to assign work package to"),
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
) -> str:
    """Create a new work package (task) - CRITICAL tool for creating tasks.

    This is one of the most important tools for your 12 users to create new work items.

    Args:
        project_id: Project where the work package will be created.
        subject: Work package title/subject.
        type_id: Type ID (use list_types to see available types).
        description: Detailed description in raw format.
        start_date: Start date (YYYY-MM-DD).
        due_date: Due date (YYYY-MM-DD).
        assignee_id: Assignee user ID.
        status_id: Status ID (accepted for compatibility; status on creation follows
            the project/type default -- use update_work_package to change it).
        priority_id: Priority ID.
        version_id: Version/milestone ID.

    Returns:
        Success message with created work package ID and details
    """
    try:
        client = get_client()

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

        # Merge custom fields (customFieldN) into the payload data
        if custom_fields:
            for key, value in custom_fields.items():
                data[key] = value

        # Create work package
        result = await client.create_work_package(data)

        # Format success response
        wp_id = result.get("id")
        wp_subject = result.get("subject")

        text = format_success(f"Work package #{wp_id} created successfully!\n\n")
        text += f"**Subject**: {wp_subject}\n"

        # Add embedded data
        embedded = result.get("_embedded", {})
        if "type" in embedded:
            text += f"**Type**: {embedded['type'].get('name', 'Unknown')}\n"
        if "status" in embedded:
            text += f"**Status**: {embedded['status'].get('name', 'Unknown')}\n"
        if "priority" in embedded:
            text += f"**Priority**: {embedded['priority'].get('name', 'Unknown')}\n"
        if "assignee" in embedded:
            text += f"**Assignee**: {embedded['assignee'].get('name', 'Unassigned')}\n"

        if result.get("startDate"):
            text += f"**Start Date**: {result['startDate']}\n"
        if result.get("dueDate"):
            text += f"**Due Date**: {result['dueDate']}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to create work package: {str(e)}") from e


@mcp.tool(output_schema=None)
async def update_work_package(
    work_package_id: Annotated[
        int, Field(gt=0, description="Work package ID to update")
    ],
    subject: Annotated[
        str | None,
        Field(min_length=1, max_length=255, description="New subject/title"),
    ] = None,
    description: Annotated[str | None, Field(description="New description")] = None,
    type_id: Annotated[int | None, Field(gt=0, description="New type ID")] = None,
    status_id: Annotated[int | None, Field(gt=0, description="New status ID")] = None,
    priority_id: Annotated[
        int | None, Field(gt=0, description="New priority ID")
    ] = None,
    assignee_id: Annotated[
        int | None, Field(gt=0, description="New assignee user ID")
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
            "otherwise push out; when False, it follows automatic scheduling."
        ),
    ] = None,
    project_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Move the work package to this project. The target "
            "project must enable the work package's type, and its status and "
            "custom fields must be valid there, otherwise OpenProject rejects "
            "the move (422). Check first with get_work_package_allowed_values "
            "if unsure.",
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
) -> str:
    """Update an existing work package (task) - CRITICAL tool for updating tasks.

    This is one of the most important tools for your 12 users to update work items,
    including changing status, assignee, dates, and progress. Only the fields you
    pass are changed.

    Args:
        work_package_id: Work package to update.
        subject, description, type_id, status_id, priority_id, assignee_id,
        start_date, due_date, percentage_done, version_id, schedule_manually:
        Optional fields; only provided values are applied.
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
    try:
        client = get_client()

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

        # Add date fields (use camelCase for API)
        if start_date is not None:
            data["startDate"] = start_date
        if due_date is not None:
            data["dueDate"] = due_date

        # Merge custom fields (customFieldN) into the payload data
        if custom_fields:
            for key, value in custom_fields.items():
                data[key] = value

        if not data:
            raise invalid_input("No fields provided to update")

        # Update work package. percentage_done (percentageDone) is read-only on some
        # OpenProject instances (progress is derived from status). If the API rejects
        # it as read-only, drop that field and retry once so the rest of the update
        # still applies rather than failing the whole request.
        # Fetch once: the lock version for the PATCH, and the "before" state for
        # reporting fields OpenProject changed on its own (see _unrequested_changes).
        current = await client.get_work_package(work_package_id)
        requested_keys = set(data)

        readonly_note = ""
        try:
            result = await client.update_work_package(
                work_package_id, data, current=current
            )
        except ValidationError as exc:
            # The 422 carries the stable v3 error identifier and the API attribute
            # (checked on OpenProject 14-17), not just a localizable message.
            if percentage_done is None or not exc.has(
                "PropertyIsReadOnly", "percentageDone"
            ):
                raise
            data.pop("percentage_done", None)
            if not data:
                raise tool_error(
                    exc,
                    "percentage_done is read-only on this OpenProject instance "
                    "(progress is derived from status), and no other fields were "
                    "provided to update.",
                ) from exc
            result = await client.update_work_package(
                work_package_id, data, current=current
            )
            readonly_note = (
                "\n⚠️ percentage_done is read-only on this instance and was "
                "skipped; the other fields were updated."
            )

        # Format success response
        wp_id = result.get("id")
        wp_subject = result.get("subject")

        text = format_success(f"Work package #{wp_id} updated successfully!\n\n")
        text += f"**Subject**: {wp_subject}\n"

        # Add embedded data
        embedded = result.get("_embedded", {})
        if "project" in embedded:
            project = embedded["project"]
            text += (
                f"**Project**: {project.get('name', 'Unknown')} "
                f"(ID: {project.get('id')})\n"
            )
        if "type" in embedded:
            text += f"**Type**: {embedded['type'].get('name', 'Unknown')}\n"
        if "status" in embedded:
            text += f"**Status**: {embedded['status'].get('name', 'Unknown')}\n"
        if "priority" in embedded:
            text += f"**Priority**: {embedded['priority'].get('name', 'Unknown')}\n"
        if "assignee" in embedded:
            text += f"**Assignee**: {embedded['assignee'].get('name', 'Unassigned')}\n"

        if result.get("startDate"):
            text += f"**Start Date**: {result['startDate']}\n"
        if result.get("dueDate"):
            text += f"**Due Date**: {result['dueDate']}\n"
        if "percentageDone" in result:
            text += f"**Progress**: {result['percentageDone']}%\n"

        text += readonly_note

        side_effects = _unrequested_changes(current, result, requested_keys)
        if side_effects:
            text += "\n⚠️ Also changed by OpenProject (not requested):\n"
            for change in side_effects:
                text += f"  - {change}\n"
            text += (
                "Check these are acceptable; use get_work_package_allowed_values "
                "to see which values are allowed now.\n"
            )
        return text

    except Exception as e:
        raise tool_error(e, f"Failed to update work package: {str(e)}") from e


# Fields compared before/after an update, with the update_work_package
# parameter (data key) that requests a change to each.
_TRACKED_LINK_FIELDS = {
    "status": "status_id",
    "type": "type_id",
    "priority": "priority_id",
    "assignee": "assignee_id",
    "responsible": None,
    "version": "version_id",
    "project": "project_id",
    "parent": None,
}
_TRACKED_PLAIN_FIELDS = {
    "startDate": "startDate",
    "dueDate": "dueDate",
    "percentageDone": "percentage_done",
}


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
    for field, key in _TRACKED_LINK_FIELDS.items():
        if key in requested or field not in after_links:
            continue
        old_href = (before_links.get(field) or {}).get("href")
        new_href = (after_links.get(field) or {}).get("href")
        if old_href != new_href:
            old = _link_value(before, field) or "none"
            new = _link_value(after, field) or "none"
            changes.append(f"{field}: {old} → {new}")
    for field, key in _TRACKED_PLAIN_FIELDS.items():
        if key in requested or field not in after:
            continue
        if before.get(field) != after.get(field):
            old_value = before.get(field)
            new_value = after.get(field)
            changes.append(
                f"{field}: {'none' if old_value is None else old_value} → "
                f"{'none' if new_value is None else new_value}"
            )
    return changes


@mcp.tool(output_schema=None)
async def get_work_package(
    work_package_id: Annotated[
        int, Field(gt=0, description="Work package ID to retrieve")
    ],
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
    try:
        client = get_client()
        wp = await client.get_work_package(work_package_id)
        return format_work_package_detail(wp)
    except Exception as e:
        raise tool_error(
            e, f"Failed to get work package #{work_package_id}: {str(e)}"
        ) from e


DEFAULT_ALLOWED_VALUE_FIELDS = ["status", "type", "priority", "assignee", "version"]
ALLOWED_VALUES_LIMIT = 50


def _href_id(href: str | None) -> str:
    return str(href).rstrip("/").split("/")[-1] if href else ""


def _link_value(resource: Mapping[str, Any], field: str) -> str | None:
    """Display value of a field on a work package or form payload, or None if unset."""
    link = (resource.get("_links") or {}).get(field)
    if isinstance(link, dict):
        if not link.get("href"):
            return None
        return f"{link.get('title') or '?'} (ID: {_href_id(link['href'])})"
    if field in resource and not isinstance(resource[field], dict):
        value = resource[field]
        return None if value is None else str(value)
    return None


def _describe_error(error: dict[str, Any]) -> list[str]:
    """Readable lines for an OpenProject error object (single or MultipleErrors)."""
    subs = (error.get("_embedded") or {}).get("errors") or []
    if subs:
        return [line for sub in subs for line in _describe_error(sub)]
    message = error.get("message") or "Invalid value"
    attribute = ((error.get("_embedded") or {}).get("details") or {}).get("attribute")
    return [f"{message} (attribute: {attribute})" if attribute else message]


async def _allowed_values(
    client: Any, field_schema: dict[str, Any]
) -> tuple[list[tuple[str, str]], int] | None:
    """Allowed values of a schema field as ([(id, name)], total), or None if unrestricted."""
    embedded = (field_schema.get("_embedded") or {}).get("allowedValues")
    if isinstance(embedded, list):
        return [
            (str(v.get("id", "")), v.get("name") or v.get("title") or "?")
            for v in embedded
        ], len(embedded)

    linked = (field_schema.get("_links") or {}).get("allowedValues")
    if isinstance(linked, list):
        return [(_href_id(v.get("href")), v.get("title") or "?") for v in linked], len(
            linked
        )
    if isinstance(linked, dict) and linked.get("href"):
        href = linked["href"]
        href += ("&" if "?" in href else "?") + f"pageSize={ALLOWED_VALUES_LIMIT}"
        collection = await client.get_by_href(href)
        elements = (collection.get("_embedded") or {}).get("elements") or []
        values = [
            (str(v.get("id", "")), v.get("name") or v.get("title") or "?")
            for v in elements
        ]
        return values, collection.get("total", len(values))

    plain = field_schema.get("allowedValues")
    if isinstance(plain, list):
        return [("", str(v)) for v in plain], len(plain)
    return None


@mcp.tool(output_schema=None)
async def get_work_package_allowed_values(
    work_package_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Existing work package to check (uses its edit form). "
            "Omit to check a new work package in project_id (create form).",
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
    try:
        if work_package_id is None and project_id is None:
            raise invalid_input(
                "Provide work_package_id, or project_id for a new work package"
            )

        client = get_client()
        changes: dict[str, Any] = {}
        if type_id is not None:
            changes["type_id"] = type_id
        if status_id is not None:
            changes["status_id"] = status_id

        current: WorkPackage | None = None
        if work_package_id is not None:
            if project_id is not None:
                changes["project_id"] = project_id
            current = await client.get_work_package(work_package_id)
            form = await client.get_work_package_form(
                work_package_id, changes, current=current
            )
            text = f"✅ Allowed values for work package #{work_package_id}"
        else:
            assert project_id is not None  # checked above: one of the two is given
            form = await client.get_create_form(project_id, changes)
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
            field_schema = schema.get(field)
            if not isinstance(field_schema, dict):
                unknown.append(field)
                continue

            label = field_schema.get("name") or field
            # The form payload only carries writable fields; a field missing
            # from it is unchanged, not unset.
            in_payload = field in (payload.get("_links") or {}) or field in payload
            after = _link_value(payload, field) or "none"
            line = f"**{label}** (`{field}`)"
            if current is not None:
                before = _link_value(current, field) or "none"
                line += f": {before}"
                if in_payload and after != before:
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
            count = (
                f"{len(shown)} of {total}" if total > len(shown) else str(len(shown))
            )
            listed = ", ".join(f"{vid}: {name}" if vid else name for vid, name in shown)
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
            text += "\n⚠️ Validation errors (an update with these changes would be rejected):\n"
            for field, error in errors.items():
                for message in _describe_error(
                    error if isinstance(error, dict) else {}
                ):
                    text += f"  - {field}: {message}\n"
        elif changes:
            text += "\nNo validation errors: OpenProject would accept these changes.\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to get allowed values: {str(e)}") from e


@mcp.tool(output_schema=None)
async def delete_work_package(work_package_id: int) -> str:
    """Delete a work package (task).

    Args:
        work_package_id: ID of the work package to delete

    Returns:
        Success or error message
    """
    try:
        client = get_client()

        success = await client.delete_work_package(work_package_id)

        if success:
            return format_success(
                f"Work package #{work_package_id} deleted successfully"
            )
        else:
            raise failure(
                OPENPROJECT_ERROR, f"Failed to delete work package #{work_package_id}"
            )

    except Exception as e:
        raise tool_error(e, f"Failed to delete work package: {str(e)}") from e


@mcp.tool(output_schema=None)
async def list_types(project_id: int | None = None) -> str:
    """List available work package types (Bug, Task, Feature, etc.).

    Args:
        project_id: Optional project ID to filter types by project

    Returns:
        List of work package types with IDs
    """
    try:
        client = get_client()

        result = await client.get_types(project_id)
        types = result.get("_embedded", {}).get("elements", [])

        if not types:
            return "No work package types found."

        text = "✅ **Available Work Package Types:**\n\n"
        for type_item in types:
            text += f"- **{type_item.get('name', 'Unnamed')}** (ID: {type_item.get('id', 'N/A')})\n"
            if type_item.get("isDefault"):
                text += "  ✓ Default type\n"
            if type_item.get("isMilestone"):
                text += "  ✓ Milestone\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list work package types: {str(e)}") from e


@mcp.tool(output_schema=None)
async def list_statuses() -> str:
    """List available work package statuses (New, In Progress, Closed, etc.).

    Returns:
        List of work package statuses with IDs and properties
    """
    try:
        client = get_client()

        result = await client.get_statuses()
        statuses = result.get("_embedded", {}).get("elements", [])

        if not statuses:
            return "No statuses found."

        text = "✅ **Available Work Package Statuses:**\n\n"
        for status in statuses:
            text += f"- **{status.get('name', 'Unnamed')}** (ID: {status.get('id', 'N/A')})\n"
            text += f"  Position: {status.get('position', 'N/A')}\n"
            if status.get("isDefault"):
                text += "  ✓ Default status\n"
            if status.get("isClosed"):
                text += "  ✓ Closed status\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list work package statuses: {str(e)}") from e


@mcp.tool(output_schema=None)
async def list_priorities() -> str:
    """List available work package priorities (Low, Normal, High, Immediate).

    Returns:
        List of work package priorities with IDs
    """
    try:
        client = get_client()

        result = await client.get_priorities()
        priorities = result.get("_embedded", {}).get("elements", [])

        if not priorities:
            return "No priorities found."

        text = "✅ **Available Work Package Priorities:**\n\n"
        for priority in priorities:
            text += f"- **{priority.get('name', 'Unnamed')}** (ID: {priority.get('id', 'N/A')})\n"
            text += f"  Position: {priority.get('position', 'N/A')}\n"
            if priority.get("isDefault"):
                text += "  ✓ Default priority\n"
            if priority.get("isActive"):
                text += "  ✓ Active\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list work package priorities: {str(e)}") from e


@mcp.tool(output_schema=None)
async def assign_work_package(work_package_id: int, assignee_id: int) -> str:
    """Assign a work package (task) to a user.

    This is a convenience tool that makes it easy to assign tasks to team members.
    It's equivalent to updating the work package's assignee field.

    Args:
        work_package_id: ID of the work package to assign
        assignee_id: ID of the user to assign the work package to

    Returns:
        Success message with updated work package details

    Example:
        To assign work package #123 to user #7:
        {
            "work_package_id": 123,
            "assignee_id": 7
        }
    """
    try:
        client = get_client()

        # Update work package with new assignee
        data = {"assignee_id": assignee_id}
        result = await client.update_work_package(work_package_id, data)

        # Format success response
        wp_id = result.get("id")
        wp_subject = result.get("subject")

        text = format_success(f"Work package #{wp_id} assigned successfully!\n\n")
        text += f"**Subject**: {wp_subject}\n"

        embedded = result.get("_embedded", {})
        if "assignee" in embedded:
            assignee_name = embedded["assignee"].get("name", "Unknown")
            text += f"**Assigned to**: {assignee_name}\n"

        if "type" in embedded:
            text += f"**Type**: {embedded['type'].get('name', 'Unknown')}\n"
        if "status" in embedded:
            text += f"**Status**: {embedded['status'].get('name', 'Unknown')}\n"
        if "priority" in embedded:
            text += f"**Priority**: {embedded['priority'].get('name', 'Unknown')}\n"

        if result.get("dueDate"):
            text += f"**Due Date**: {result['dueDate']}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to assign work package: {str(e)}") from e


@mcp.tool(output_schema=None)
async def unassign_work_package(work_package_id: int) -> str:
    """Unassign a work package (remove assignee from task).

    This removes the current assignee from a work package, making it unassigned.

    Args:
        work_package_id: ID of the work package to unassign

    Returns:
        Success message confirming the work package is now unassigned
    """
    try:
        client = get_client()

        # Update work package with null assignee (unassign)
        # Note: We need to use the API directly since setting to None might not work
        result = await client.update_work_package(
            work_package_id, {"assignee_id": None}
        )

        wp_id = result.get("id")
        wp_subject = result.get("subject")

        text = format_success(f"Work package #{wp_id} unassigned successfully!\n\n")
        text += f"**Subject**: {wp_subject}\n"
        text += "**Assigned to**: Unassigned\n"

        embedded = result.get("_embedded", {})
        if "type" in embedded:
            text += f"**Type**: {embedded['type'].get('name', 'Unknown')}\n"
        if "status" in embedded:
            text += f"**Status**: {embedded['status'].get('name', 'Unknown')}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to unassign work package: {str(e)}") from e


@mcp.tool(output_schema=None)
async def add_work_package_comment(
    work_package_id: int, comment: str, internal: bool = False
) -> str:
    """Add a comment/activity to a work package - CRITICAL for reporting and communication.

    This allows users to add progress updates, notes, or communicate within a task.
    Comments support markdown formatting and can be marked as internal (team-only).

    Args:
        work_package_id: ID of the work package to comment on
        comment: Comment text (supports markdown formatting)
        internal: If True, comment is only visible to team members (default: False)

    Returns:
        Success message with the created comment details

    Example:
        To add a progress update:
        {
            "work_package_id": 123,
            "comment": "## Progress Update\\n\\n- Completed database migration\\n- Started API integration",
            "internal": false
        }
    """
    try:
        client = get_client()

        result = await client.add_work_package_comment(
            work_package_id=work_package_id, comment=comment, internal=internal
        )

        activity_id = result.get("id", "N/A")
        comment_data = result.get("comment", {})
        comment_raw = comment_data.get("raw", comment)

        text = format_success(
            f"Comment added to work package #{work_package_id} successfully!\n\n"
        )
        text += f"**Activity ID**: {activity_id}\n"
        text += f"**Internal**: {'Yes' if internal else 'No'}\n"
        text += f"**Comment**: {comment_raw[:200]}{'...' if len(comment_raw) > 200 else ''}\n"

        # Show author info if available
        links = result.get("_links", {})
        user_link = links.get("user", {})
        if user_link:
            text += f"**Posted by**: {user_link.get('title', 'Unknown')}\n"

        if result.get("createdAt"):
            text += f"**Created**: {result['createdAt']}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to add comment: {str(e)}") from e


@mcp.tool(output_schema=None)
async def list_work_package_activities(work_package_id: int) -> str:
    """List all activities (comments, changes) for a work package.

    This shows the activity history including comments, status changes, and field updates.
    Useful for reviewing task history and communication.

    Args:
        work_package_id: ID of the work package

    Returns:
        Formatted list of activities with details
    """
    try:
        client = get_client()

        result = await client.get_work_package_activities(work_package_id)
        activities = result.get("_embedded", {}).get("elements", [])

        if not activities:
            return f"No activities found for work package #{work_package_id}."

        text = format_success(
            f"Work Package #{work_package_id} Activities ({len(activities)}):\n\n"
        )

        for activity in activities:
            activity_id = activity.get("id", "N/A")
            activity_type = activity.get("_type", "Activity")
            created_at = activity.get("createdAt", "Unknown")

            # Get user from _links
            links = activity.get("_links", {})
            user_link = links.get("user", {})
            user_name = user_link.get("title", "Unknown")

            text += f"**Activity #{activity_id}** - {activity_type}\n"
            text += f"  By: {user_name}\n"
            text += f"  Date: {created_at}\n"

            # Show comment if available
            comment_data = activity.get("comment", {})
            if comment_data:
                comment_raw = comment_data.get("raw", "")
                if comment_raw:
                    # Truncate long comments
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
                    if detail:
                        text += f"    - {detail}\n"
                if len(details) > 3:
                    text += f"    - ... and {len(details) - 3} more\n"

            text += "\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list activities: {str(e)}") from e


# ============================================================================
# ADVANCED FILTERS - New high-priority tools for better task discovery
# ============================================================================


@mcp.tool(output_schema=None)
async def list_overdue_work_packages(
    project_id: int | None = None,
    assignee_id: int | None = None,
    priority_ids: Annotated[
        IdList, Field(description="Only these priorities (IDs; see list_priorities)")
    ] = None,
    type_ids: Annotated[
        IdList, Field(description="Only these types (IDs; see list_types)")
    ] = None,
    page_size: int = 50,
) -> str:
    """List all overdue work packages (tasks past their due date).

    This tool helps identify tasks that are past their due date and need urgent attention.
    Only searches through open (non-closed) work packages.

    Args:
        project_id: Optional project ID to filter by
        assignee_id: Optional user ID to filter by assignee
        priority_ids: Priority IDs, as a list (e.g. [3, 4])
        type_ids: Type IDs, as a list (e.g. [3, 4])
        page_size: Number of results to return (default: 50, max: 100)

    Returns:
        Formatted list of overdue work packages sorted by most overdue first

    Example:
        Find all high-priority overdue tasks assigned to user #5:
        {
            "assignee_id": 5,
            "priority_ids": "3"
        }
    """
    try:
        from datetime import date, datetime

        client = get_client()

        # Build filters list
        filters = encode(
            wp_queries.overdue_filters(assignee_id, priority_ids, type_ids)
        )

        # Validate page_size
        if page_size < 1 or page_size > 100:
            raise invalid_input("page_size must be between 1 and 100")

        result = await client.get_work_packages(
            project_id=project_id,
            filters=filters,
            page_size=page_size,
            sort_by=wp_queries.EARLIEST_DUE_FIRST,
        )

        work_packages = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", 0)

        if not work_packages:
            return "✅ No overdue work packages found!"

        # Calculate days overdue for each task (on copies: the listing adds a key)
        today = date.today()
        rows: list[dict[str, Any]] = [dict(wp) for wp in work_packages]
        for wp in rows:
            due_date_str = wp.get("dueDate")
            if due_date_str:
                try:
                    due_date = datetime.strptime(due_date_str, "%Y-%m-%d").date()
                    days_overdue = (today - due_date).days
                    wp["_days_overdue"] = days_overdue
                except ValueError:
                    wp["_days_overdue"] = 0
            else:
                wp["_days_overdue"] = 0

        # Sort by most overdue first
        rows.sort(key=lambda w: w.get("_days_overdue", 0), reverse=True)

        # Format response
        text = f"⚠️ **Overdue Work Packages**: {total} task(s) past due date\n\n"
        text += format_work_package_list(rows, show_days_overdue=True)
        if total > page_size:  # the list is cut; say so like the other lists (#121)
            text += f"\n📄 Showing first {page_size} of {total} total\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list overdue work packages: {str(e)}") from e


@mcp.tool(output_schema=None)
async def list_work_packages_due_soon(
    days: int = 7,
    project_id: int | None = None,
    assignee_id: int | None = None,
    priority_ids: Annotated[
        IdList, Field(description="Only these priorities (IDs; see list_priorities)")
    ] = None,
    page_size: int = 50,
) -> str:
    """List work packages due within the next N days.

    This helps identify upcoming deadlines and prioritize work accordingly.
    Only searches through open (non-closed) work packages.

    Args:
        days: Number of days to look ahead (default: 7)
        project_id: Optional project ID to filter by
        assignee_id: Optional user ID to filter by assignee
        priority_ids: Priority IDs, as a list (e.g. [3, 4])
        page_size: Number of results to return (default: 50)

    Returns:
        Formatted list of work packages due soon, sorted by soonest first

    Example:
        Show my tasks due in the next 3 days:
        {
            "days": 3,
            "assignee_id": 5
        }
    """
    try:
        from datetime import date, datetime

        client = get_client()

        # Validate days parameter
        if days < 1:
            raise invalid_input("days must be at least 1")
        if days > 365:
            raise invalid_input("days cannot exceed 365")

        today = date.today()
        filters = encode(
            wp_queries.due_soon_filters(days, today, assignee_id, priority_ids)
        )

        # Validate page_size
        if page_size < 1 or page_size > 100:
            raise invalid_input("page_size must be between 1 and 100")

        result = await client.get_work_packages(
            project_id=project_id,
            filters=filters,
            page_size=page_size,
            sort_by=wp_queries.EARLIEST_DUE_FIRST,
        )

        work_packages = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", 0)

        if not work_packages:
            return f"✅ No work packages due in the next {days} day(s)!"

        # Calculate days until due (on copies: the listing adds a key)
        rows: list[dict[str, Any]] = [dict(wp) for wp in work_packages]
        for wp in rows:
            due_date_str = wp.get("dueDate")
            if due_date_str:
                try:
                    due_date = datetime.strptime(due_date_str, "%Y-%m-%d").date()
                    days_until = (due_date - today).days
                    wp["_days_until"] = days_until
                except ValueError:
                    wp["_days_until"] = 999
            else:
                wp["_days_until"] = 999

        # Sort by soonest first
        rows.sort(key=lambda w: w.get("_days_until", 999))

        # Format response
        text = f"⏰ **Work Packages Due Soon**: {total} task(s) due in next {days} day(s)\n\n"
        text += format_work_package_list(rows, show_days_until=True)
        if total > page_size:  # the list is cut; say so like the other lists (#121)
            text += f"\n📄 Showing first {page_size} of {total} total\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list work packages due soon: {str(e)}") from e


@mcp.tool(output_schema=None)
async def list_unassigned_work_packages(
    project_id: int | None = None,
    priority_ids: Annotated[
        IdList, Field(description="Only these priorities (IDs; see list_priorities)")
    ] = None,
    type_ids: Annotated[
        IdList, Field(description="Only these types (IDs; see list_types)")
    ] = None,
    active_only: bool = True,
    page_size: int = 50,
) -> str:
    """List work packages that have no assignee.

    This helps identify tasks that need to be assigned to team members.
    Useful for sprint planning and workload distribution.

    Args:
        project_id: Optional project ID to filter by
        priority_ids: Priority IDs, as a list (e.g. [3, 4])
        type_ids: Type IDs, as a list (e.g. [3, 4])
        active_only: If True, only show open work packages (default: True)
        page_size: Number of results to return (default: 50, max: 100)

    Returns:
        Formatted list of unassigned work packages

    Example:
        Find all unassigned high-priority bugs in project #5:
        {
            "project_id": 5,
            "priority_ids": "3",
            "type_ids": "1"
        }
    """
    try:
        client = get_client()

        # Build filters list
        filters = encode(
            wp_queries.unassigned_filters(active_only, priority_ids, type_ids)
        )

        # Validate page_size
        if page_size < 1 or page_size > 100:
            raise invalid_input("page_size must be between 1 and 100")

        result = await client.get_work_packages(
            project_id=project_id, filters=filters, page_size=page_size
        )

        work_packages = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", 0)

        if not work_packages:
            return "✅ No unassigned work packages found!"

        # Format response
        text = f"👤 **Unassigned Work Packages**: {total} task(s) without assignee\n\n"
        text += format_work_package_list(work_packages)

        if total > page_size:
            text += (
                f"\n📄 Showing first {page_size} of {total} total unassigned tasks\n"
            )

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list unassigned work packages: {str(e)}") from e


@mcp.tool(output_schema=None)
async def list_work_packages_created_recently(
    days: int = 7,
    project_id: int | None = None,
    assignee_id: int | None = None,
    type_ids: Annotated[
        IdList, Field(description="Only these types (IDs; see list_types)")
    ] = None,
    active_only: bool = True,
    page_size: int = 50,
) -> str:
    """List work packages created in the last N days.

    This helps identify new tasks and track task creation patterns.

    Args:
        days: Number of days to look back (default: 7)
        project_id: Optional project ID to filter by
        assignee_id: Optional user ID to filter by assignee
        type_ids: Type IDs, as a list (e.g. [3, 4])
        active_only: If True, only show open work packages (default: True)
        page_size: Number of results to return (default: 50, max: 100)

    Returns:
        Formatted list of recently created work packages, sorted by newest first

    Example:
        Show all bugs created in the last 3 days:
        {
            "days": 3,
            "type_ids": "1"
        }
    """
    try:
        client = get_client()

        # Validate days parameter
        if days < 1:
            raise invalid_input("days must be at least 1")
        if days > 365:
            raise invalid_input("days cannot exceed 365")

        # Calculate date range
        # Note: Use <t operator for "ago" (created less than N days ago)
        filters = encode(
            wp_queries.created_recently_filters(
                days, active_only, assignee_id, type_ids
            )
        )

        # Validate page_size
        if page_size < 1 or page_size > 100:
            raise invalid_input("page_size must be between 1 and 100")

        result = await client.get_work_packages(
            project_id=project_id, filters=filters, page_size=page_size
        )

        work_packages = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", 0)

        if not work_packages:
            return f"✅ No work packages created in the last {days} day(s)!"

        # Sort by creation date (newest first)
        work_packages.sort(key=lambda w: w.get("createdAt", ""), reverse=True)

        # Format response
        text = f"🆕 **Recently Created Work Packages**: {total} task(s) created in last {days} day(s)\n\n"
        text += format_work_package_list(work_packages)

        if total > page_size:
            text += f"\n📄 Showing first {page_size} of {total} total\n"

        return text

    except Exception as e:
        raise tool_error(
            e, f"Failed to list recently created work packages: {str(e)}"
        ) from e


@mcp.tool(output_schema=None)
async def list_high_priority_work_packages(
    project_id: int | None = None,
    assignee_id: int | None = None,
    type_ids: Annotated[
        IdList, Field(description="Only these types (IDs; see list_types)")
    ] = None,
    active_only: bool = True,
    page_size: int = 50,
) -> str:
    """List work packages with high priority.

    This tool finds tasks marked as high priority or urgent. Note that you need to know
    the priority ID for "High" in your OpenProject instance (typically 3 or 4).
    Use list_priorities tool first if you don't know the priority IDs.

    Args:
        project_id: Optional project ID to filter by
        assignee_id: Optional user ID to filter by assignee
        type_ids: Type IDs, as a list (e.g. [3, 4])
        active_only: If True, only show open work packages (default: True)
        page_size: Number of results to return (default: 50, max: 100)

    Returns:
        Formatted list of high priority work packages

    Example:
        Show all high-priority bugs in project #5:
        {
            "project_id": 5,
            "type_ids": "1"
        }

    Note:
        This assumes priority ID 3 = "High". If your instance uses different IDs,
        use list_priorities to find the correct ID, then use list_work_packages
        with priority_ids parameter instead.
    """
    try:
        client = get_client()

        # Build filters - assume priority ID 3 is "High"
        # Users can override by using list_work_packages with specific priority_ids
        filters = encode(
            wp_queries.high_priority_filters(active_only, assignee_id, type_ids)
        )

        # Validate page_size
        if page_size < 1 or page_size > 100:
            raise invalid_input("page_size must be between 1 and 100")

        result = await client.get_work_packages(
            project_id=project_id, filters=filters, page_size=page_size
        )

        work_packages = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", 0)

        if not work_packages:
            return "✅ No high priority work packages found!"

        # Format response
        text = f"🔴 **High Priority Work Packages**: {total} task(s)\n\n"
        text += "💡 Note: This lists tasks with priority ID 3 (typically 'High').\n"
        text += "   Use list_priorities to see all priority IDs in your instance.\n\n"
        text += format_work_package_list(work_packages)

        if total > page_size:
            text += f"\n📄 Showing first {page_size} of {total} total\n"

        return text

    except Exception as e:
        raise tool_error(
            e, f"Failed to list high priority work packages: {str(e)}"
        ) from e


@mcp.tool(output_schema=None)
async def list_work_packages_nearly_complete(
    project_id: int | None = None,
    assignee_id: int | None = None,
    min_percentage: int = 80,
    active_only: bool = True,
    page_size: int = 50,
) -> str:
    """List work packages that are nearly complete (high percentage done).

    This helps identify tasks that are almost finished and may need a final push.
    Useful for sprint reviews and workload tracking.

    Args:
        project_id: Optional project ID to filter by
        assignee_id: Optional user ID to filter by assignee
        min_percentage: Minimum completion percentage (default: 80, range: 1-99)
        active_only: If True, only show open work packages (default: True)
        page_size: Number of results to return (default: 50, max: 100)

    Returns:
        Formatted list of nearly complete work packages

    Example:
        Show tasks >90% complete in project #5:
        {
            "project_id": 5,
            "min_percentage": 90
        }
    """
    try:
        client = get_client()

        # Validate min_percentage
        if min_percentage < 1 or min_percentage > 99:
            raise invalid_input("min_percentage must be between 1 and 99")

        # Build filters
        filters = encode(
            wp_queries.nearly_complete_filters(min_percentage, active_only, assignee_id)
        )

        # Validate page_size
        if page_size < 1 or page_size > 100:
            raise invalid_input("page_size must be between 1 and 100")

        result = await client.get_work_packages(
            project_id=project_id,
            filters=filters,
            page_size=page_size,
            sort_by=wp_queries.MOST_COMPLETE_FIRST,
        )

        work_packages = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", 0)

        if not work_packages:
            return f"✅ No work packages with ≥{min_percentage}% completion found!"

        # Sort by percentage done (highest first)
        # percentageDone is null when progress isn't set; None doesn't sort with ints
        work_packages.sort(key=lambda w: w.get("percentageDone") or 0, reverse=True)

        # Format response
        text = f"📊 **Nearly Complete Work Packages**: {total} task(s) ≥{min_percentage}% done\n\n"
        text += format_work_package_list(work_packages)

        # Add completion percentages in summary
        if work_packages:
            text += "\n**Completion Summary**:\n"
            for wp in work_packages[:10]:  # Show first 10
                percentage = wp.get("percentageDone", 0)
                subject = wp.get("subject", "Unknown")[:50]
                text += f"  - #{wp.get('id')}: {percentage}% - {subject}\n"
            if len(work_packages) > 10:
                text += f"  ... and {len(work_packages) - 10} more\n"

        if total > page_size:
            text += f"\n📄 Showing first {page_size} of {total} total\n"

        return text

    except Exception as e:
        raise tool_error(
            e, f"Failed to list nearly complete work packages: {str(e)}"
        ) from e
