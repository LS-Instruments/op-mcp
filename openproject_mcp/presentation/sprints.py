"""The Markdown of the sprint results (tools/sprints.py): byte for byte the
text the tools wrote before they returned result models (ADR 0002, part 6;
ADR 0006 Q7, as amended by ADR 0008). The facts the payload carries that it
doesn't print yet are the area's gaps (tests/parity_lists.py), which its
parity text pull request closes.

The two work-package lists print the shared work-package list
(``presentation.work_packages.work_package_list``) under their own heading,
and say how many of the total the first page shows instead of a paging
footer: they take no offset (#277, Q22 (a)). A list prints a sprint's name
on one line (#423); get_sprint prints it as OpenProject sent it.
"""

from collections.abc import Sequence

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import one_line, pagination_footer, sent_time
from openproject_mcp.presentation.work_packages import (
    found_work_packages,
    work_package_list,
)
from openproject_mcp.results import Notice, Page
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


def _first_page(items: Sequence[WorkPackageItem], page: Page, heading: str) -> str:
    """A first page of work packages under ``heading``, and how many of the
    total it shows when there are more."""
    text = work_package_list(items, page, heading)
    if page.truncated:
        text += f"\n📄 Showing first {page.count} of {page.total}.\n"
    return text


@render.register
def _(result: SprintWorkPackageList) -> str:
    if not result.items:
        return f"No work packages found in sprint #{result.sprint_id}."
    heading = (
        f"📋 **Sprint #{result.sprint_id} Work Packages**: "
        f"{found_work_packages(result.page.total)}"
    )
    return _first_page(result.items, result.page, heading)


@render.register
def _(result: BacklogWorkPackageList) -> str:
    if not result.items:
        return f"Product backlog for project #{result.project_id} is empty."
    heading = (
        f"📥 **Product Backlog — Project #{result.project_id}**: "
        f"{found_work_packages(result.page.total)}"
    )
    return _first_page(result.items, result.page, heading)
