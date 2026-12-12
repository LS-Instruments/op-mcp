"""The Markdown of the sprint results (tools/sprints.py).

The text carries every fact the structured content carries (ADR 0006, #277
area 6):

- a sprint's defining project by its name and ID ("Optics lab (ID: 7)"),
  in list_sprints and get_sprint; one the API key can't see, whose
  reference has neither (``{id: null, name: null}``), as hidden, as
  versions word it;
- list_sprints states the project and the status it listed, which it
  publishes, the status next to "Sprints" ("Sprints with status 'active'
  — All Projects"), so it doesn't read as the projects'; its notices stay
  at the top, with the safety limit's warning, which gives a total that is
  a lower bound as one ("of at least 40"), right before the notice that
  says why (scan_capped); and the shared footer says when the list is whole
  (#368). Only an empty list read from offset 0 says no sprints were found:
  an empty page past the end says it is empty, and the footer gives the
  total, as the other lists do;
- the two work-package lists print their items through the shared
  ``work_package_list`` (presentation/work_packages.py), so a listed work
  package gives what it gives in list_work_packages: the IDs of its type,
  status, priority and assignee, the ID OpenProject shows, its parent, and a
  milestone without its date as one. They return their first page only and
  take no offset (#277, Q22 (a)): after the shared footer, a page with more
  after it says so and how to see more (``first_page_warning``), and the
  notices follow. An empty list says no work packages were found, not that
  the backlog or the sprint is empty: the filters (open work only, by
  default) may have left some out.

Each heading counts one work package in the singular, as the footer does
(#418). A list prints a sprint's name, and a work package's subject and
names, on one line (#423); get_sprint prints a sprint's name as OpenProject
sent it.
"""

from collections.abc import Sequence

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    list_value,
    notices_block,
    pagination_footer,
    sent_time,
    truncation_warning,
)
from openproject_mcp.presentation.work_packages import (
    WORK_PACKAGE,
    WORK_PACKAGES,
    found_work_packages,
    work_package_list,
)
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

# What list_sprints' footer and the safety limit's warning call the items.
SPRINTS = "sprints"
SPRINT = "sprint"
# A defining project the API key can't see: its reference has no ID and no
# name. Worded as versions word theirs.
HIDDEN_PROJECT = "hidden (a project you can't see)"
# The notice of list_sprints' status scan stopped at its safety limit, which
# says why the list was cut (mapping.sprints.SCAN_CAPPED).
_SCAN_CAPPED = "scan_capped"


def _project(project: Ref, *, listed: bool) -> str:
    """The defining project: its name and ID ("Optics lab (ID: 7)"), "hidden
    (a project you can't see)" when the API key can't see it. A project's
    name holds no line break: OpenProject squishes it (#423); ``listed``,
    a list quotes one that could read as list syntax (``list_value``,
    #463)."""
    if project.id is None and project.name is None:
        return HIDDEN_PROJECT
    name = project.name or "Unknown Project"
    if listed:
        name = list_value(name)
    return name if project.id is None else f"{name} (ID: {project.id})"


def sprint_lines(sprint: SprintItem, *, listed: bool = False) -> str:
    """A sprint's lines: its name, ID and status, its defining project, and
    its dates when it has any; ``listed``, in list_sprints, with its names
    as a list prints them (``list_value``: on one line, #423, and quoted
    when they could read as list syntax, #463)."""
    name = list_value(sprint.name) if listed else sprint.name
    icon = _ICONS.get(sprint.status, "❓")
    text = f"{icon} **{name}** (ID: {sprint.id})\n"
    text += f"  Status: {sprint.status}\n"
    text += f"  Project: {_project(sprint.project, listed=listed)}\n"
    # A sprint in planning, or a completed one, may lack either date (#357).
    # No dates: no line. One date: the other is "not set".
    start, finish = sprint.start_date, sprint.due_date
    if start or finish:
        text += f"  Dates: {start or 'not set'} → {finish or 'not set'}\n"
    return text


def _warnings(page: Page, notices: Sequence[Notice]) -> str:
    """What list_sprints prints at the top: the notices, as the tool printed
    them, with the safety limit's warning right before the notice that says
    why the list was cut (scan_capped), else after them."""
    warning = truncation_warning(page, SPRINTS, singular=SPRINT)
    text = ""
    for notice in notices:
        if notice.code == _SCAN_CAPPED:
            text, warning = text + warning, ""
        text += f"⚠️ {notice.message}\n\n"
    return text + warning


@render.register
def _(result: SprintList) -> str:
    warnings = _warnings(result.page, result.notices)
    footer = pagination_footer(result.page, SPRINTS, singular=SPRINT)
    project_id, status = result.project_id, result.status
    if not result.items:
        scope = f"project #{project_id}" if project_id else "all projects"
        note = f" with status '{status}'" if status else ""
        # An empty list, or an empty page of a longer one: the footer says
        # where the page is and how many sprints the list holds in all.
        head = (
            f"✅ No sprints for {scope}{note} on this page.\n"
            if footer
            else f"No sprints found for {scope}{note}."
        )
        return f"{warnings}{head}{footer}"
    scope_label = f"Project #{project_id}" if project_id else "All Projects"
    # The status filter next to "Sprints": after the scope, "(active)" would
    # read as the projects' (#277 area 6).
    status_label = f" with status '{status}'" if status else ""
    text = (
        f"{warnings}🏃 **Sprints{status_label} — {scope_label}** "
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


# --- the work-package lists: their first page only --------------------------


def first_page_warning(page: Page, noun: str) -> str:
    """The warning of a list that returns its first page only, when there
    are more items than that page (``page.truncated``; #277, Q22 (a)), else
    "": how many of how many it shows, and how to see more, since the tool
    takes no offset. Shaped as ``truncation_warning``, but no safety limit
    cut the list: the page_size asked for did, or the API's maximum page
    size."""
    if not page.truncated:
        return ""
    total = page.total if page.total_exact else f"at least {page.total}"
    return (
        f"⚠️ Showing {page.count} of {total} {noun}: only the first page is "
        "returned. A larger page_size (up to 100) returns more; past 100, "
        "narrow the filters.\n\n"
    )


def _first_page(
    items: Sequence[WorkPackageItem],
    page: Page,
    notices: Sequence[Notice],
    heading: str,
    empty: str,
) -> str:
    """A first page of work packages under ``heading`` (``empty`` for a list
    without any), the shared footer, which says when the list is whole
    (#368), the warning of a page with more after it, and the notices."""
    if not items and not page.total:
        text = empty
    else:
        text = work_package_list(items, page, heading)
    text += pagination_footer(page, WORK_PACKAGES, singular=WORK_PACKAGE)
    warning = first_page_warning(page, WORK_PACKAGES)
    if warning:
        text += f"\n{warning.rstrip()}\n"
    return text + notices_block(notices)


@render.register
def _(result: SprintWorkPackageList) -> str:
    heading = (
        f"📋 **Sprint #{result.sprint_id} Work Packages**: "
        f"{found_work_packages(result.page.total)}"
    )
    empty = f"No work packages found in sprint #{result.sprint_id}."
    return _first_page(result.items, result.page, result.notices, heading, empty)


@render.register
def _(result: BacklogWorkPackageList) -> str:
    heading = (
        f"📥 **Product Backlog — Project #{result.project_id}**: "
        f"{found_work_packages(result.page.total)}"
    )
    empty = (
        f"No work packages found in the product backlog of project "
        f"#{result.project_id}."
    )
    return _first_page(result.items, result.page, result.notices, heading, empty)
