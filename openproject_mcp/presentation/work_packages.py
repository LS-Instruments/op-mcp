"""The Markdown of the work-package read results (tools/work_packages.py),
and the work-package list every list of work packages prints
(``work_package_list``: hierarchy's children, and the sprint and backlog
lists, presentation/sprints.py).

The text is the one the tools wrote before they returned result models,
byte for byte (ADR 0002, part 6; ADR 0006 Q7, as amended by ADR 0008): the
facts the payload carries that it doesn't print yet are the area's gaps
(tests/parity_lists.py), which its parity text pull request closes. A list
prints each subject and name on one line (#423); a detail prints them as
OpenProject sent them.
"""

from collections.abc import Sequence

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import one_line, pagination_footer, sent_time
from openproject_mcp.results import Notice, Page, Ref
from openproject_mcp.results.work_packages import (
    WorkPackage,
    WorkPackageItem,
    WorkPackageList,
    WorkPackageListItem,
    WorkPackageSearchList,
)

# How a notice of list_work_packages is marked: the note on unset progress is
# advice (ℹ️), the others warnings (⚠️), as the tool printed them.
_MARKS = {"progress_unset": "ℹ️"}


def found_work_packages(total: int | None, at_least: bool = False) -> str:
    """The count every work package list's header gives: "Found N work
    package(s)", N the size of the whole result, not of the page shown (#233);
    "at least N" for a lower bound."""
    return f"Found {'at least ' if at_least else ''}{total} work package(s)"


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
    """% complete as text: "N%", or "not set" when OpenProject sends null.

    OpenProject leaves ``percentageDone`` null until someone sets progress
    (on 15+ that is the default for a new work package); say so rather than
    showing "None%".
    """
    return "not set" if done is None else f"{done}%"


def _due_line(item: WorkPackageItem) -> str:
    """The due date's line, with the days overdue or left when
    list_work_packages counted them; none without a due date."""
    if item.due_date is None:
        return ""
    label = "Date" if item.is_milestone else "Due"
    line = f"  {label}: {item.due_date}"
    if isinstance(item, WorkPackageListItem):
        if item.days_overdue is not None:
            days = item.days_overdue
            unit = "day" if days == 1 else "days"
            return f"{line} ⚠️ **{days} {unit} overdue**\n"
        if item.days_left is not None:
            days = item.days_left
            if days == 0:
                return f"{line} 🔴 **Due today!**\n"
            if days == 1:
                return f"{line} 🟠 **Due tomorrow**\n"
            return f"{line} ⏰ **Due in {days} days**\n"
    return f"{line}\n"


def _item(item: WorkPackageItem) -> str:
    """A work package as a list shows it. A subject and a name can hold a
    line break: each is printed on one line, so its next line can't read as
    another work package (#423)."""
    emoji, status = _status_label(item.status)
    text = f"### {emoji} #{item.id}: {one_line(item.subject)}\n"
    text += f"**Status**: {status}\n"
    text += f"  Type: {one_line(item.type.name or 'Unknown')}\n"
    text += f"  Priority: {_priority_label(item.priority)}\n"
    text += f"  Assignee: {one_line(_assignee(item.assignee))}\n"
    # Every entry, so a list filtered or sorted by progress shows the values
    # that matched (#237).
    text += f"  Progress: {_progress(item.percentage_done)}\n"
    # A milestone has a single date, shown as "Date" (#174).
    if not item.is_milestone and item.start_date is not None:
        text += f"  Start: {item.start_date}\n"
    return text + _due_line(item) + "\n"


def work_package_list(
    items: Sequence[WorkPackageItem], page: Page, heading: str | None = None
) -> str:
    """A list of work packages: its heading and its items, without the
    footer.

    ``heading`` replaces the default "✅ Found N work package(s):", for a
    list with a title of its own (one header, not two: #194); N is the
    total, "at least N" for a lower bound (#233). With no items: "No work
    packages found." when the whole list is empty, else (a page past the
    end) the heading alone; the footer says where the page is.
    """
    at_least = not page.total_exact
    if not items:
        if not page.total:
            return "No work packages found."
        if heading is None:
            heading = f"✅ {found_work_packages(page.total, at_least)}"
        return f"{heading}\n"
    if heading is None:
        heading = f"✅ {found_work_packages(page.total, at_least)}:"
    return f"{heading}\n\n" + "".join(_item(item) for item in items)


