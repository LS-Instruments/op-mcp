"""The Markdown of the work-package read results (tools/work_packages.py),
and the work-package list the lists of work packages print
(``work_package_list``: list_work_packages, search_work_packages and
hierarchy's list_work_package_children); and of the reference lists, the
activities and the allowed-values report (#277 area 7), whose text is still
the one their tools wrote before they returned result models, byte for byte
(ADR 0002, part 6), until the area's parity text pull request: its gaps are
in tests/parity_lists.py.

The text carries every fact the structured content carries (ADR 0006, #277
area 5):

- a work package's type, status, priority and assignee with their IDs
  ("Task (ID: 1)"), in a list as in get_work_package; a listed work package
  also gives the ID OpenProject shows where it differs from the number
  ("### 🔄 PROJ-42 (#42): ..."), and its parent ("Parent: #9 Bench");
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

Whether a listed work package is closed is still read from its status's
name ("(CLOSED)"; #486 tracks a published flag). The sprint lists (#277
area 6) don't print through this module yet: presentation/sprints.py keeps
a copy of the item lines from before this text until the sprints' text
pull request. A list prints each subject and name on one line (#423); a
detail prints them as OpenProject sent them.
"""

from collections.abc import Sequence

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    display_value,
    excerpt,
    notices_block,
    one_line,
    pagination_footer,
    sent_time,
    truncation_warning,
)
from openproject_mcp.results import Notice, Page, Ref, SentLink
from openproject_mcp.results.work_packages import (
    AllowedField,
    AllowedValue,
    AllowedValuesReport,
    FieldError,
    FieldValue,
    WorkPackage,
    WorkPackageActivity,
    WorkPackageActivityList,
    WorkPackageItem,
    WorkPackageList,
    WorkPackageListItem,
    WorkPackagePriorityList,
    WorkPackageSearchList,
    WorkPackageStatusList,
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
    OpenProject doesn't send the name; on one line in a list (#423)."""
    name = ref.name or "Unknown"
    return _with_id(one_line(name) if listed else name, ref)


def _status_label(status: Ref) -> tuple[str, str]:
    """The emoji and the label of a listed work package's status, from its
    name, on one line, with its ID: a list embeds no status, so whether it
    is closed is read from the name too (#486)."""
    name = one_line(status.name or "Unknown")
    lowered = name.lower()
    label = _with_id(name, status)
    if "closed" in lowered or "done" in lowered:
        return "✅", f"{label} (CLOSED)"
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
    label = _with_id(name, priority)
    if "immediate" in lowered or "urgent" in lowered:
        return f"🔴 {label}"
    if "high" in lowered:
        return f"🟠 {label}"
    if "low" in lowered:
        return f"🟢 {label}"
    return label


def _assignee(assignee: Ref | None, *, listed: bool) -> str:
    """Who a work package is assigned to, with their ID: "Unassigned" for
    nobody, "Unknown" when OpenProject doesn't name them."""
    if assignee is None:
        return "Unassigned"
    return _named(assignee, listed=listed)


def _parent(parent: Ref | None, *, listed: bool) -> str | None:
    """The parent work package: "#9 Bench" ("#9" without a name), "hidden
    (a work package you can't see)" where OpenProject says the API key can't
    see it, the name alone for one without an ID; None for none (null)."""
    if parent is None:
        return None
    if parent.id is None and parent.name is None:
        return HIDDEN_PARENT
    name = (one_line(parent.name) if listed else parent.name) if parent.name else ""
    if parent.id is None:
        return name or None
    return f"#{parent.id} {name}".rstrip()


def _heading_id(work_package: WorkPackageItem | WorkPackage) -> str:
    """How a work package's ID leads its heading: "#42", or the ID
    OpenProject shows with the number where they differ (project-based IDs,
    "PROJ-42 (#42)", #283). displayId (17.4+) is the number as text
    otherwise."""
    shown = work_package.display_id
    if shown and shown != str(work_package.id):
        return f"{shown} (#{work_package.id})"
    return f"#{work_package.id}"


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
    another work package (#423)."""
    emoji, status = _status_label(item.status)
    text = f"### {emoji} {_heading_id(item)}: {one_line(item.subject)}\n"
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
    text = pagination_footer(
        page, WORK_PACKAGES, say_complete=True, singular=WORK_PACKAGE
    )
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


@render.register
def _(result: WorkPackage) -> str:
    text = f"✅ Work Package {_heading_id(result)}\n\n"
    text += f"**Subject**: {result.subject}\n\n"
    text += f"**Type**: {_named(result.type, listed=False)}\n"
    text += f"**Status**: {_named(result.status, listed=False)}\n"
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
    # A milestone's single date shows as "Date" (#174).
    if result.is_milestone:
        text += f"**Date**: {result.due_date or NO_MILESTONE_DATE}\n"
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


# --- reference lists, activities and allowed values (#277 area 7) -------------
#
# Each list prints its items, then the pieces every list shares: the safety
# limit's warning, the footer and the notices; an empty one says so, then
# the footer and the notices. OpenProject doesn't page these lists and op-mcp
# reads each whole, so the first two print nothing today (a footer only for
# a page past the end), and no notice is sent: the text is the one the tools
# wrote before they returned result models.

# What the shared pieces call the items (#418).
TYPES = "work package types"
STATUSES = "statuses"
PRIORITIES = "priorities"
ACTIVITIES = "activities"
# A comment's first characters in the activity list, then "...".
COMMENT_PREVIEW = 150
# The changes an activity shows, then "... and N more".
SHOWN_DETAILS = 3
# What the allowed-values report says after a proposed status: the allowed
# statuses are the transitions from the saved one (observed on 17).
STATUS_NOTE = (
    " (allowed statuses below are the transitions from the saved status; "
    "re-check after the update)"
)


def _listed(heading: str, page: Page, noun: str, rows: Sequence[str]) -> str:
    return f"{heading}\n\n" + truncation_warning(page, noun) + "".join(rows)


def _shared(page: Page, noun: str, notices: Sequence[Notice]) -> str:
    return pagination_footer(page, noun) + notices_block(notices)


@render.register
def _(result: WorkPackageTypeList) -> str:
    if not result.items:
        return "No work package types found." + _shared(
            result.page, TYPES, result.notices
        )
    rows = []
    for item in result.items:
        # A name on one line: it can hold a line break (#423).
        row = f"- **{one_line(item.name)}** (ID: {item.id})\n"
        if item.is_default:
            row += "  ✓ Default type\n"
        if item.is_milestone:
            row += "  ✓ Milestone\n"
        rows.append(row)
    heading = "✅ **Available Work Package Types:**"
    return _listed(heading, result.page, TYPES, rows) + _shared(
        result.page, TYPES, result.notices
    )


@render.register
def _(result: WorkPackageStatusList) -> str:
    if not result.items:
        return "No statuses found." + _shared(result.page, STATUSES, result.notices)
    rows = []
    for item in result.items:
        row = f"- **{one_line(item.name)}** (ID: {item.id})\n"
        row += f"  Position: {item.position}\n"
        if item.is_default:
            row += "  ✓ Default status\n"
        if item.is_closed:
            row += "  ✓ Closed status\n"
        rows.append(row)
    heading = "✅ **Available Work Package Statuses:**"
    return _listed(heading, result.page, STATUSES, rows) + _shared(
        result.page, STATUSES, result.notices
    )


@render.register
def _(result: WorkPackagePriorityList) -> str:
    if not result.items:
        return "No priorities found." + _shared(result.page, PRIORITIES, result.notices)
    rows = []
    for item in result.items:
        row = f"- **{one_line(item.name)}** (ID: {item.id})\n"
        row += f"  Position: {item.position}\n"
        if item.is_default:
            row += "  ✓ Default priority\n"
        if item.is_active:
            row += "  ✓ Active\n"
        rows.append(row)
    heading = "✅ **Available Work Package Priorities:**"
    return _listed(heading, result.page, PRIORITIES, rows) + _shared(
        result.page, PRIORITIES, result.notices
    )


def _activity(activity: WorkPackageActivity) -> str:
    """An activity. A user's name, a comment and a change's text (which
    quotes the values, a subject included) can hold line breaks (OpenProject
    15-18): each is printed on one line, so its next line can't read as
    another activity (#423)."""
    user = activity.user.name if activity.user is not None else None
    text = f"**Activity #{activity.id}** - {activity.kind}\n"
    text += f"  By: {one_line(user or 'Unknown')}\n"
    text += f"  Date: {sent_time(activity.created_at)}\n"
    comment = one_line(activity.comment or "")
    if comment:
        cut = "..." if len(comment) > COMMENT_PREVIEW else ""
        text += f"  Comment: {comment[:COMMENT_PREVIEW]}{cut}\n"
    if activity.internal:
        text += "  🔒 Internal comment\n"
    if activity.details:
        text += "  Changes:\n"
        for detail in activity.details[:SHOWN_DETAILS]:
            line = one_line(detail)
            if line:
                text += f"    - {line}\n"
        if len(activity.details) > SHOWN_DETAILS:
            text += f"    - ... and {len(activity.details) - SHOWN_DETAILS} more\n"
    return text + "\n"


@render.register
def _(result: WorkPackageActivityList) -> str:
    if not result.items:
        empty = f"No activities found for work package #{result.work_package_id}."
        return empty + _shared(result.page, ACTIVITIES, result.notices)
    heading = (
        f"✅ Work Package #{result.work_package_id} Activities ({result.page.count}):"
    )
    rows = [_activity(activity) for activity in result.items]
    return _listed(heading, result.page, ACTIVITIES, rows) + _shared(
        result.page, ACTIVITIES, result.notices
    )


def _reference(ref: Ref) -> str:
    """A linked value: "Ada (ID: 5)", "?" for no name, the name alone
    without an ID (a resource the API key can't see)."""
    name = ref.name or "?"
    return name if ref.id is None else f"{name} (ID: {ref.id})"


def _sent(link: SentLink) -> str:
    """A link as 1.x printed it: "title (ID: n)", n the last segment of the
    href, which needn't be an ID (costsByType's, the undisclosed URN); ""
    without an href."""
    if not link.href:
        return ""
    return f"{link.title or '?'} (ID: {link.href.rstrip('/').split('/')[-1]})"


def _value(value: FieldValue, link: SentLink | list[SentLink] | None) -> str:
    """A field's value on one line, text cut to its excerpt; "none" when it
    is not set. A link prints as OpenProject sent it (``link``). A name or a
    subject can hold a line break (OpenProject 15-18), which would start a
    line that reads as another field (#423)."""
    if isinstance(link, SentLink):
        shown = _sent(link)
    elif isinstance(link, list):
        shown = ", ".join(filter(None, (_sent(item) for item in link)))
    elif isinstance(value, Ref):
        shown = _reference(value)
    elif isinstance(value, list):
        shown = ", ".join(_reference(ref) for ref in value)
    elif isinstance(value, str):
        shown = excerpt(value)
    elif value is None:
        shown = ""
    else:
        shown = display_value(value)
    return one_line(shown) or "none"


def _allowed_value(value: AllowedValue) -> str:
    """An allowed value: "ID: name", the name alone without an ID, a plain
    value as it reads."""
    if isinstance(value, Ref):
        name = one_line(value.name or "?")
        return name if value.id is None else f"{value.id}: {name}"
    return one_line(display_value(value))


def _allowed_field(field: AllowedField, *, new: bool) -> str:
    line = f"**{field.name or field.field}** (`{field.field}`)"
    if field.changed:
        current = _value(field.current, field.current_link)
        line += f": {current} → **{_value(field.proposed, field.proposed_link)}**"
        line += " after the change"
        if field.field == "status":
            line += STATUS_NOTE
    else:
        # A new work package has no current value: the value it would get.
        if new:
            line += f": {_value(field.proposed, field.proposed_link)}"
        else:
            line += f": {_value(field.current, field.current_link)}"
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
            f"✅ Allowed values for a new work package in project {result.project_id}"
        )
    else:
        text = f"✅ Allowed values for work package #{result.work_package_id}"
    changes = [
        f"{name}={value}"
        for name, value in (
            ("type_id", result.type_id_given),
            ("status_id", result.status_id_given),
            ("project_id", result.project_id_given),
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
