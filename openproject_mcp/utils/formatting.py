"""Response formatting utilities for consistent output across all tools."""

from collections.abc import Mapping, Sequence
from typing import Any

from openproject_mcp.mapping import UNDISCLOSED, ref_of_link

# Shared with the renderers; defined in presentation, where they stay when this
# module goes (ADR 0002, part 2).
from openproject_mcp.presentation.common import display_value as display_value
from openproject_mcp.presentation.common import one_line as one_line
from openproject_mcp.presentation.common import yes_no as yes_no
from openproject_mcp.utils.durations import hours_to_float
from openproject_mcp.utils.paging import truncation_warning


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


# OpenProject 17+ has three kinds of workspace, all listed by /projects and
# read through /projects/{id} (#270). Each has its own _type and self href.
WORKSPACE_KINDS = {"Project": "project", "Program": "program", "Portfolio": "portfolio"}


def workspace_kind_of_href(href: str | None) -> str:
    """ "portfolio" or "program" for a link to one ("/api/v3/portfolios/5"), else "project"."""
    for kind in ("portfolio", "program"):
        if f"/api/v3/{kind}s/" in (href or ""):
            return kind
    return "project"


def workspace_kind(project: Mapping[str, Any]) -> str:
    """ "project", "program" or "portfolio"; always "project" before OpenProject 17."""
    kind = WORKSPACE_KINDS.get(str(project.get("_type")))
    if kind:
        return kind
    self_link = (project.get("_links") or {}).get("self") or {}
    return workspace_kind_of_href(self_link.get("href"))


def format_project_label(project: Mapping[str, Any]) -> str:
    """One-line project label: bold name plus ID and identifier, and the kind
    of workspace if it isn't a project (a portfolio or program, 17+)."""
    kind = workspace_kind(project)
    label = f"**{project.get('name', 'Unnamed')}** ("
    if kind != "project":
        label += f"{kind}, "
    label += f"ID: {project.get('id')}"
    if project.get("identifier"):
        label += f", identifier: {project['identifier']}"
    return label + ")"


def project_list_header(
    shown: int, total: int | None = None, view: str | None = None
) -> str:
    """Header line for a project list that never implies a truncated list is complete.

    Args:
        shown: Number of projects included in the output
        total: Size of the whole collection as reported by the API
        view: Optional view description appended to the header
    """
    suffix = f" in {view}" if view else ""
    if total is not None and total > shown:
        return (
            f"⚠️ Showing {shown} of {total} project(s){suffix} -- the list is "
            f"truncated. Narrow it with name_contains to find a specific project.\n\n"
        )
    return f"✅ Found {shown} project(s){suffix}:\n\n"


def format_project_list(
    projects: Sequence[Mapping[str, Any]], total: int | None = None
) -> str:
    """Format project list with consistent styling.

    Args:
        projects: List of project dictionaries from API
        total: Size of the whole collection as reported by the API. When it is
            larger than len(projects), the header says the list is truncated.

    Returns:
        Formatted markdown string
    """
    if not projects:
        return "No projects found."

    text = project_list_header(len(projects), total)
    for project in projects:
        text += f"- {format_project_label(project)}\n"
        text += f"  Status: {'Active' if project.get('active') else 'Inactive'}\n"
        if project.get("description"):
            desc = project.get("description", {})
            raw = desc.get("raw", "") if isinstance(desc, dict) else str(desc)
            # Its lines joined before the cut, so a line break in it can't
            # start a line that reads as another project (#423).
            desc_text = one_line(raw or "")[:100]
            if desc_text:
                text += f"  Description: {desc_text}...\n"
        text += "\n"
    return text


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


# --- users, roles and memberships (tools/users.py, tools/memberships.py) ---------
#
# The text those tools wrote before they returned result models (#277), moved
# here unchanged so that their renderers can be compared with it byte for
# byte. The imports these functions need are made in them, so this block
# stays apart from the rest of the module.

# Role kinds (#196): whether a role can be given in a project membership and, if
# not, why. Shown next to the role as a suffix.
PROJECT = "project"
GLOBAL = "global"
BUILTIN = "builtin"
OTHER = "other"

KIND_NOTES = {
    PROJECT: "project role: use it in create_membership and update_membership",
    GLOBAL: "global role: not for project memberships",
    BUILTIN: "built-in: can't be given in a project",
    OTHER: "not a project role: can't be given in a project",
}


