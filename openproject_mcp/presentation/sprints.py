"""The Markdown of the sprint results (tools/sprints.py): byte for byte the
text the tools wrote before they returned result models (ADR 0002, part 6;
ADR 0006 Q7, as amended by ADR 0008). The facts the payload carries that it
doesn't print yet are the area's gaps (tests/parity_lists.py), which its
parity text pull request closes.

The two work-package lists print their items as every list of work
packages did before the work-package reads' text pull request (#277 area 5)
rewrote the shared ``presentation.work_packages.work_package_list``: this
module keeps a copy of those item lines, which this area's text pull
request replaces with the shared list (#277, option (b)). They say how many
of the total the first page shows instead of a paging footer: they take no
offset (#277, Q22 (a)). A list prints a sprint's name, and a work package's
subject and names, on one line (#423); get_sprint prints a sprint's name as
OpenProject sent it.
"""

from collections.abc import Sequence

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import one_line, pagination_footer, sent_time
from openproject_mcp.results import Notice, Page, Ref
from openproject_mcp.results.sprints import (
    BacklogWorkPackageList,
    Sprint,
    SprintItem,
    SprintList,
    SprintWorkPackageList,
)
from openproject_mcp.results.work_packages import WorkPackageItem

_ICONS = {"in_planning": "📋", "active": "🟢", "completed": "✅"}


def sprint_lines(sprint: SprintItem, *, listed: bool = False) -> str:
    """A sprint's lines: its name, ID and status, its project (the link's
    title, as sent), and its dates when it has any; ``listed``, in
    list_sprints, with its name on one line (#423)."""
    name = one_line(sprint.name) if listed else sprint.name
    icon = _ICONS.get(sprint.status, "❓")
    text = f"{icon} **{name}** (ID: {sprint.id})\n"
    text += f"  Status: {sprint.status}\n"
    project = sprint.project_link.title if sprint.project_link else None
    if project:
        text += f"  Project: {project}\n"
    # A sprint in planning, or a completed one, may lack either date (#357).
    # No dates: no line. One date: the other is "not set".
    start, finish = sprint.start_date, sprint.finish_date
    if start or finish:
        text += f"  Dates: {start or 'not set'} → {finish or 'not set'}\n"
    return text


def _warning(notices: Sequence[Notice]) -> str:
    """The notices of a status scan that didn't read every sprint, at the
    top, as the tool printed them."""
    return "".join(f"⚠️ {notice.message}\n\n" for notice in notices)


@render.register
def _(result: SprintList) -> str:
    warning = _warning(result.notices)
    footer = pagination_footer(result.page)
    project_id, status = result.project_id_given, result.status_given
    if not result.items:
        scope = f"project #{project_id}" if project_id else "all projects"
        note = f" with status '{status}'" if status else ""
        return f"{warning}No sprints found for {scope}{note}.{footer}"
    scope_label = f"Project #{project_id}" if project_id else "All Projects"
    status_label = f" ({status})" if status else ""
    text = (
        f"{warning}🏃 **Sprints — {scope_label}{status_label}** "
        f"({len(result.items)} shown)\n\n"
    )
    text += "".join(sprint_lines(sprint, listed=True) + "\n" for sprint in result.items)
    return text + footer


@render.register
def _(result: Sprint) -> str:
    text = "🏃 **Sprint Details**\n\n"
    text += sprint_lines(result)
    text += f"\n**Created**: {sent_time(result.created_at)}\n"
    return text + f"**Updated**: {sent_time(result.updated_at)}\n"


# --- the work-package lists' items, as they were before #277 area 5's text --
#
# A copy of the item lines presentation/work_packages.py printed before the
# work-package reads' text pull request, kept until this area's text pull
# request prints the sprint lists through the shared work_package_list.


def _found_work_packages(total: int | None) -> str:
    """The count the heading gives: the size of the whole result, not of the
    page shown (#233)."""
    return f"Found {total} work package(s)"


def _status_label(status: Ref) -> tuple[str, str]:
    """The emoji and the label of a listed work package's status, from its
    name, on one line: a list embeds no status, so whether it is closed is
    read from the name too."""
    name = one_line(status.name or "Unknown")
    lowered = name.lower()
    if "closed" in lowered or "done" in lowered:
        return "✅", f"{name} (CLOSED)"
    if "progress" in lowered:
        return "🔄", name
    if "blocked" in lowered:
        return "🚫", name
    if "new" in lowered or "open" in lowered:
        return "📋", name
    return "⚪", name


def _priority_label(priority: Ref) -> str:
    """A priority's name with an emoji for the urgent, high and low ones."""
    name = one_line(priority.name or "Unknown")
    lowered = name.lower()
    if "immediate" in lowered or "urgent" in lowered:
        return f"🔴 {name}"
    if "high" in lowered:
        return f"🟠 {name}"
    if "low" in lowered:
        return f"🟢 {name}"
    return name


def _assignee(assignee: Ref | None) -> str:
    """Who a work package is assigned to: "Unassigned" for nobody, "Unknown"
    when OpenProject doesn't name them."""
    if assignee is None:
        return "Unassigned"
    return assignee.name or "Unknown"


def _progress(done: int | None) -> str:
    """% complete as text: "N%", or "not set" when OpenProject sends null."""
    return "not set" if done is None else f"{done}%"


def _item(item: WorkPackageItem) -> str:
    """A work package as the sprint lists show it, each subject and name on
    one line (#423)."""
    emoji, status = _status_label(item.status)
    text = f"### {emoji} #{item.id}: {one_line(item.subject)}\n"
    text += f"**Status**: {status}\n"
    text += f"  Type: {one_line(item.type.name or 'Unknown')}\n"
    text += f"  Priority: {_priority_label(item.priority)}\n"
    text += f"  Assignee: {one_line(_assignee(item.assignee))}\n"
    text += f"  Progress: {_progress(item.percentage_done)}\n"
    # A milestone has a single date, shown as "Date" (#174).
    if not item.is_milestone and item.start_date is not None:
        text += f"  Start: {item.start_date}\n"
    if item.due_date is not None:
        label = "Date" if item.is_milestone else "Due"
        text += f"  {label}: {item.due_date}\n"
    return text + "\n"


def _first_page(items: Sequence[WorkPackageItem], page: Page, heading: str) -> str:
    """A first page of work packages under ``heading``, and how many of the
    total it shows when there are more."""
    text = f"{heading}\n\n" + "".join(_item(item) for item in items)
    if page.truncated:
        text += f"\n📄 Showing first {page.count} of {page.total}.\n"
    return text


@render.register
def _(result: SprintWorkPackageList) -> str:
    if not result.items:
        return f"No work packages found in sprint #{result.sprint_id}."
    heading = (
        f"📋 **Sprint #{result.sprint_id} Work Packages**: "
        f"{_found_work_packages(result.page.total)}"
    )
    return _first_page(result.items, result.page, heading)


@render.register
def _(result: BacklogWorkPackageList) -> str:
    if not result.items:
        return f"Product backlog for project #{result.project_id} is empty."
    heading = (
        f"📥 **Product Backlog — Project #{result.project_id}**: "
        f"{_found_work_packages(result.page.total)}"
    )
    return _first_page(result.items, result.page, heading)
