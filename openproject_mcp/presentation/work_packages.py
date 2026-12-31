"""The Markdown of the work-package read results (tools/work_packages.py),
and the work-package list the lists of work packages print
(``work_package_list``: list_work_packages, search_work_packages,
hierarchy's list_work_package_children, and the sprint lists,
list_sprint_work_packages and list_backlog_work_packages, since #277 area
6); and of the reference lists, the activities and the allowed-values
report (#277 area 7).

The text carries every fact the structured content carries (ADR 0006, #277
area 5):

- a work package's type, status, priority and assignee with their IDs
  ("Task (ID: 1)"), in a list as in get_work_package; a listed work package
  also gives the ID OpenProject shows where it differs from the number
  ("### 🔄 PROJ-42 (#42): ..."), and its parent ("Parent: #9 Bench"), with
  the parent's own where it differs ("PROJ-9 (#9) Bench", 17.5+, #569);
- whether a work package's status is closed, from the status's setting, not
  its name (#569): "(CLOSED)" after a closed one, nothing after an open one,
  and "(open or closed: not known)" when op-mcp couldn't tell;
- a parent the API key can't see, where OpenProject says so (the
  undisclosed link: ``Ref(id=None, name=None)``), reads "hidden (a work
  package you can't see)", as time entries word a hidden work package; a
  parent sent as none (null), which is also how 17.9.8 sends a hidden one,
  gets no line in a list (the server instructions say once that such a work
  package can have a parent the key can't see) and reads "none (top-level,
  or one you can't see)" in get_work_package;
- a milestone without its date says so ("Date: not set (milestone)"), so it
  doesn't read like any work package without dates;
- search_work_packages states what the call searched: the query, the project
  and whether open work packages only (the result publishes them);
- in each list, the footer, which says when the list is whole ("Showing 1-3
  of 3 work packages total: the whole list"; "1 work package" for one,
  #418), the notices, and the safety limit's warning, which gives a total
  that is a lower bound as one ("of at least 47"), right before the notice
  that says why (list_work_packages' scan_capped).

The reference lists, the activities and the allowed-values report carry
every fact too (ADR 0006, #277 area 7):

- each reference list and the activities say when the list is whole, in the
  singular for one ("Showing 1-1 of 1 status total: the whole list"), as
  their headings do;
- a type's isDefault reads "Enabled by default in new projects", which is
  what it means (decision 5), and a priority OpenProject no longer offers
  says so ("Inactive"): an active one, the usual case, has no line; a
  category's default assignee gets a line where one is set (#57);
- an activity gives its kind in op-mcp's words ("comment", "changes";
  decision 1), its user's ID ("Ada Lovelace (ID: 3)"), its whole comment
  and every change;
- the report gives each value whole and as sent, with a reference's ID
  ("New (ID: 1)", an allowed value's too, whose name the Allowed line
  prints as a list does, ``list_value``, #463), a value the API key can't
  see as hidden, and the changes the call proposed, which it publishes
  (decision 2); a null that isn't "not set" is worded apart from "none":
  costsByType, which links a summary on OpenProject 15-16 (decision 3), and
  an existing work package's parent, which 17.9.8 sends as null for one the
  API key can't see, as get_work_package words it (``NO_PARENT``).

The writes carry every fact too (ADR 0006, #277 area 8): a created or
updated work package as get_work_package prints it, every field on a line
of its own, with the custom fields the call set, whole; each change
OpenProject made on its own by its published name, a value the API key
can't see as hidden; a delete's every descendant, relation and kept work
package; a comment's kind, its whole text, its user's ID and the changes of
its activity; and their rescheduling report
(presentation/rescheduling.py), as the relation writes print it: the work
packages checked, a cut check as incomplete and a failed one as checking
nothing, and each change by its published field name.

A listed work package's emoji is still read from its status's name, except
✅, which only a closed status gets. A list prints each subject and name on
one line (#423); a detail prints them as OpenProject sent them.
"""

from collections.abc import Collection, Sequence

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    display_value,
    list_value,
    marked_lines,
    notices_block,
    one_line,
    pagination_footer,
    sent_time,
    truncation_warning,
    yes_no,
)
from openproject_mcp.presentation.rescheduling import rescheduled
from openproject_mcp.results import Notice, Page, Ref
from openproject_mcp.results.rescheduling import Rescheduling
from openproject_mcp.results.work_packages import (
    AllowedField,
    AllowedValue,
    AllowedValuesReport,
    CreatedWorkPackage,
    CustomField,
    CustomFieldList,
    CustomFieldValue,
    DeletedWorkPackage,
    Deletion,
    DroppedCustomField,
    FieldChange,
    FieldError,
    FieldValue,
    ParentRef,
    RemovedRelation,
    UpdatedWorkPackage,
    UpdatedWorkPackageComment,
    WorkPackage,
    WorkPackageActivity,
    WorkPackageActivityList,
    WorkPackageCategory,
    WorkPackageCategoryList,
    WorkPackageComment,
    WorkPackageItem,
    WorkPackageList,
    WorkPackageListItem,
    WorkPackagePriority,
    WorkPackagePriorityList,
    WorkPackageSearchList,
    WorkPackageStatus,
    WorkPackageStatusList,
    WorkPackageType,
    WorkPackageTypeList,
)

# How a notice of a list is marked: list_work_packages' note on unset progress
# is advice (ℹ️), the others warnings (⚠️), as the tool printed them.
_MARKS = {"progress_unset": "ℹ️"}
# The notice of list_work_packages' scan stopped at its safety limit, which
# says why the list was cut (mapping.work_packages.SCAN_CAPPED).
_SCAN_CAPPED = "scan_capped"