def format_user_list(result: Mapping[str, Any]) -> str:
    """list_users' text for the users collection ``result``."""
    from openproject_mcp.utils.paging import truncation_warning

    users = result.get("_embedded", {}).get("elements", [])

    if not users:
        return "No users found."

    text = f"✅ **Found {len(users)} user(s):**\n\n"
    text += truncation_warning(
        result, "users", "Narrow the list with the status or name filters."
    )
    for user in users:
        # A name can hold a line break (OpenProject 15-18 allow any
        # whitespace in first and last names): one line, so its next line
        # can't read as another user (#423).
        name = one_line(str(user.get("name", "Unknown")))
        text += f"- **{name}** (ID: {user.get('id', 'N/A')})\n"
        text += f"  Email: {user.get('email', 'N/A')}\n"
        text += f"  Login: {user.get('login', 'N/A')}\n"
        text += f"  Status: {user.get('status', 'N/A')}\n"
        if user.get("admin"):
            text += "  ✓ Administrator\n"
        text += "\n"

    return text


def format_user_detail(user: Mapping[str, Any]) -> str:
    """get_user's text for the user ``user``."""
    text = f"✅ **User #{user.get('id')}**\n\n"
    text += f"**Name**: {user.get('name', 'Unknown')}\n"
    text += f"**Email**: {user.get('email', 'N/A')}\n"
    text += f"**Login**: {user.get('login', 'N/A')}\n"
    text += f"**Status**: {user.get('status', 'N/A')}\n"
    text += f"**Admin**: {yes_no(user.get('admin'))}\n"

    if user.get("createdAt"):
        text += f"**Created**: {user['createdAt']}\n"
    if user.get("updatedAt"):
        text += f"**Updated**: {user['updatedAt']}\n"

    return text


def _role_line(role: Mapping[str, Any], note: str | None = None) -> str:
    """One role in list_roles, its name on one line: a role's name can hold a
    line break (OpenProject 15-18; only an administrator can set it, outside
    the API), which would start a line that reads as another role (#423)."""
    name = one_line(str(role.get("name", "Unnamed")))
    line = f"- **{name}** (ID: {role.get('id', 'N/A')})"
    return f"{line} ({note})\n" if note else f"{line}\n"


def format_role_list(
    roles: Sequence[Mapping[str, Any]], kinds: Mapping[Any, str] | None
) -> str:
    """list_roles' text for ``roles``, with each role's kind by ID (``kinds``;
    None when the roles filters failed)."""
    if not roles:
        return "No roles found."

    text = "✅ **Available Roles:**\n\n"
    if kinds is None:
        text += (
            "(Couldn't find out which of these are project roles. The "
            'built-in "Non member" and "Anonymous" roles and global roles '
            "can't be given in a project.)\n\n"
        )
        for role in roles:
            text += _role_line(role)
        return text

    project = [r for r in roles if kinds.get(r.get("id")) == PROJECT]
    others = [r for r in roles if kinds.get(r.get("id")) != PROJECT]
    text += (
        "**Project roles** (for role_ids in create_membership and update_membership):\n"
    )
    for role in project:
        text += _role_line(role)
    if not project:
        text += "- none visible to this API key\n"
    if others:
        text += "\n**Other roles** (can't be given in a project membership):\n"
        for role in others:
            kind = kinds.get(role.get("id"), OTHER)
            text += _role_line(role, KIND_NOTES[kind])

    return text


def format_role_detail(role: Mapping[str, Any], kinds: Mapping[Any, str] | None) -> str:
    """get_role's text for ``role``, with each role's kind by ID (``kinds``;
    None when the roles filters failed)."""
    text = f"✅ **Role #{role.get('id')}**\n\n"
    text += f"**Name**: {role.get('name', 'Unknown')}\n"

    if kinds is not None:
        note = KIND_NOTES[kinds.get(role.get("id"), OTHER)]
        text += f"**Kind**: {note}\n"

    return text


# How the list names each kind of member (mapping.principal_kind_of_href).
_KIND_LABELS = {
    "user": "User",
    "group": "Group",
    "placeholder_user": "Placeholder user",
}


def format_membership(member: Mapping[str, Any]) -> str:
    """One membership: member (user/group) and ID, membership ID, project, roles.

    The member's, the project's and each role's name are printed on one
    line: a user's, group's or placeholder user's name can hold a line break
    (OpenProject 15-18), and so can a role's (only an administrator can set
    it, outside the API), which would start a line that reads as another
    membership (#423). Project names can't (OpenProject 15-18 squish them),
    so other lists print them as sent; this one joins the project's anyway,
    as it joins the other names on the entry.
    """
    from openproject_mcp.mapping import principal_kind_of_href

    links = member.get("_links", {})
    principal = links.get("principal", {})
    href = principal.get("href") or ""
    kind = _KIND_LABELS[principal_kind_of_href(href)]
    principal_id = href.rstrip("/").split("/")[-1] if href else "?"
    project = links.get("project", {})
    project_href = project.get("href") or ""
    project_id = project_href.rstrip("/").split("/")[-1] if project_href else "?"
    roles = [one_line(str(r.get("title", "Unknown"))) for r in links.get("roles", [])]

    text = (
        f"- **{one_line(str(principal.get('title', 'Unknown')))}** "
        f"({kind} ID: {principal_id}), "
        f"membership ID: {member.get('id', '?')}\n"
        f"  Project: {one_line(str(project.get('title', 'Unknown')))} "
        f"(ID: {project_id})\n"
    )
    if roles:
        text += f"  Roles: {', '.join(roles)}\n"
    return text + "\n"


