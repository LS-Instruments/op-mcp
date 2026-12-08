"""Response formatting utilities for consistent output across all tools."""

import contextlib
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime
from typing import Any

# Shared with the renderers; defined in presentation, where they stay when this
# module goes (ADR 0002, part 2).
from openproject_mcp.presentation.common import display_value as display_value
from openproject_mcp.presentation.common import one_line as one_line
from openproject_mcp.presentation.common import yes_no as yes_no
from openproject_mcp.utils.paging import pagination_footer


def assignee_label(links: Mapping[str, Any]) -> str:
    """Assignee name from a work package's _links, or "Unassigned".

    OpenProject marks an unassigned work package with an assignee link whose
    href is null, so a present link alone doesn't mean someone is assigned (#77).
    """
    assignee = links.get("assignee") or {}
    if not assignee.get("href"):
        return "Unassigned"
    return assignee.get("title") or "Unknown"


def version_links(links: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """A work package's version links, from its ``_links``, each version once.

    Up to OpenProject 17.6 it is the ``version`` link. 17.7 adds
    ``targetVersions``, a list, next to it; from 17.8 the list replaces
    ``version`` while the work_package_multiple_versions setting is on, its
    default, and with the setting off ``version`` repeats the first of the
    list (#161, #350).
    """
    seen: set[str] = set()
    result = []
    for link in [links.get("version"), *(links.get("targetVersions") or [])]:
        if isinstance(link, Mapping) and link.get("href") and link["href"] not in seen:
            seen.add(link["href"])
            result.append(link)
    return result


def is_milestone(wp: Mapping[str, Any]) -> bool:
    """Whether a work package is a milestone.

    A milestone has a single ``date`` instead of ``startDate``/``dueDate``
    (OpenProject 15-18 render one or the other); the embedded type says so
    too, when it is embedded.
    """
    if "date" in wp and "startDate" not in wp and "dueDate" not in wp:
        return True
    work_type = (wp.get("_embedded") or {}).get("type") or {}
    return bool(work_type.get("isMilestone"))


def due_date(wp: Mapping[str, Any]) -> str | None:
    """The day a work package is due: a milestone's single ``date``, otherwise
    its ``dueDate``; None when unset (OpenProject sends null, #91)."""
    value = wp.get("date") if is_milestone(wp) else wp.get("dueDate")
    return str(value) if value else None


def date_fields(wp: Mapping[str, Any]) -> list[tuple[str, str, Any]]:
    """(label, API field, value) of the dates a work package has.

    A milestone has one date, shown as "Date"; other work packages have a
    start and a due date.
    """
    if is_milestone(wp):
        return [("Date", "date", wp.get("date"))]
    return [
        ("Start Date", "startDate", wp.get("startDate")),
        ("Due Date", "dueDate", wp.get("dueDate")),
    ]


def progress_label(done: Any) -> str:
    """% complete as text: "N%", or "not set" when OpenProject sends null.

    OpenProject leaves ``percentageDone`` null until someone sets progress
    (on 15+ that is the default for a new work package); say so rather than
    showing "None%".
    """
    return "not set" if done is None else f"{done}%"


def scheduling_mode(wp: Mapping[str, Any]) -> str | None:
    """The scheduling mode (``scheduleManually``) as text, or None if not shown.

    Manual: the dates stay as set, but OpenProject may switch the work package to
    automatic when it gets a predecessor. Automatic: its
    dates follow its predecessors and, for a parent, its children.
    """
    manual = wp.get("scheduleManually")
    if manual is None:
        return None
    if manual:
        return "manual (its dates stay as set; OpenProject may switch it to automatic when it gets a predecessor)"
    return "automatic (its dates follow its predecessors and children)"


def found_work_packages(total: int, at_least: bool = False) -> str:
    """The count every work package list's header gives: "Found N work
    package(s)", N the size of the whole result, not of the page shown (#233).

    Args:
        total: Work packages that match, as OpenProject reports them
        at_least: ``total`` is a lower bound (not every row was checked)
    """
    return f"Found {'at least ' if at_least else ''}{total} work package(s)"


def format_work_package_list(
    work_packages: Sequence[Mapping[str, Any]],
    show_days_overdue: bool = False,
    show_days_until: bool = False,
    heading: str | None = None,
    total: int | None = None,
    at_least: bool = False,
) -> str:
    """Format work package list with embedded data and prominent status display.

    Args:
        work_packages: List of work package dictionaries from API
        show_days_overdue: If True, show how many days overdue each task is (for overdue filter)
        show_days_until: If True, show how many days until due (for due soon filter)
        heading: First line of the list, replacing the default
            "✅ Found N work package(s):", for a tool with a title of its own
            (one header, not two: #194)
        total: N in the default heading: the size of the whole result, of
            which work_packages may be one page (#233); default
            len(work_packages)
        at_least: ``total`` is a lower bound: "Found at least N"

    Returns:
        Formatted markdown string with enhanced status visibility. With no
        work packages: "No work packages found." when the whole result is
        empty, else (a page past the end) the heading alone, without rows;
        the caller's pagination footer says where the page is (#233).
    """
    if not work_packages:
        if not total:
            return "No work packages found."
        if heading is None:
            heading = f"✅ {found_work_packages(total, at_least)}"
        return f"{heading}\n"

    if heading is None:
        count = len(work_packages) if total is None else total
        heading = f"✅ {found_work_packages(count, at_least)}:"
    text = f"{heading}\n\n"
    for wp in work_packages:
        wp_id = wp.get("id", "N/A")
        # A subject, an assignee's name and a status, type or priority name
        # can hold a line break (OpenProject 15-18; only an administrator can
        # set the last three, outside the API): each is printed on one line,
        # so its next line can't read as another work package (#423).
        subject = wp.get("subject", "No title")
        if isinstance(subject, str):
            subject = one_line(subject)

        # Extract data from both _embedded and _links (OpenProject uses both)
        embedded = wp.get("_embedded", {})
        links = wp.get("_links", {})

        # Get status - try _embedded first, then _links as fallback
        status_data = embedded.get("status", {})
        if not status_data or not status_data.get("name"):
            # Fallback: try getting from _links
            status_link = links.get("status", {})
            status_name = one_line(str(status_link.get("title", "Unknown")))
            is_closed = "closed" in status_name.lower() or "done" in status_name.lower()
        else:
            status_name = one_line(str(status_data.get("name", "Unknown")))
            is_closed = status_data.get("isClosed", False)

        # Status emoji indicator
        if is_closed:
            status_emoji = "✅"
            status_label = f"{status_name} (CLOSED)"
        elif "progress" in status_name.lower():
            status_emoji = "🔄"
            status_label = status_name
        elif "blocked" in status_name.lower():
            status_emoji = "🚫"
            status_label = status_name
        elif "new" in status_name.lower() or "open" in status_name.lower():
            status_emoji = "📋"
            status_label = status_name
        else:
            status_emoji = "⚪"
            status_label = status_name

        # Main entry with prominent status
        text += f"### {status_emoji} #{wp_id}: {subject}\n"
        text += f"**Status**: {status_label}\n"

        # Type - try _embedded first, then _links
        type_data = embedded.get("type", {})
        if type_data and type_data.get("name"):
            text += f"  Type: {one_line(str(type_data.get('name')))}\n"
        elif "type" in links:
            type_name = one_line(str(links["type"].get("title", "Unknown")))
            text += f"  Type: {type_name}\n"

        # Priority - try _embedded first, then _links
        priority_data = embedded.get("priority", {})
        if priority_data and priority_data.get("name"):
            priority_name = priority_data.get("name", "Unknown")
        elif "priority" in links:
            priority_name = links["priority"].get("title", "Unknown")
        else:
            priority_name = None
        if isinstance(priority_name, str):
            priority_name = one_line(priority_name)

        if priority_name:
            # Add priority emoji
            if (
                "immediate" in priority_name.lower()
                or "urgent" in priority_name.lower()
            ):
                priority_display = f"🔴 {priority_name}"
            elif "high" in priority_name.lower():
                priority_display = f"🟠 {priority_name}"
            elif "low" in priority_name.lower():
                priority_display = f"🟢 {priority_name}"
            else:
                priority_display = priority_name
            text += f"  Priority: {priority_display}\n"

        text += f"  Assignee: {one_line(assignee_label(links))}\n"
        # Every entry, so a list filtered or sorted by progress shows the
        # values that matched (#237). The collection elements carry
        # percentageDone (null when unset) on 15-18: no extra request.
        text += f"  Progress: {progress_label(wp.get('percentageDone'))}\n"

        # Date fields with enhanced display for overdue/due soon. A milestone
        # has a single date, shown as "Date" (#174).
        if is_milestone(wp):
            due_label, due_date = "Date", wp.get("date")
        else:
            due_label, due_date = "Due", wp.get("dueDate")
            if wp.get("startDate"):
                text += f"  Start: {wp['startDate']}\n"
        if due_date:
            # Show days overdue if requested
            if show_days_overdue and "_days_overdue" in wp:
                days = wp["_days_overdue"]
                if days == 1:
                    text += f"  {due_label}: {due_date} ⚠️ **{days} day overdue**\n"
                else:
                    text += f"  {due_label}: {due_date} ⚠️ **{days} days overdue**\n"
            # Show days until if requested
            elif show_days_until and "_days_until" in wp:
                days = wp["_days_until"]
                if days == 0:
                    text += f"  {due_label}: {due_date} 🔴 **Due today!**\n"
                elif days == 1:
                    text += f"  {due_label}: {due_date} 🟠 **Due tomorrow**\n"
                else:
                    text += f"  {due_label}: {due_date} ⏰ **Due in {days} days**\n"
            else:
                text += f"  {due_label}: {due_date}\n"

        text += "\n"
    return text


# --- list_work_packages, search_work_packages, list_work_package_children ----------
#
# The text those tools wrote before they returned result models (#277 area 5),
# kept unchanged for the byte-identity tests: the renderers in
# presentation/work_packages.py write the same, byte for byte, until the
# area's parity text pull request (ADR 0006 Q7 and Q8, as amended by ADR 0008).

# OpenProject's percentageDone filter (>=, <=) never matches a work package
# whose progress is not set (null; the default on 15+ until someone sets it),
# not even for 0-100 (#192). Its filters are AND-combined, so "null or at
# least N" can't be asked for; the answer says so instead.
UNSET_PROGRESS_NOTE = (
    "\nℹ️ Work packages whose progress is not set are not included: "
    "OpenProject's filter leaves them out. List without percentage_done_min "
    "and percentage_done_max to see them too.\n"
)


def with_days(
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


def scan_note(
    *,
    scanned: int,
    server_total: int,
    total: int,
    no_parent_only: bool,
    percentage_range: bool,
) -> str:
    """list_work_packages' warning when the scan for the conditions
    OpenProject can't apply ("no parent", the maximum of a percentage range)
    stopped at its safety limit."""
    checked = " and ".join(
        what
        for what, used in (
            ("for a parent", no_parent_only),
            ("against percentage_done_max", percentage_range),
        )
        if used
    )
    kind = " ".join(
        part
        for part, used in (
            ("top-level ones", no_parent_only),
            ("in the percentage range", percentage_range),
        )
        if used
    )
    return (
        f"\n⚠️ Only the first {scanned} of {server_total} "
        f"matching work packages were checked {checked} (safety "
        f"limit), so there are at least {total} {kind}. Narrow "
        "the other filters (project_id, type_ids, ...) to see them all.\n"
    )


def format_listed_work_packages(
    work_packages: list[dict[str, Any]],
    *,
    offset: int,
    total: int,
    at_least: bool,
    today: date,
    overdue_only: bool,
    due_within_days: int | None,
    percentage_filtered: bool,
    scan_warning: str,
) -> str:
    """list_work_packages' answer: the list, its footer, and the notes."""
    # The header counts the whole result, not this page (#233).
    if overdue_only:
        text = format_work_package_list(
            with_days(work_packages, "_days_overdue", lambda due: (today - due).days),
            show_days_overdue=True,
            total=total,
            at_least=at_least,
        )
    elif due_within_days is not None:
        text = format_work_package_list(
            with_days(work_packages, "_days_until", lambda due: (due - today).days),
            show_days_until=True,
            total=total,
            at_least=at_least,
        )
    else:
        text = format_work_package_list(work_packages, total=total, at_least=at_least)

    text += pagination_footer(offset, len(work_packages), total, at_least=at_least)
    if percentage_filtered:
        text += UNSET_PROGRESS_NOTE

    return text + scan_warning


def format_work_package_search(
    work_packages: list[dict[str, Any]],
    *,
    query: str,
    project_id: int | None,
    active_only: bool,
    offset: int,
    total: int,
) -> str:
    """search_work_packages' answer."""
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


def format_work_package_children(
    children: list[dict[str, Any]], *, wp_id: int, offset: int, total: int
) -> str:
    """list_work_package_children's answer."""
    # An empty page past the end of a non-empty result isn't "no children":
    # the header gives the total and the footer says where the page is (#233).
    if not children and not total:
        return f"Work package #{wp_id} has no children."

    text = format_work_package_list(
        children,
        heading=f"✅ **Children of Work Package #{wp_id}**: "
        f"{found_work_packages(total)}",
        total=total,
    )

    text += pagination_footer(offset, len(children), total)

    return text


def format_work_package_detail(wp: Mapping[str, Any]) -> str:
    """Format single work package with full details.

    Args:
        wp: Work package dictionary from API

    Returns:
        Formatted markdown string
    """
    # displayId (17.4+) is the numeric ID as text, unless the instance uses
    # project-based IDs ("PROJ-42", #283): then it leads, with the number.
    display_id = wp.get("displayId")
    if display_id and str(display_id) != str(wp.get("id")):
        text = f"✅ Work Package {display_id} (#{wp.get('id')})\n\n"
    else:
        text = f"✅ Work Package #{wp.get('id')}\n\n"
    text += f"**Subject**: {wp.get('subject', 'No title')}\n\n"

    # Extract data from both _embedded and _links
    embedded = wp.get("_embedded", {})
    links = wp.get("_links", {})

    # Type, Status, Priority, Project are in _embedded
    if "type" in embedded:
        text += f"**Type**: {embedded['type'].get('name', 'Unknown')}\n"
    if "status" in embedded:
        text += f"**Status**: {embedded['status'].get('name', 'Unknown')}\n"
    if "priority" in embedded:
        text += f"**Priority**: {embedded['priority'].get('name', 'Unknown')}\n"
    if "project" in embedded:
        project = embedded["project"]
        project_text = f"{project.get('name', 'Unknown')} (ID: {project.get('id')}"
        if project.get("identifier"):
            project_text += f", identifier: {project['identifier']}"
        text += f"**Project**: {project_text})\n"
    elif (links.get("project") or {}).get("href"):
        project_link = links["project"]
        text += (
            f"**Project**: {project_link.get('title', 'Unknown')} "
            f"(ID: {_id_from_href(project_link['href'])})\n"
        )

    text += f"**Assignee**: {assignee_label(links)}\n"

    # Parent and version are in _links (href is null when unset). A parent the
    # API key can't see also comes with a null href (checked on 17.9.8), so
    # "none" can't be told apart from it.
    parent_link = links.get("parent") or {}
    if parent_link.get("href"):
        text += (
            f"**Parent**: #{_id_from_href(parent_link['href'])} "
            f"{parent_link.get('title', '')}".rstrip()
            + "\n"
        )
    else:
        text += "**Parent**: none (top-level, or one you can't see)\n"
    for version_link in version_links(links):
        text += (
            f"**Version**: {version_link.get('title', 'Unknown')} "
            f"(ID: {_id_from_href(version_link['href'])})\n"
        )

    # Dates: a milestone's single date shows as "Date" (#174)
    for label, _, value in date_fields(wp):
        if value:
            text += f"**{label}**: {value}\n"
    mode = scheduling_mode(wp)
    if mode:
        text += f"**Scheduling mode**: {mode}\n"
    if wp.get("createdAt"):
        text += f"**Created**: {wp['createdAt']}\n"
    if wp.get("updatedAt"):
        text += f"**Updated**: {wp['updatedAt']}\n"

    # Description
    if wp.get("description"):
        desc = wp["description"]
        desc_text = desc.get("raw", "") if isinstance(desc, dict) else str(desc)
        if desc_text:
            text += f"\n**Description**:\n{desc_text}\n"

    # Progress
    if "percentageDone" in wp:
        text += f"\n**Progress**: {progress_label(wp['percentageDone'])}\n"
    if "lockVersion" in wp:
        text += f"**Lock Version**: {wp['lockVersion']}\n"

    return text


def _id_from_href(href: str) -> str:
    """Return the trailing ID segment of an API href (/api/v3/x/42 -> '42')."""
    return str(href).rstrip("/").split("/")[-1]


def format_success(message: str) -> str:
    """Format success message consistently.

    Args:
        message: Success message string

    Returns:
        Formatted success string with ✅ prefix
    """
    return f"✅ {message}"


# --- sprints (OpenProject 17.3+) ----------------------------------------------------

# OpenProject 17.3+ links a sprint's status as this URN followed by its value
# (in_planning, active or completed). The link's title is translated (into the
# API user's language, else the request's Accept-Language, else the instance's
# default language), so the status is read from the href.
SPRINT_STATUS_URN = "urn:openproject-org:api:v3:sprints:status:"
_SPRINT_STATUS_ICONS = {"in_planning": "📋", "active": "🟢", "completed": "✅"}


def sprint_status(sprint: Mapping[str, Any]) -> str:
    """Read a sprint's status from the URN of ``_links.status``.

    Returns the value after the URN prefix, as sent, so a value OpenProject
    adds later is shown rather than hidden. Returns "unknown" when the link,
    its href or the value is missing, or the href isn't the status URN.
    """
    href = ((sprint.get("_links") or {}).get("status") or {}).get("href")
    if isinstance(href, str) and href.startswith(SPRINT_STATUS_URN):
        return href.removeprefix(SPRINT_STATUS_URN) or "unknown"
    return "unknown"


def format_sprint(sprint: Mapping[str, Any], *, listed: bool = False) -> str:
    """Format a single sprint for display; ``listed``, in list_sprints, with
    its name on one line.

    A sprint's name can hold a line break on 17-18: OpenProject checks only
    its presence, and 17.3 named the sprints it migrated from versions after
    them, whose names keep line breaks (#423). get_sprint prints it as sent.
    """
    sid = sprint.get("id", "N/A")
    name = sprint.get("name", "Unnamed")
    if listed and isinstance(name, str):
        name = one_line(name)
    status = sprint_status(sprint)
    icon = _SPRINT_STATUS_ICONS.get(status, "❓")
    start = sprint.get("startDate")
    finish = sprint.get("finishDate")
    project = ((sprint.get("_links") or {}).get("definingWorkspace") or {}).get(
        "title", ""
    )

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


def sprint_scan_note(
    *, scanned: int, reported: int, wanted: str, total: int, capped: bool, narrow: bool
) -> str:
    """list_sprints' warning when its scan for a status read fewer sprints
    than OpenProject reported: ``total`` counts the matches among the
    ``scanned`` ones only, so it is a lower bound (#357). Only the cap is the
    safety limit, and only then does narrowing to a project help."""
    why = "safety limit" if capped else "the server returned no more"
    hint = " Pass project_id to narrow the search." if capped and narrow else ""
    return (
        f"⚠️ Only the first {scanned} of {reported} sprints were "
        f"checked for status '{wanted}' ({why}); {total} of "
        f"them have it.{hint}\n\n"
    )


def format_sprint_list(
    sprints: Sequence[Mapping[str, Any]],
    *,
    project_id: int | None,
    status: str | None,
    offset: int,
    total: int,
    at_least: bool,
    warning: str,
) -> str:
    """list_sprints' answer: the warning of a cut scan, the sprints and the
    footer."""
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
        text += format_sprint(sprint, listed=True) + "\n"
    return text + footer


def format_sprint_detail(sprint: Mapping[str, Any]) -> str:
    """get_sprint's answer."""
    text = "🏃 **Sprint Details**\n\n"
    text += format_sprint(sprint)
    text += f"\n**Created**: {sprint.get('createdAt', 'N/A')}\n"
    text += f"**Updated**: {sprint.get('updatedAt', 'N/A')}\n"
    return text


def _first_page_of_work_packages(
    work_packages: Sequence[Mapping[str, Any]], heading: str, total: int
) -> str:
    """A first page of work packages under ``heading``, and how many of the
    ``total`` it shows when there are more."""
    text = format_work_package_list(work_packages, heading=heading)
    if total > len(work_packages):
        text += f"\n📄 Showing first {len(work_packages)} of {total}.\n"
    return text


def format_sprint_work_packages(
    work_packages: Sequence[Mapping[str, Any]], *, sprint_id: int, total: int
) -> str:
    """list_sprint_work_packages' answer: the first page only."""
    if not work_packages:
        return f"No work packages found in sprint #{sprint_id}."
    return _first_page_of_work_packages(
        work_packages,
        f"📋 **Sprint #{sprint_id} Work Packages**: {found_work_packages(total)}",
        total,
    )


def format_backlog_work_packages(
    work_packages: Sequence[Mapping[str, Any]], *, project_id: int, total: int
) -> str:
    """list_backlog_work_packages' answer: the first page only."""
    if not work_packages:
        return f"Product backlog for project #{project_id} is empty."
    return _first_page_of_work_packages(
        work_packages,
        f"📥 **Product Backlog — Project #{project_id}**: {found_work_packages(total)}",
        total,
    )