def _notices(notices: Sequence[Notice]) -> str:
    """list_work_packages' notices, each on a line of its own after a blank
    line, marked as the tool marked them."""
    return "".join(
        f"\n{_MARKS.get(notice.code, '⚠️')} {notice.message}\n" for notice in notices
    )


@render.register
def _(result: WorkPackageList) -> str:
    text = work_package_list(result.items, result.page)
    return text + pagination_footer(result.page) + _notices(result.notices)


@render.register
def _(result: WorkPackageSearchList) -> str:
    query = result.query_given
    if not result.items and not result.page.total:
        text = f"🔍 No work packages found matching '{query}'"
        if result.project_id_given:
            text += f" in project #{result.project_id_given}"
        if result.active_only_given:
            text += " (active only)"
        return text
    heading = (
        f"🔍 **Search Results for '{query}'**: {found_work_packages(result.page.total)}"
    )
    text = work_package_list(result.items, result.page, heading)
    return text + pagination_footer(result.page)


def _project(project: WorkPackage) -> str:
    ref = project.project
    text = f"{ref.name or 'Unknown'} (ID: {ref.id}"
    if ref.identifier:
        text += f", identifier: {ref.identifier}"
    return text + ")"


@render.register
def _(result: WorkPackage) -> str:
    # displayId (17.4+) is the numeric ID as text, unless the instance uses
    # project-based IDs ("PROJ-42", #283): then it leads, with the number.
    if result.display_id and result.display_id != str(result.id):
        text = f"✅ Work Package {result.display_id} (#{result.id})\n\n"
    else:
        text = f"✅ Work Package #{result.id}\n\n"
    text += f"**Subject**: {result.subject}\n\n"
    text += f"**Type**: {result.type.name or 'Unknown'}\n"
    text += f"**Status**: {result.status.name or 'Unknown'}\n"
    text += f"**Priority**: {result.priority.name or 'Unknown'}\n"
    text += f"**Project**: {_project(result)}\n"
    text += f"**Assignee**: {_assignee(result.assignee)}\n"
    # A parent the API key can't see comes with a null href (checked on
    # 17.9.8), so "none" can't be told apart from it.
    if result.parent is not None:
        text += f"**Parent**: #{result.parent.id} {result.parent.name or ''}".rstrip()
        text += "\n"
    else:
        text += "**Parent**: none (top-level, or one you can't see)\n"
    for version in result.versions:
        text += f"**Version**: {version.name or 'Unknown'} (ID: {version.id})\n"
    # A milestone's single date shows as "Date" (#174).
    if result.is_milestone:
        if result.due_date is not None:
            text += f"**Date**: {result.due_date}\n"
    else:
        if result.start_date is not None:
            text += f"**Start Date**: {result.start_date}\n"
        if result.due_date is not None:
            text += f"**Due Date**: {result.due_date}\n"
    text += f"**Scheduling mode**: {_scheduling_mode(result.schedule_manually)}\n"
    text += f"**Created**: {sent_time(result.created_at)}\n"
    text += f"**Updated**: {sent_time(result.updated_at)}\n"
    if result.description:
        text += f"\n**Description**:\n{result.description}\n"
    text += f"\n**Progress**: {_progress(result.percentage_done)}\n"
    return text + f"**Lock Version**: {result.lock_version}\n"


def _scheduling_mode(manual: bool) -> str:
    """The scheduling mode, and what it means for the dates.

    Manual: the dates stay as set, but OpenProject may switch the work
    package to automatic when it gets a predecessor. Automatic: its dates
    follow its predecessors and, for a parent, its children.
    """
    if manual:
        return (
            "manual (its dates stay as set; OpenProject may switch it to "
            "automatic when it gets a predecessor)"
        )
    return "automatic (its dates follow its predecessors and children)"