def format_membership_list(result: Mapping[str, Any]) -> str:
    """list_memberships' text for the memberships collection ``result``."""
    from openproject_mcp.utils.paging import truncation_warning

    memberships = result.get("_embedded", {}).get("elements", [])

    if not memberships:
        return "No memberships found."

    text = f"✅ **Found {len(memberships)} membership(s):**\n\n"
    text += truncation_warning(
        result, "memberships", "Filter by project_id or user_id."
    )
    for member in memberships:
        text += format_membership(member)
    return text


def format_membership_detail(member: Mapping[str, Any]) -> str:
    """get_membership's text for the membership ``member``."""
    text = f"✅ **Membership #{member.get('id')}**\n\n"

    links = member.get("_links", {})

    # Get project from _links
    project_link = links.get("project", {})
    if project_link:
        text += f"**Project**: {project_link.get('title', 'Unknown')}\n"

    # Get principal (user/group) from _links
    principal_link = links.get("principal", {})
    if principal_link:
        text += f"**User/Group**: {principal_link.get('title', 'Unknown')}\n"

    # Get roles from _links
    role_links = links.get("roles", [])
    if role_links:
        role_names = [r.get("title", "Unknown") for r in role_links]
        text += f"**Roles**: {', '.join(role_names)}\n"

    if member.get("createdAt"):
        text += f"**Created**: {member['createdAt']}\n"
    if member.get("updatedAt"):
        text += f"**Updated**: {member['updatedAt']}\n"

    return text


def format_created_membership(result: Mapping[str, Any], membership_id: int) -> str:
    """create_membership's text for OpenProject's answer ``result``, which
    holds membership ``membership_id``."""
    text = format_success("Membership created successfully!\n\n")
    text += f"**ID**: #{membership_id}\n"

    embedded = result.get("_embedded", {})
    if "project" in embedded:
        text += f"**Project**: {embedded['project'].get('name', 'Unknown')}\n"
    if "principal" in embedded:
        text += f"**User/Group**: {embedded['principal'].get('name', 'Unknown')}\n"
    if "roles" in embedded:
        roles = [r.get("name", "Unknown") for r in embedded["roles"]]
        text += f"**Roles**: {', '.join(roles)}\n"

    return text


def format_updated_membership(result: Mapping[str, Any], membership_id: int) -> str:
    """update_membership's text for OpenProject's answer ``result`` about
    membership ``membership_id``."""
    text = format_success(f"Membership #{membership_id} updated successfully!\n\n")

    embedded = result.get("_embedded", {})
    if "roles" in embedded:
        roles = [r.get("name", "Unknown") for r in embedded["roles"]]
        text += f"**Roles**: {', '.join(roles)}\n"

    return text


def format_deleted_membership(membership_id: int) -> str:
    """delete_membership's text for a delete OpenProject confirmed."""
    return format_success(f"Membership #{membership_id} deleted successfully")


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


def time_entry_linked_lines(links: Mapping[str, Any]) -> str:
    """A listed entry's Work Package, User and Activity lines, from its links:
    OpenProject's time-entry lists embed no resources (15-18). The link's
    title is the name and its href gives the ID. No line for a missing link
    or a null href (no activity, an entry on no work package), nor for one
    whose href gives no ID and that has no title.

    Each name is printed on one line: a work package's subject and a user's
    name can hold a line break (OpenProject 15-18), which would start a line
    that reads as another entry (#423)."""
    work_package = links.get("workPackage")
    entity = links.get("entity") or {}
    # 16+ deprecate workPackage for entity, which may be a meeting instead:
    # the path segment before the ID says which ("/api/v3/work_packages/38").
    kind = str(entity.get("href") or "").rstrip("/").rsplit("/", 2)[-2:-1]
    if work_package is None and kind == ["work_packages"]:
        work_package = entity
    text = ""
    for label, link in (
        ("Work Package", work_package),
        ("User", links.get("user")),
        ("Activity", links.get("activity")),
    ):
        ref = ref_of_link(link)
        if ref is None:
            continue
        name = one_line(ref.name) if ref.name else None
        if link and link.get("href") == UNDISCLOSED:
            # 17.6+: a work package the API key can't see (earlier versions
            # send its href and subject).
            text += f"  {label}: one you can't see (undisclosed)\n"
        elif ref.id is None:  # an href that doesn't end in an ID: the name only
            if name:
                text += f"  {label}: {name}\n"
        elif label == "Work Package":
            text += f"  {label}: #{ref.id}{f' {name}' if name else ''}\n"
        else:
            text += f"  {label}: {name or 'Unknown'} (ID: {ref.id})\n"
    return text