# What the footer and the safety limit's warning call the items (#418).
WORK_PACKAGES = "work packages"
WORK_PACKAGE = "work package"
# A parent the API key can't see, where OpenProject says so (the undisclosed
# link): worded as time entries word a hidden work package.
HIDDEN_PARENT = "hidden (a work package you can't see)"
# A user the API key can't see, where OpenProject says so (the undisclosed
# link), worded as time entries word one.
HIDDEN_USER = "hidden (a user you can't see)"
# get_work_package's parent sent as none: OpenProject sends a parent the API
# key can't see so too (17.9.8), so the two can't be told apart.
NO_PARENT = "none (top-level, or one you can't see)"
# A milestone without its one date: said, so it doesn't read like any work
# package without dates.
NO_MILESTONE_DATE = "not set (milestone)"


def found_work_packages(total: int | None, at_least: bool = False) -> str:
    """The count every work package list's header gives: "Found N work
    packages", "Found 1 work package" for one, as the footer words it (#418;
    #277 area 4, decision 5), N the size of the whole result, not of the page
    shown (#233); "at least N" for a lower bound."""
    noun = WORK_PACKAGE if total == 1 else WORK_PACKAGES
    return f"Found {'at least ' if at_least else ''}{total} {noun}"


def _with_id(name: str, ref: Ref) -> str:
    """A reference's name with its ID: "Task (ID: 1)"; the name alone for
    one without an ID."""
    return name if ref.id is None else f"{name} (ID: {ref.id})"


def _named(ref: Ref, *, listed: bool) -> str:
    """A type's, status's or priority's name with its ID, "Unknown" when
    OpenProject doesn't send the name; in a list, as a list prints a name
    (``list_value``: on one line, #423, quoted when it could read as list
    syntax, #463)."""
    name = ref.name or "Unknown"
    return _with_id(list_value(name) if listed else name, ref)


# Whether a work package's status is closed, after the status (#569): a
# closed one is marked, an open one isn't, and an unknown one says so.
CLOSED = " (CLOSED)"
UNKNOWN_CLOSED = " (open or closed: not known)"


def _closed(is_closed: bool | None) -> str:
    """What follows a work package's status: whether it is closed."""
    if is_closed is None:
        return UNKNOWN_CLOSED
    return CLOSED if is_closed else ""


def _status_label(status: Ref, is_closed: bool | None) -> tuple[str, str]:
    """The emoji and the label of a listed work package's status, on one
    line, with its ID and whether it is closed (#569). The emoji is read
    from the name, except ✅, which only a closed status gets."""
    name = one_line(status.name or "Unknown")
    lowered = name.lower()
    label = _with_id(list_value(name), status) + _closed(is_closed)
    if is_closed:
        return "✅", label
    if "progress" in lowered:
        return "🔄", label
    if "blocked" in lowered:
        return "🚫", label
    if "new" in lowered or "open" in lowered:
        return "📋", label
    return "⚪", label


def _priority_label(priority: Ref) -> str:
    """A priority's name with an emoji for the urgent, high and low ones, and
    its ID."""
    name = one_line(priority.name or "Unknown")
    lowered = name.lower()
    label = _with_id(list_value(name), priority)
    if "immediate" in lowered or "urgent" in lowered:
        return f"🔴 {label}"
    if "high" in lowered:
        return f"🟠 {label}"
    if "low" in lowered:
        return f"🟢 {label}"
    return label


def _assignee(assignee: Ref | None, *, listed: bool) -> str:
    """Who a work package is assigned to, with their ID: "Unassigned" for
    nobody, "hidden (a user you can't see)" where OpenProject says the API
    key can't see them (the undisclosed link), "Unknown" when OpenProject
    doesn't name them."""
    if assignee is None:
        return "Unassigned"
    if assignee.id is None and assignee.name is None:
        return HIDDEN_USER
    return _named(assignee, listed=listed)


def _number(number: int, shown: str | None) -> str:
    """A work package's ID: "#42", or the ID OpenProject shows with the
    number where they differ (project-based IDs, "PROJ-42 (#42)", #283).
    displayId (17.4+) is the number as text otherwise."""
    if shown and shown != str(number):
        return f"{shown} (#{number})"
    return f"#{number}"


def _parent(parent: ParentRef | None, *, listed: bool) -> str | None:
    """The parent work package: "#9 Bench" ("#9" without a name, "PROJ-9
    (#9) Bench" with a project-based ID, #569), "hidden (a work package you
    can't see)" where OpenProject says the API key can't see it, the name
    alone for one without an ID; None for none (null)."""
    if parent is None:
        return None
    if parent.id is None and parent.name is None:
        return HIDDEN_PARENT
    name = (list_value(parent.name) if listed else parent.name) if parent.name else ""
    if parent.id is None:
        return name or None
    return f"{_number(parent.id, parent.display_id)} {name}".rstrip()


def _heading_id(work_package: WorkPackageItem | WorkPackage) -> str:
    """How a work package's ID leads its heading (``_number``)."""
    return _number(work_package.id, work_package.display_id)


def _progress(done: int | None) -> str:
    """% complete as text: "N%", or "not set" when OpenProject sends null.

    OpenProject leaves ``percentageDone`` null until someone sets progress
    (on 15+ that is the default for a new work package); say so rather than
    showing "None%".
    """
    return "not set" if done is None else f"{done}%"