def format_time_entries(result: Mapping[str, Any]) -> str:
    """list_time_entries' text: the entries of a time-entry collection read
    whole, with their total hours."""
    entries = result.get("_embedded", {}).get("elements", [])

    if not entries:
        return "No time entries found."

    text = f"✅ **Found {len(entries)} time entr{'y' if len(entries) == 1 else 'ies'}:**\n\n"
    text += truncation_warning(
        result,
        "time entries",
        "Totals below cover only the entries shown; narrow the filters.",
    )
    total_hours = 0.0

    for entry in entries:
        hours = hours_to_float(entry.get("hours"))
        text += f"**Time Entry #{entry.get('id', 'N/A')}**\n"
        text += f"  Hours: {round(hours, 2)}\n"
        text += f"  Date: {entry.get('spentOn', 'N/A')}\n"

        text += time_entry_linked_lines(entry.get("_links") or {})

        # A comment can hold line breaks (OpenProject 15-18): one line, as
        # the names above, and no line for a comment of whitespace only.
        comment = one_line(str(entry.get("comment", {}).get("raw") or ""))
        if comment:
            text += f"  Comment: {comment}\n"

        total_hours += hours
        text += "\n"

    text += f"**Total Hours**: {round(total_hours, 2)}\n"

    return text


def format_created_time_entry(result: Mapping[str, Any], entry_id: int) -> str:
    """create_time_entry's text: the entry OpenProject created, ``entry_id``."""
    text = format_success("Time entry created successfully!\n\n")
    text += f"**ID**: #{entry_id}\n"
    text += f"**Hours**: {round(hours_to_float(result.get('hours')), 2)}\n"
    text += f"**Date**: {result.get('spentOn', 'N/A')}\n"

    embedded = result.get("_embedded", {})
    if "workPackage" in embedded:
        text += (
            f"**Work Package**: {embedded['workPackage'].get('subject', 'Unknown')}\n"
        )
    if "activity" in embedded:
        text += f"**Activity**: {embedded['activity'].get('name', 'Unknown')}\n"
    if "user" in embedded:
        text += f"**User**: {embedded['user'].get('name', 'Unknown')}\n"

    if result.get("comment", {}).get("raw"):
        text += f"**Comment**: {result['comment']['raw']}\n"

    return text


def format_updated_time_entry(result: Mapping[str, Any], time_entry_id: int) -> str:
    """update_time_entry's text: time entry ``time_entry_id`` as OpenProject
    stored it."""
    text = format_success(f"Time entry #{time_entry_id} updated successfully!\n\n")
    text += f"**Hours**: {round(hours_to_float(result.get('hours')), 2)}\n"
    text += f"**Date**: {result.get('spentOn', 'N/A')}\n"

    embedded = result.get("_embedded", {})
    if "activity" in embedded:
        text += f"**Activity**: {embedded['activity'].get('name', 'Unknown')}\n"

    if result.get("comment", {}).get("raw"):
        text += f"**Comment**: {result['comment']['raw']}\n"

    return text


def format_deleted_time_entry(time_entry_id: int) -> str:
    """delete_time_entry's text."""
    return format_success(f"Time entry #{time_entry_id} deleted successfully")


def format_time_entry_activities(
    activities: Sequence[Mapping[str, Any]],
    wp_id: int | None,
    project_id: int | None,
) -> str:
    """list_time_entry_activities' text: the activities allowed for work
    package ``wp_id``, or else in project ``project_id``."""
    scope = (
        f" for work package #{wp_id}"
        if wp_id
        else f" in project #{project_id}"
        if project_id
        else ""
    )
    text = f"✅ **Time entry activities{scope}:**\n\n"
    for activity in activities:
        # A name on one line: it can hold a line break (#423).
        name = one_line(str(activity.get("name", "Unnamed")))
        text += f"- **{name}** (ID: {activity.get('id', 'N/A')})"
        if activity.get("default") or activity.get("isDefault"):
            text += " (default)"
        text += "\n"
    return text