def _due_line(item: WorkPackageItem) -> str:
    """The due date's line, with the days overdue or left when
    list_work_packages counted them; none without a due date, except for a
    milestone, which says its date is not set."""
    if item.due_date is None:
        return f"  Date: {NO_MILESTONE_DATE}\n" if item.is_milestone else ""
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
    another work package (#423), and quoted when it could read as list
    syntax (``list_value``, #463)."""
    emoji, status = _status_label(item.status, item.is_closed)
    text = f"### {emoji} {_heading_id(item)}: {list_value(item.subject)}\n"
    text += f"**Status**: {status}\n"
    text += f"  Type: {_named(item.type, listed=True)}\n"
    text += f"  Priority: {_priority_label(item.priority)}\n"
    text += f"  Assignee: {_assignee(item.assignee, listed=True)}\n"
    parent = _parent(item.parent, listed=True)
    if parent is not None:
        text += f"  Parent: {parent}\n"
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

    ``heading`` replaces the default "✅ Found N work packages:", for a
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


def list_end(page: Page, notices: Sequence[Notice]) -> str:
    """What follows a list's items: the footer, which says when the list is
    whole (#368), and the notices, each on a line of its own after a blank
    line, marked as list_work_packages marked them. The safety limit's
    warning goes right before the notice that says why the list was cut
    (list_work_packages' scan_capped), else after the notices."""
    text = pagination_footer(page, WORK_PACKAGES, singular=WORK_PACKAGE)
    warning = truncation_warning(page, WORK_PACKAGES)
    cut = f"\n{warning.rstrip()}\n" if warning else ""
    for notice in notices:
        if notice.code == _SCAN_CAPPED:
            text, cut = text + cut, ""
        text += f"\n{_MARKS.get(notice.code, '⚠️')} {notice.message}\n"
    return text + cut


@render.register
def _(result: WorkPackageList) -> str:
    text = work_package_list(result.items, result.page)
    return text + list_end(result.page, result.notices)


def _searched(result: WorkPackageSearchList) -> str:
    """Where the call searched: " in project #7" (every project the API key
    can see without one), and " (active only)" for open work packages
    only."""
    text = f" in project #{result.project_id}" if result.project_id else ""
    return text + (" (active only)" if result.active_only else "")


@render.register
def _(result: WorkPackageSearchList) -> str:
    query = result.query
    if not result.items and not result.page.total:
        text = f"🔍 No work packages found matching '{query}'{_searched(result)}"
        return text + list_end(result.page, result.notices)
    heading = (
        f"🔍 **Search Results for '{query}'**{_searched(result)}: "
        f"{found_work_packages(result.page.total)}"
    )
    text = work_package_list(result.items, result.page, heading)
    return text + list_end(result.page, result.notices)


def _project(project: WorkPackage) -> str:
    ref = project.project
    text = f"{ref.name or 'Unknown'} (ID: {ref.id}"
    if ref.identifier:
        text += f", identifier: {ref.identifier}"
    return text + ")"


# What a write's confirmation says of a field without a value, which
# get_work_package leaves out (``_fields``' ``every_field``).
NO_VERSION = "none"
NO_CATEGORY = "none"
NO_DATE = "not set"
NO_DESCRIPTION = "none"


def _fields(result: WorkPackage, *, every_field: bool = False) -> str:
    """A work package's fields, as get_work_package prints them below its
    heading, and a write's confirmation too (#277 area 8). With
    ``every_field``, a write's, the versions, the dates and the description
    get a line when they have no value, so the confirmation shows a field
    the call cleared, or that OpenProject didn't store, as it is now."""
    text = f"**Subject**: {result.subject}\n\n"
    text += f"**Type**: {_named(result.type, listed=False)}\n"
    status = _named(result.status, listed=False) + _closed(result.is_closed)
    text += f"**Status**: {status}\n"
    text += f"**Priority**: {_named(result.priority, listed=False)}\n"
    text += f"**Project**: {_project(result)}\n"
    text += f"**Assignee**: {_assignee(result.assignee, listed=False)}\n"
    # A parent the API key can't see comes with a null href on 17.9.8, so
    # "none" can't be told apart from it; with the undisclosed link it is
    # "hidden".
    parent = _parent(result.parent, listed=False)
    text += f"**Parent**: {parent or NO_PARENT}\n"
    for version in result.versions:
        text += f"**Version**: {version.name or 'Unknown'} (ID: {version.id})\n"
    if every_field and not result.versions:
        text += f"**Version**: {NO_VERSION}\n"
    if result.category is not None:
        text += f"**Category**: {_category(result.category)}\n"
    elif every_field:
        text += f"**Category**: {NO_CATEGORY}\n"
    # A milestone's single date shows as "Date" (#174).
    if result.is_milestone:
        text += f"**Date**: {result.due_date or NO_MILESTONE_DATE}\n"
    else:
        for label, day in (
            ("Start Date", result.start_date),
            ("Due Date", result.due_date),
        ):
            if day is not None or every_field:
                text += f"**{label}**: {day or NO_DATE}\n"
    text += f"**Scheduling mode**: {_scheduling_mode(result.schedule_manually)}\n"
    text += f"**Created**: {sent_time(result.created_at)}\n"
    text += f"**Updated**: {sent_time(result.updated_at)}\n"
    if result.description:
        text += f"\n**Description**:\n{result.description}\n"
    elif every_field:
        text += f"\n**Description**: {NO_DESCRIPTION}\n"
    text += f"\n**Progress**: {_progress(result.percentage_done)}\n"
    return text + f"**Lock Version**: {result.lock_version}\n"


@render.register
def _(result: WorkPackage) -> str:
    return f"✅ Work Package {_heading_id(result)}\n\n" + _fields(result)


def _category(category: Ref) -> str:
    """A work package's category, as sent, with its ID; hidden where
    OpenProject says the API key can't see it (the undisclosed link)."""
    if category.id is None and category.name is None:
        return HIDDEN_VALUE
    return _named(category, listed=False)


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


# --- reference lists, activities and allowed values (#277 area 7) -------------
#
# Each list prints its items, then the pieces every list shares: the safety
# limit's warning, the footer, which says when the list is whole (#368), and
# the notices; an empty one says so, then the footer and the notices.
# OpenProject doesn't page these lists and op-mcp reads each whole, so the
# footer says it is whole, and no notice is sent today.

# What the shared pieces call the items, several and one (#418).
TYPES, TYPE = "work package types", "work package type"
CATEGORIES, CATEGORY = "work package categories", "work package category"
STATUSES, STATUS = "statuses", "status"
PRIORITIES, PRIORITY = "priorities", "priority"
ACTIVITIES, ACTIVITY = "activities", "activity"
# A form field's value, or allowed value, the API key can't see (the
# undisclosed link), worded as a hidden parent is.
HIDDEN_VALUE = "hidden (a value you can't see)"
# A priority OpenProject no longer offers (isActive false), as the field's
# description says it.
INACTIVE_PRIORITY = (
    "  ✗ Inactive: no longer offered (work packages that have it keep it)\n"
)
# What the allowed-values report says after a proposed status: the allowed
# statuses are the transitions from the saved one (observed on 17).
STATUS_NOTE = (
    " (allowed statuses below are the transitions from the saved status; "
    "re-check after the update)"
)


def _listed(
    result: WorkPackageTypeList
    | WorkPackageCategoryList
    | WorkPackageStatusList
    | WorkPackagePriorityList,
    nouns: tuple[str, str],
    heading: str,
    rows: Sequence[str],
) -> str:
    """A reference list: its heading ("Types" or, for one, "Type"), the
    safety limit's warning, its rows, the footer and the notices; "No ...
    found." for none."""
    plural, singular = nouns
    footer = pagination_footer(result.page, plural, singular=singular)
    if not rows:
        head = f"✅ No {plural} on this page.\n" if footer else f"No {plural} found."
        return head + footer + notices_block(result.notices)
    text = f"✅ **Available Work Package {heading}:**\n\n"
    text += truncation_warning(result.page, plural) + "".join(rows)
    return text + footer + notices_block(result.notices)


def _row(
    item: WorkPackageType
    | WorkPackageCategory
    | WorkPackageStatus
    | WorkPackagePriority,
) -> str:
    """A type's, category's, status's or priority's first line: its name as a list
    prints it (``list_value``: on one line, it can hold a line break, #423;
    quoted when it could read as list syntax, #463) and its ID."""
    return f"- **{list_value(item.name)}** (ID: {item.id})\n"


@render.register
def _(result: WorkPackageTypeList) -> str:
    rows = []
    for item in result.items:
        row = _row(item)
        # isDefault: enabled by default in new projects, not the type a new
        # work package gets (#277 area 7, decision 5).
        if item.is_default:
            row += "  ✓ Enabled by default in new projects\n"
        if item.is_milestone:
            row += "  ✓ Milestone\n"
        rows.append(row)
    heading = "Type" if len(rows) == 1 else "Types"
    return _listed(result, (TYPES, TYPE), heading, rows)


@render.register
def _(result: WorkPackageCategoryList) -> str:
    rows = []
    for item in result.items:
        row = _row(item)
        # None set is the usual case: the line marks the one that is.
        if item.default_assignee is not None:
            assignee = _assignee(item.default_assignee, listed=True)
            row += f"  Default assignee: {assignee}\n"
        rows.append(row)
    heading = "Category" if len(rows) == 1 else "Categories"
    return _listed(result, (CATEGORIES, CATEGORY), heading, rows)


@render.register
def _(result: WorkPackageStatusList) -> str:
    rows = []
    for item in result.items:
        row = _row(item) + f"  Position: {item.position}\n"
        if item.is_default:
            row += "  ✓ Default status\n"
        if item.is_closed:
            row += "  ✓ Closed status\n"
        rows.append(row)
    heading = "Status" if len(rows) == 1 else "Statuses"
    return _listed(result, (STATUSES, STATUS), heading, rows)


@render.register
def _(result: WorkPackagePriorityList) -> str:
    rows = []
    for item in result.items:
        row = _row(item) + f"  Position: {item.position}\n"
        if item.is_default:
            row += "  ✓ Default priority\n"
        # Active is the usual case: the line marks the one that matters.
        if not item.is_active:
            row += INACTIVE_PRIORITY
        rows.append(row)
    heading = "Priority" if len(rows) == 1 else "Priorities"
    return _listed(result, (PRIORITIES, PRIORITY), heading, rows)


def _by(user: Ref | None, *, listed: bool = True) -> str:
    """Who made an activity, on one line in a list (#423): "Ada Lovelace
    (ID: 3)", "Unknown (ID: 5)" when the API key can't see the user or the
    lookup of the name failed, "hidden (a user you can't see)" where
    OpenProject says so, the name alone without an ID, "Unknown" when
    OpenProject names no user."""
    if user is None:
        return "Unknown"
    if user.id is None and user.name is None:
        return HIDDEN_USER
    name = (list_value(user.name) if listed else user.name) if user.name else ""
    if user.id is None:
        return name or "Unknown"
    return f"{name or 'Unknown'} (ID: {user.id})"


def _activity(activity: WorkPackageActivity) -> str:
    """An activity, whole: its kind, who made it and when, its comment and
    every change. A user's name, a comment and a change's text (which quotes
    the values, a subject included) can hold line breaks (OpenProject 15-18).
    A name and a change are printed on one line, so their next line can't
    read as another activity (#423). A comment of several lines keeps them,
    each marked (``marked_lines``): update_work_package_comment takes the
    whole text back, so an agent must read its lists and code blocks as they
    are (#59)."""
    text = f"**Activity #{activity.id}** - {activity.kind}\n"
    text += f"  By: {_by(activity.user)}\n"
    text += f"  Date: {sent_time(activity.created_at)}\n"
    comment = activity.comment or ""
    if len(comment.splitlines()) > 1 and comment.strip():
        text += '  Comment (each of its lines after "| "):\n' + marked_lines(comment)
    elif comment.strip():
        text += f"  Comment: {comment.splitlines()[0]}\n"
    if activity.internal:
        text += "  🔒 Internal comment\n"
    changes = [line for line in map(one_line, activity.details) if line]
    if changes:
        text += "  Changes:\n" + "".join(f"    - {line}\n" for line in changes)
    return text + "\n"


@render.register
def _(result: WorkPackageActivityList) -> str:
    footer = pagination_footer(result.page, ACTIVITIES, singular=ACTIVITY)
    wp_id = result.work_package_id
    if not result.items:
        if footer:
            head = f"✅ No activities of work package #{wp_id} on this page.\n"
        else:
            head = f"No activities found for work package #{wp_id}."
        return head + footer + notices_block(result.notices)
    count = len(result.items)
    noun = "Activity" if count == 1 else "Activities"
    text = f"✅ Work Package #{wp_id} {noun} ({count}):\n\n"
    text += truncation_warning(result.page, ACTIVITIES)
    text += "".join(_activity(activity) for activity in result.items)
    return text + footer + notices_block(result.notices)


def _reference(ref: Ref, *, listed: bool = False) -> str:
    """A linked value as a detail prints it, its name as sent: "Ada (ID: 5)",
    "Unknown (ID: 5)" without a name, the name alone without an ID, and
    "hidden (a value you can't see)" where OpenProject says the API key
    can't see it (the undisclosed link). ``listed``, in a field's list of
    allowed values, with its name as a list prints it (``list_value``: on
    one line, quoted when it could read as another entry, #463)."""
    if ref.id is None and ref.name is None:
        return HIDDEN_VALUE
    name = ref.name
    if listed and name:
        name = list_value(name)
    if ref.id is None:
        return name or "Unknown"
    return f"{name or 'Unknown'} (ID: {ref.id})"


def _value(value: FieldValue) -> str:
    """A field's value, whole and as sent (the report is a detail, not a
    list): a reference with its ID, a list of them joined with commas, a
    boolean as Yes or No, a date as OpenProject writes it, text as its raw
    text; "none" when it is not set (null, or a list without values)."""
    if isinstance(value, Ref):
        return _reference(value)
    if isinstance(value, list):
        return ", ".join(_reference(ref) for ref in value) or "none"
    if value is None:
        return "none"
    return display_value(value)


# costsByType's null on OpenProject 15-16: the link names a summary of the
# costs, no value (#277 area 7, decision 3), so "none" would say no units
# were spent.
LINKED_SUMMARY = (
    "not given (OpenProject links a summary of the costs here, not a value)"
)


def _field_value(field: AllowedField, value: FieldValue, *, current: bool) -> str:
    """A field's value as ``_value`` prints it, but for a null that doesn't
    only mean "not set": costsByType's (``LINKED_SUMMARY``), and an existing
    work package's current parent, which 17.9.8 sends as null for one the API
    key can't see too, worded as get_work_package words it (``NO_PARENT``)."""
    if value is None:
        if field.field == "costsByType":
            return LINKED_SUMMARY
        if field.field == "parent" and current:
            return NO_PARENT
    return _value(value)


def _allowed_value(value: AllowedValue) -> str:
    """An allowed value: a reference with its ID labelled ("New (ID: 1)"),
    its name as a list prints it, since the line lists the values an agent
    picks an ID from (``list_value``, #463); a plain value as it reads."""
    if isinstance(value, Ref):
        return _reference(value, listed=True)
    return display_value(value)


def _allowed_field(field: AllowedField, *, new: bool) -> str:
    line = f"**{field.name}** (`{field.field}`)"
    if field.changed:
        before = _field_value(field, field.current, current=True)
        after = _field_value(field, field.proposed, current=False)
        line += f": {before} → **{after}**"
        line += " after the change"
        if field.field == "status":
            line += STATUS_NOTE
    else:
        # A new work package has no current value: the value it would get.
        value = field.proposed if new else field.current
        line += f": {_field_value(field, value, current=not new)}"
    if not field.writable:
        line += " (read-only)"
    text = line + "\n"
    total = field.allowed_total
    if total is None:
        return text + "  Allowed: any value\n"
    if not field.allowed_values:
        return text + "  Allowed: none\n"
    shown = len(field.allowed_values)
    count = f"{shown} of {total}" if total > shown else shown
    listed = ", ".join(_allowed_value(value) for value in field.allowed_values)
    return text + f"  Allowed ({count}): {listed}\n"


def _error(error: FieldError) -> str:
    message = error.message or "Invalid value"
    if error.attribute:
        message += f" (attribute: {error.attribute})"
    return f"  - {error.field}: {message}\n"


@render.register
def _(result: AllowedValuesReport) -> str:
    new = result.work_package_id is None
    if new:
        text = (
            f"✅ Allowed values for a new work package in project #{result.project_id}"
        )
    else:
        text = f"✅ Allowed values for work package #{result.work_package_id}"
    changes = [
        f"{name}={value}"
        for name, value in (
            ("type_id", result.proposed_type_id),
            ("status_id", result.proposed_status_id),
            ("project_id", result.proposed_project_id),
        )
        if value is not None
    ]
    if changes:
        text += " with proposed changes: " + ", ".join(changes)
    text += "\n(dry run, nothing was saved)\n\n"
    text += "".join(_allowed_field(field, new=new) for field in result.fields)
    text += notices_block(result.notices)
    if result.validation_errors:
        text += (
            "\n⚠️ Validation errors (an update with these changes would be rejected):\n"
        )
        text += "".join(_error(error) for error in result.validation_errors)
    elif changes:
        text += "\nNo validation errors: OpenProject would accept these changes.\n"
    return text


# --- a type's custom fields (#56) -----------------------------------------------

CUSTOM_FIELDS = "custom fields"
CUSTOM_FIELD = "custom field"


def _custom_field(field: CustomField, *, matching: bool) -> str:
    """A custom field's name, key and kind on one line, then the values it
    accepts, or with ``matching`` those the text searched for is in, worded
    as get_work_package_allowed_values words them."""
    facts = [
        field.kind + (" (several values)" if field.multiple else ""),
        "required" if field.required else "optional",
    ]
    if not field.writable:
        facts.append("read-only")
    text = f"- **{list_value(field.name)}** (`{field.key}`): {', '.join(facts)}\n"
    total = field.allowed_total
    if not field.restricted:
        return text + "  Allowed: any value\n"
    if total is None:
        return text + "  Allowed: only certain values, not available here\n"
    if not total:
        return text + f"  Allowed: {'no match' if matching else 'none'}\n"
    shown = len(field.allowed_values)
    count = f"{shown} of {total}" if total > shown else shown
    listed = ", ".join(_allowed_value(value) for value in field.allowed_values)
    allowed = "Allowed, matching" if matching else "Allowed"
    return text + f"  {allowed} ({count}): {listed}\n"


@render.register
def _(result: CustomFieldList) -> str:
    where = f"{_reference(result.type, listed=True)} in project #{result.project_id}"
    footer = pagination_footer(result.page, CUSTOM_FIELDS, singular=CUSTOM_FIELD)
    end = footer + notices_block(result.notices)
    if not result.items:
        none = (
            f"✅ No custom fields for type {where} on this page.\n"
            if footer
            else f"Type {where} shows no custom fields."
        )
        return none + end
    text = f"✅ **Custom fields of type {where}:**\n\n"
    if result.field is not None:
        text += f"Only the field `{result.field}`\n"
    if searched := result.value_contains is not None:
        text += f"Only values containing: {list_value(result.value_contains or '')}\n"
    if result.field is not None or searched:
        text += "\n"
    text += truncation_warning(result.page, CUSTOM_FIELDS, singular=CUSTOM_FIELD)
    return (
        text
        + "".join(_custom_field(field, matching=searched) for field in result.items)
        + end
    )


# --- the work-package writes (#277 area 8) -------------------------------------
#
# Each confirmation carries every fact its result publishes (ADR 0006, the
# area's parity text pull request): a created or updated work package as
# get_work_package prints it (``_fields``), every field on a line of its
# own, an empty one too, so a field the call cleared, or that OpenProject
# didn't store, reads as it is now; the custom fields the call set, whole;
# the notices where each note stands; what OpenProject set or changed on its
# own, each field by its published name (start_date, versions, ...), a
# value the API key can't see as hidden; the custom fields a move hid or a
# type change removed, with their values before it (#568); what it
# rescheduled (presentation/rescheduling.py). A delete lists every
# descendant deleted, kept and left unchecked, and every relation removed; a
# comment gives its kind, its whole text, its user's ID and the changes
# OpenProject recorded in the same activity.
#
# The lists inside a confirmation (the changes, the hidden and removed
# custom fields, a delete's work packages and relations, a comment's
# changes) print each value on one line (#423):
# whitespace in a list's items is layout (#419), which the parity check
# applies to them too (tests/parity.py, ``LISTED_PARTS``). The rest prints
# each value as OpenProject sent it.

# How a notice of a write is printed where it stands: its mark, and what
# follows it. A notice of a code its confirmation doesn't place follows the
# rest (``notices_block``).
_NOTICE_FORMS = {
    "milestone_date": "\nℹ️ {}\n",
    "dates_from_parent": "{}\n",
    "status_not_set": "\n⚠️ {}\n",
    "schedule_mode_not_applied": "\n⚠️ {}\n",
    "percentage_done_read_only": "\n⚠️ {}\n",
    "internal_ignored": "⚠️ {}\n\n",
}
# The notice codes each write's confirmation prints where they stand.
_CREATED_PLACED = ("milestone_date", "dates_from_parent", "status_not_set")
_UPDATED_PLACED = (
    "milestone_date",
    "schedule_mode_not_applied",
    "percentage_done_read_only",
)
_COMMENT_PLACED = ("internal_ignored",)
# The limit of a delete's listing of descendants (services/deletion.py,
# MAX_DESCENDANTS).
_MAX_DESCENDANTS = 200
# How a write's confirmation words a reference the API key can't see (the
# undisclosed link), by the field it is a value of; HIDDEN_VALUE for the
# others.
_HIDDEN_BY_FIELD = {
    "assignee": HIDDEN_USER,
    "responsible": HIDDEN_USER,
    "parent": HIDDEN_PARENT,
}


def _notice(notices: Sequence[Notice], code: str) -> str:
    """The notices of ``code``, each where its note stands."""
    form = _NOTICE_FORMS[code]
    return "".join(form.format(n.message) for n in notices if n.code == code)


def _other_notices(notices: Sequence[Notice], placed: Collection[str]) -> str:
    """The notices whose code this confirmation doesn't print where it
    stands (``placed``): another write's code too, so none goes unprinted."""
    return notices_block([n for n in notices if n.code not in placed])


def _block(label: str, value: str) -> str:
    """A text value after its label, as sent: on the label's line, or below
    it when it has more than one line."""
    if len(value.splitlines()) > 1:
        return f"{label}:\n{value}\n"
    return f"{label}: {value}\n"


def _custom_fields(fields: Sequence[CustomFieldValue]) -> str:
    """The custom fields the call set, each by its key (and its name, when
    OpenProject gives it), its value whole: "none" for an empty one."""
    if not fields:
        return ""
    text = "\nCustom fields the call set, as OpenProject stored them:\n"
    for field in fields:
        label = (
            f"**{field.name}** (`{field.key}`)" if field.name else f"**{field.key}**"
        )
        text += _block(label, "none" if field.value is None else field.value)
    return text


# What a move and a type change did with the custom fields the work
# package's new project or type doesn't use (#568): a move alone hides them,
# a type change deletes their values.
_HIDDEN_FIELDS = (
    "\n⚠️ Custom fields hidden by the move (the target project doesn't use "
    "them; OpenProject keeps each value, and it comes back if the field is "
    "enabled there):\n"
)
_REMOVED_FIELDS = (
    "\n⚠️ Custom fields removed by the type change (the new type doesn't use "
    "them there; OpenProject deleted these values, which only the work "
    "package's activity still shows):\n"
)


def _dropped_fields(heading: str, fields: Sequence[DroppedCustomField]) -> str:
    """Custom fields a move hid or a type change removed (#568), under
    ``heading``, one per line: each by its name (``list_value``) and key, or
    by its key alone, and its value before the call, on one line, as the
    list of changes prints one."""
    if not fields:
        return ""
    text = heading
    for field in fields:
        label = (
            f"**{list_value(field.name)}** (`{field.key}`)"
            if field.name
            else f"**{field.key}**"
        )
        text += f"  - {label}: {one_line(field.value)}\n"
    return text


def _change_ref(field: str, ref: Ref) -> str:
    """A reference in a change: "Ada Lovelace (ID: 5)", its name on one line,
    "Unknown (ID: 5)" without a name, the name alone without an ID, and
    hidden where OpenProject says the API key can't see it."""
    if ref.id is None and ref.name is None:
        return _HIDDEN_BY_FIELD.get(field, HIDDEN_VALUE)
    name = list_value(ref.name or "")
    if ref.id is None:
        return name or "Unknown"
    return f"{name or 'Unknown'} (ID: {ref.id})"


def _change_value(field: str, value: FieldValue) -> str:
    """A value in a change, on one line: a reference as ``_change_ref``,
    several joined with commas, "none" for none; the scheduling mode as true
    or false, as the rescheduling report gives it; the percentage done as a
    percentage, as **Progress** gives it; a date as OpenProject writes it."""
    if isinstance(value, Ref):
        return _change_ref(field, value)
    if isinstance(value, list):
        return ", ".join(_change_ref(field, ref) for ref in value) or "none"
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "true" if value else "false"
    if field == "percentage_done":
        return f"{value}%"
    return one_line(str(value))


def _set_by_openproject(result: CreatedWorkPackage, change: FieldChange) -> str:
    """A field OpenProject filled in on create, by its published name:
    "  - start_date: 2026-11-02". A description it filled in (from the
    type's template) is the work package's, printed whole above: the line
    points there rather than print it twice."""
    if change.field == "description" and change.after == result.description:
        return "  - description: filled in, shown whole under **Description** above\n"
    return f"  - {change.field}: {_change_value(change.field, change.after)}\n"


def _changed(change: FieldChange) -> str:
    """A field OpenProject changed on update, by its published name:
    "  - status: New (ID: 1) → Closed (ID: 12)"."""
    before = _change_value(change.field, change.before)
    after = _change_value(change.field, change.after)
    return f"  - {change.field}: {before} → {after}\n"


# What a write's rescheduling report adds when the check failed: it checked
# nothing, so where to read the schedule instead (the relation writes word
# their own, presentation/rescheduling.py, UNCHECKED). After a delete, the
# work package, its descendants and its relations are gone: what is left to
# read is its former parent and successors.
_WRITE_UNCHECKED = (
    "Nothing was checked: read the dates of the work package's parent, "
    "children and successors with get_work_package."
)
_DELETE_UNCHECKED = (
    "Nothing was checked: read the dates of the deleted work package's "
    "parent and of the work packages that followed it with get_work_package."
)


def _rescheduled(result: Rescheduling | None, unchecked: str = _WRITE_UNCHECKED) -> str:
    """A write's rescheduling report (#277 area 8)."""
    return rescheduled(result, unchecked=unchecked)


@render.register
def _(result: CreatedWorkPackage) -> str:
    text = f"✅ Work package {_heading_id(result)} created successfully!\n\n"
    text += _fields(result, every_field=True)
    text += _custom_fields(result.custom_fields_set)
    text += _notice(result.notices, "milestone_date")
    if result.changes:
        text += "\n⚠️ Set by OpenProject (not requested):\n"
        text += "".join(_set_by_openproject(result, c) for c in result.changes)
    text += _notice(result.notices, "dates_from_parent")
    text += _notice(result.notices, "status_not_set")
    text += _other_notices(result.notices, _CREATED_PLACED)
    return text + _rescheduled(result.rescheduled)


@render.register
def _(result: UpdatedWorkPackage) -> str:
    text = f"✅ Work package {_heading_id(result)} updated successfully!\n\n"
    text += _fields(result, every_field=True)
    text += _custom_fields(result.custom_fields_set)
    text += _notice(result.notices, "milestone_date")
    text += _notice(result.notices, "schedule_mode_not_applied")
    text += _notice(result.notices, "percentage_done_read_only")
    text += _other_notices(result.notices, _UPDATED_PLACED)
    if result.changes:
        text += "\n⚠️ Also changed by OpenProject (not requested):\n"
        text += "".join(_changed(change) for change in result.changes)
        text += (
            "Check these are acceptable; use get_work_package_allowed_values "
            "to see which values are allowed now.\n"
        )
    text += _dropped_fields(_HIDDEN_FIELDS, result.custom_fields_hidden)
    text += _dropped_fields(_REMOVED_FIELDS, result.custom_fields_removed)
    return text + _rescheduled(result.rescheduled)


def _listed_lines(lines: Sequence[str], indent: str) -> str:
    """Lines of a delete's report, every one, each on one line (#423)."""
    return "".join(f"{indent}- {one_line(line)}\n" for line in lines)


def _labelled(ref: Ref) -> str:
    """A work package in a delete's report: "#12 Order parts", "#12"
    without a subject; the subject as a list prints it (``list_value``,
    #463)."""
    name = list_value(ref.name or "")
    return f"#{ref.id} {name}" if name else f"#{ref.id}"


def _end_of(relation: RemovedRelation, wp_id: int | None) -> Ref:
    """The end of ``relation`` that is work package ``wp_id``."""
    if relation.from_work_package.id == wp_id:
        return relation.from_work_package
    return relation.to_work_package


def _scheduled_ends(relation: RemovedRelation) -> tuple[int | None, int | None]:
    """(successor, predecessor) of a follows/precedes relation: OpenProject
    stores "A precedes B" as "B follows A" (#172), both read here; (None,
    None) for the other types, which don't move dates."""
    if relation.type == "follows":
        return relation.from_work_package.id, relation.to_work_package.id
    if relation.type == "precedes":
        return relation.to_work_package.id, relation.from_work_package.id
    return None, None


def _work_packages(count: int) -> str:
    return WORK_PACKAGE if count == 1 else WORK_PACKAGES


def _kept(deletion: Deletion) -> str:
    """The descendants OpenProject kept, and those op-mcp couldn't check
    after the delete, each listed."""
    text = ""
    if deletion.kept:
        count = len(deletion.kept)
        text += (
            f"Kept: {count} descendant {_work_packages(count)} you may not delete. "
            "OpenProject removed the parent of those marked; the others stay "
            "under them:\n"
        )
        text += _listed_lines(
            [
                _labelled(kept.work_package)
                + (" (parent removed)" if kept.parent_removed else "")
                for kept in deletion.kept
            ],
            "  ",
        )
    if deletion.kept_error is not None:
        count = len(deletion.kept_unchecked)
        text += (
            f"⚠️ Could not check whether OpenProject kept {count} descendant "
            f"{_work_packages(count)} in other projects, listed above as deleted "
            "(from 17.7 on it keeps those you may not delete, and removes their "
            f"parent): {deletion.kept_error}\n"
        )
        text += _listed_lines([_labelled(ref) for ref in deletion.kept_unchecked], "  ")
    return text


def _hours(hours: float) -> str:
    """The hours logged, to every digit, as the result gives them (time
    entries print theirs so)."""
    return f"{hours!r} h"


def _deletion(wp_id: int, deletion: Deletion) -> str:
    """What was deleted along with work package ``wp_id``, what was kept, and
    the work packages outside that lost a predecessor or a successor."""
    if deletion.error is not None:
        return (
            "\n⚠️ Could not list what was deleted with it (child work packages, "
            f"relations, logged time): {deletion.error}\n"
        )
    deleted = deletion.descendants
    relations = deletion.relations
    # Without descendants there are no relations inside the subtree either.
    if not (deleted or relations or deletion.time_entries):
        if deletion.kept or deletion.kept_error is not None:
            return "\nNothing else was deleted with it.\n" + _kept(deletion)
        return (
            "\nNothing else was deleted with it: it had no child work packages "
            "you can see, no relations and no logged time.\n"
        )

    text = "\nDeleted with it:\n"
    if deleted:
        count = len(deleted)
        prefix = "" if deletion.descendants_complete else "at least "
        text += f"  - {prefix}{count} descendant {_work_packages(count)}:\n"
        text += _listed_lines([_labelled(ref) for ref in deleted], "    ")
        if not deletion.descendants_complete:
            text += (
                f"    (listing stopped at {_MAX_DESCENDANTS}; the relations and "
                "time below are those of the work packages listed)\n"
            )
    if relations:
        count = len(relations)
        noun = "relation" if count == 1 else "relations"
        text += f"  - {count} {noun} to work packages outside it:\n"
        text += _listed_lines(
            [
                f"#{rel.id}: {_labelled(rel.from_work_package)} {rel.type} "
                f"{_labelled(rel.to_work_package)}"
                for rel in relations
            ],
            "    ",
        )
    within = deletion.relations_within
    if within:
        noun = "relation" if within == 1 else "relations"
        text += f"  - {within} {noun} between the deleted work packages\n"
    entries = deletion.time_entries
    if entries:
        noun = "entry" if entries == 1 else "entries"
        text += (
            f"  - logged time: {entries} time {noun}, "
            f"{_hours(deletion.logged_hours)} in total\n"
        )
    text += _kept(deletion)

    lost = []
    gone = {wp_id, *(ref.id for ref in deleted)}
    for rel in relations:
        after, before = _scheduled_ends(rel)
        if after is None or before is None:
            continue
        if after in gone:  # the work package outside waited for nothing
            outside, removed, role = before, after, "a successor"
        else:
            outside, removed, role = after, before, "a predecessor"
        lost.append(
            f"{_labelled(_end_of(rel, outside))} lost {role}: "
            f"{_labelled(_end_of(rel, removed))} (relation #{rel.id})"
        )
    if lost:
        text += "Work packages outside it that lost a predecessor or successor:\n"
        text += _listed_lines(lost, "  ")
    return text


@render.register
def _(result: DeletedWorkPackage) -> str:
    text = f"✅ Work package #{result.id} deleted successfully\n"
    text += _deletion(result.id, result.deleted)
    return text + _rescheduled(result.rescheduled, _DELETE_UNCHECKED)


# What a comment's confirmation says before the changes OpenProject recorded
# in the same activity (WorkPackageComment.details; #277 area 8, decision 4).
MERGED_CHANGES = (
    "Changes OpenProject recorded in the same activity (it merges a comment "
    "into the same user's changes of the last few minutes; the comment didn't "
    "make them):\n"
)


@render.register
def _(result: WorkPackageComment) -> str:
    text = (
        f"✅ Comment added to work package #{result.work_package_id} successfully!\n\n"
    )
    text += _notice(result.notices, "internal_ignored")
    text += f"**Activity ID**: {result.id}\n"
    text += f"**Kind**: {result.kind}\n"
    text += f"**Internal**: {yes_no(result.internal)}\n"
    text += _block("**Comment**", result.comment or "none")
    text += f"**Posted by**: {_by(result.user, listed=False)}\n"
    created = sent_time(result.created_at)
    if result.details:
        # OpenProject merged the comment into an older activity: its time is
        # when that activity began (WorkPackageComment.created_at).
        created += (
            " (when the activity began: OpenProject merged the comment into it, "
            "so this can be before the comment was posted)"
        )
    text += f"**Created**: {created}\n"
    if result.details:
        text += "\n" + MERGED_CHANGES
        text += "".join(f"  - {one_line(detail)}\n" for detail in result.details)
    return text + _other_notices(result.notices, _COMMENT_PLACED)


# What an edited comment's confirmation says before the changes OpenProject
# recorded in the same activity (UpdatedWorkPackageComment.details, #59).
KEPT_CHANGES = (
    "Changes OpenProject recorded in the same activity (the edit didn't make them):\n"
)


@render.register
def _(result: UpdatedWorkPackageComment) -> str:
    text = (
        f"✅ Comment on work package #{result.work_package_id} updated "
        "successfully!\n\n"
    )
    text += f"**Activity ID**: {result.id}\n"
    text += f"**Kind**: {result.kind}\n"
    text += f"**Internal**: {yes_no(result.internal)}\n"
    text += f"**Posted by**: {_by(result.user, listed=False)}\n"
    text += f"**Created**: {sent_time(result.created_at)}\n"
    text += _block("**Comment**", result.comment or "none")
    text += "\n" + _block(
        "**Text before the edit** (OpenProject keeps no copy)",
        result.previous_comment,
    )
    if result.details:
        text += "\n" + KEPT_CHANGES
        text += "".join(f"  - {one_line(detail)}\n" for detail in result.details)
    return text
