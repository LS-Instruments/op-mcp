"""The results of the work-package read tools: list_work_packages,
search_work_packages and get_work_package (tools/work_packages.py), and
list_work_package_children (tools/hierarchy.py); and of the reference lists
and activities: list_types, list_statuses, list_priorities,
list_work_package_activities and get_work_package_allowed_values (#277
area 7).

``WorkPackageItem`` is a work package as a list shows it, shared by every
list of work packages (hierarchy's children, results/hierarchy.py, and the
sprint lists when their area moves);
``WorkPackage`` is one work package in full, as get_work_package shows it,
and the shape the work-package writes return (#277, Q23 (a)).

What OpenProject 15-18 always send is never null (#277, Q5 (a), Q6 (a)): a
work package's ID, subject, type, status and priority, and in full its
project, scheduling mode, lock version and timestamps
(work_package_representer.rb; every recorded response). A milestone has
one date, which OpenProject sends as ``date``: it is published as both
``start_date`` and ``due_date``, with ``is_milestone`` true (#277, Q19 (a)),
as update_work_package takes it.

``WorkPackageSearchList`` publishes the call's query, project and open-only
flag, which its text states: a value the call gave that the text echoes is
a fact in both forms (ADR 0006, Q4; #277 area 5, decision 4 (a)), as
list_projects publishes ``show_hierarchy``.

``AllowedValuesReport`` types a field's values as #277 Q3 (b) decided
(``FieldValue``), and keeps a duration as OpenProject's ISO 8601 string
(ADR 0005, Q10 (a)). It keeps the changes the call proposed, which its text
echoes, hidden (``type_id_given``, ``status_id_given``, ``project_id_given``;
#277 Q1 (a), ADR 0004's echoed kind) until the area's parity text pull
request publishes them (ADR 0006, Q4).
"""

from datetime import date, datetime

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel, SentLink


class ProjectRef(Ref):
    """The project a work package belongs to, with its identifier (#277,
    Q18 (a))."""

    identifier: str | None = Field(
        description="Its identifier, the short name in its URL and in "
        "project-based work package IDs such as 'PROJ-42'; null when "
        "OpenProject doesn't send it."
    )


class WorkPackageItem(ResultModel):
    """A work package, as a list shows it."""

    id: int = Field(
        description="Work package ID: what work_package_id and the other work "
        "package parameters take."
    )
    display_id: str | None = Field(
        description="The ID OpenProject shows: the ID as text, or a "
        "project-based ID such as 'PROJ-42' where the instance uses them; null "
        "where OpenProject doesn't send it (before 17.4)."
    )
    subject: str = Field(description="Its subject.")
    type: Ref = Field(description="Its type (see list_types).")
    status: Ref = Field(description="Its status (see list_statuses).")
    priority: Ref = Field(description="Its priority (see list_priorities).")
    assignee: Ref | None = Field(
        description="Who it is assigned to: a user, group or placeholder user; "
        "null when nobody is."
    )
    parent: Ref | None = Field(
        description="Its parent work package; null when it has none, or when "
        "the API key can't see it: OpenProject sends both the same way."
    )
    start_date: date | None = Field(
        description="When it starts; a milestone's one date; null when not set."
    )
    due_date: date | None = Field(
        description="When it is due; a milestone's one date; null when not set."
    )
    is_milestone: bool = Field(
        description="true for a milestone, which has one date: start_date and "
        "due_date are then the same day."
    )
    percentage_done: int | None = Field(
        description="% complete (0-100); null when its progress is not set."
    )


class WorkPackageListItem(WorkPackageItem):
    """A work package, as list_work_packages shows it: with the days it is
    overdue, or the days left until it is due, when the call asks for
    overdue work or for work due soon (#277, Q20 (a))."""

    days_overdue: int | None = Field(
        description="Days since its due date: only with overdue_only; null "
        "otherwise, and when it has no due date."
    )
    days_left: int | None = Field(
        description="Days from today until its due date (0: due today): only "
        "with due_within_days, without overdue_only; null otherwise, and when "
        "it has no due date."
    )


class WorkPackageList(ResultModel):
    """The work packages that match list_work_packages' filters."""

    items: list[WorkPackageListItem] = Field(description="The work packages.")
    page: Page = Field(description="Where these work packages sit in the whole list.")
    notices: list[Notice] = Field(
        description="What to know about this answer. Codes: progress_unset (a "
        "percentage_done filter leaves out the work packages whose progress is "
        "not set), scan_capped (op-mcp stopped checking the conditions "
        "OpenProject can't apply at its safety limit: there are more)."
    )


class WorkPackageSearchList(ResultModel):
    """The work packages search_work_packages found."""

    items: list[WorkPackageItem] = Field(description="The work packages.")
    page: Page = Field(description="Where these work packages sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")
    query: str = Field(description="The text or ID the call searched for (query).")
    project_id: int | None = Field(
        description="The project the call searched in, with its subprojects "
        "(project_id); null for every project the API key can see."
    )
    active_only: bool = Field(
        description="Whether the call searched open work packages only "
        "(active_only); false: closed ones too."
    )


class WorkPackage(ResultModel):
    """A work package in full, as get_work_package shows it."""

    id: int = Field(
        description="Work package ID: what work_package_id and the other work "
        "package parameters take."
    )
    display_id: str | None = Field(
        description="The ID OpenProject shows: the ID as text, or a "
        "project-based ID such as 'PROJ-42' where the instance uses them; null "
        "where OpenProject doesn't send it (before 17.4)."
    )
    subject: str = Field(description="Its subject.")
    description: str | None = Field(
        description="Its description, as raw Markdown; null when it has none."
    )
    type: Ref = Field(description="Its type (see list_types).")
    status: Ref = Field(description="Its status (see list_statuses).")
    priority: Ref = Field(description="Its priority (see list_priorities).")
    project: ProjectRef = Field(description="The project it belongs to.")
    assignee: Ref | None = Field(
        description="Who it is assigned to: a user, group or placeholder user; "
        "null when nobody is."
    )
    parent: Ref | None = Field(
        description="Its parent work package; null when it has none, or when "
        "the API key can't see it: OpenProject sends both the same way."
    )
    versions: list[Ref] = Field(
        description="The versions it is planned for (see list_versions): one at "
        "most, or several from OpenProject 17.7 on, where the instance allows "
        "several; [] for none."
    )
    start_date: date | None = Field(
        description="When it starts; a milestone's one date; null when not set."
    )
    due_date: date | None = Field(
        description="When it is due; a milestone's one date; null when not set."
    )
    is_milestone: bool = Field(
        description="true for a milestone, which has one date: start_date and "
        "due_date are then the same day."
    )
    schedule_manually: bool = Field(
        description="true when it is scheduled manually: its dates stay as set, "
        "but OpenProject may switch it to automatic when it gets a predecessor; "
        "false when its dates follow its predecessors and children."
    )
    percentage_done: int | None = Field(
        description="% complete (0-100); null when its progress is not set."
    )
    lock_version: int = Field(
        description="Its lock version, which OpenProject raises with each change."
    )
    created_at: datetime = Field(description="When it was created.")
    updated_at: datetime = Field(description="When it last changed.")


# --- reference lists, activities and allowed values (#277 area 7) -------------
#
# The types, statuses and priorities a work package takes, its activities, and
# the allowed-values report of its form. What OpenProject 15-18 always send is
# never null (#277, Q5 (a), Q6 (a)): a type's, status's and priority's ID,
# name and flags, and an activity's ID, kind and time.


class WorkPackageType(ResultModel):
    """A work package type, as list_types shows it."""

    id: int = Field(description="Type ID: what type_id and type_ids take.")
    name: str = Field(description="Its name, as OpenProject shows it.")
    is_default: bool = Field(
        description="true for a type OpenProject enables by default in new "
        "projects. Several types can have it, and it doesn't choose the type of "
        "a new work package."
    )
    is_milestone: bool = Field(
        description="true for a milestone type: its work packages have one date."
    )


class WorkPackageTypeList(ResultModel):
    """The work package types list_types found."""

    items: list[WorkPackageType] = Field(description="The types.")
    page: Page = Field(description="Where these types sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class WorkPackageStatus(ResultModel):
    """A work package status, as list_statuses shows it."""

    id: int = Field(description="Status ID: what status_id and status_ids take.")
    name: str = Field(description="Its name, as OpenProject shows it.")
    position: int = Field(
        description="Its place in OpenProject's order of statuses (1 first)."
    )
    is_default: bool = Field(
        description="true for the default status, which a new work package gets."
    )
    is_closed: bool = Field(
        description="true for a status that closes a work package: lists of "
        "open work packages (active_only) leave it out."
    )


class WorkPackageStatusList(ResultModel):
    """The work package statuses list_statuses found."""

    items: list[WorkPackageStatus] = Field(description="The statuses.")
    page: Page = Field(description="Where these statuses sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class WorkPackagePriority(ResultModel):
    """A work package priority, as list_priorities shows it."""

    id: int = Field(description="Priority ID: what priority_id and priority_ids take.")
    name: str = Field(description="Its name, as OpenProject shows it.")
    position: int = Field(
        description="Its place in OpenProject's order of priorities (1 first, "
        "the lowest)."
    )
    is_default: bool = Field(
        description="true for the default priority, which a new work package gets."
    )
    is_active: bool = Field(
        description="false for a priority OpenProject no longer offers: the work "
        "packages that have it keep it."
    )


class WorkPackagePriorityList(ResultModel):
    """The work package priorities list_priorities found."""

    items: list[WorkPackagePriority] = Field(description="The priorities.")
    page: Page = Field(description="Where these priorities sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class WorkPackageActivity(ResultModel):
    """An entry of a work package's activity history: a comment, changes to
    its fields, or both."""

    id: int = Field(description="Activity ID.")
    kind: str = Field(
        description="What it is, as OpenProject names it: Activity::Comment for "
        "one with a comment, or for changes that were made and then undone (see "
        "comment); Activity for changes alone. New kinds may be added."
    )
    user: Ref | None = Field(
        description="Who made it. Its name is null when the API key can't see "
        "the user or op-mcp couldn't look the name up (a failed lookup); the "
        "whole reference is null when OpenProject names no user."
    )
    created_at: datetime = Field(description="When it was made.")
    comment: str | None = Field(
        description="Its comment, as raw Markdown; null when it has none. When "
        "the changes were made and then undone (no details), OpenProject puts "
        "its own italic note here, in the API key's language ('_The changes "
        "were retracted._' in English): the user didn't write it."
    )
    internal: bool = Field(
        description="true for an internal comment, which only users allowed to "
        "see internal comments can read; always false before OpenProject 16.1, "
        "which has no internal comments."
    )
    details: list[str] = Field(
        description="The changes it made, each as OpenProject words it "
        "('Status changed from New to In progress'); [] for none."
    )


class WorkPackageActivityList(ResultModel):
    """A work package's activity history, as list_work_package_activities
    shows it."""

    work_package_id: int = Field(
        description="The work package (a project-based ID given resolved to its "
        "numeric ID)."
    )
    items: list[WorkPackageActivity] = Field(description="The activities.")
    page: Page = Field(description="Where these activities sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


# A field's value in a work package or its form (#277, Q3 (b)): a link is a
# reference, several links a list of them; a date is a date; anything else as
# OpenProject sends it, durations included (ADR 0005, Q10 (a)).
FieldValue = Ref | list[Ref] | date | bool | int | float | str | None
# A value a field accepts: a resource, or a plain value.
AllowedValue = Ref | bool | int | float | str

_VALUE = (
    "A link is a reference (a list of them for a field with several, such as "
    "targetVersions or a multi-value custom field); a Date field's value is a "
    "date; text is its raw text; anything else is as OpenProject sends it. "
    "Durations are OpenProject's ISO 8601 strings: in estimatedTime, "
    "remainingTime, spentTime and the derived ones they are hours, a day being "
    "24 hours ('P1DT6H' is 30 hours); in duration each D is one working day "
    "(one day where ignoreNonWorkingDays is set). The form follows the "
    "proposed type: a milestone's has date and no startDate, dueDate, "
    "derivedStartDate, derivedDueDate or duration (asking for them gives "
    "unknown_field), any other type's the reverse; when type_id changes a "
    "milestone to another type or back, current is null for a field the old "
    "type lacks."
)


class AllowedField(ResultModel):
    """A field of a work package's form: its value now, after the proposed
    changes, and the values it accepts."""

    field: str = Field(
        description="Its API name, as the fields parameter takes it ('status', "
        "'customField3'). version is reported as targetVersions where the form "
        "has no version (OpenProject 17.8+, by default)."
    )
    name: str = Field(description="Its name, as OpenProject shows it.")
    writable: bool = Field(
        description="false when it is read-only in this state: OpenProject sets "
        "it itself, so an update can't change it."
    )
    current: FieldValue = Field(
        description="Its value now; null when it is not set, and for a new work "
        "package; [] for a field that takes several values and has none. " + _VALUE
    )
    proposed: FieldValue = Field(
        description="Its value after the proposed changes, the same as current "
        "when they leave it as it is; for a new work package, the value it would "
        "be created with; null when not set, [] for a field that takes several "
        "values and has none. Typed as current."
    )
    changed: bool = Field(
        description="true when the proposed changes would change the value of an "
        "existing work package's field; false for a new work package."
    )
    allowed_values: list[AllowedValue] = Field(
        description="The values it accepts in this state, at most the first 50: "
        "resources as references, other values as OpenProject sends them; [] "
        "when it accepts none, or any value (allowed_total null). For status, "
        "the transitions from the saved status, even when another is proposed: "
        "check again after the update."
    )
    allowed_total: int | None = Field(
        description="How many values it accepts: more than allowed_values holds "
        "when the list was cut at 50; 0 when it accepts none; null when "
        "OpenProject gives no list, so it takes any value of its kind."
    )
    current_link: SentLink | list[SentLink] | None = Field(
        exclude=True,
        description="current's link, or list of links, as OpenProject sent it: "
        "the text prints its title and the last segment of its href, as 1.x did "
        "(costsByType's ends in no ID, the undisclosed URN's title explains it); "
        "null for a field that is no link, and for a new work package. Not sent.",
    )
    proposed_link: SentLink | list[SentLink] | None = Field(
        exclude=True,
        description="proposed's link, or list of links, as OpenProject sent it, "
        "like current_link. Not sent.",
    )


class FieldError(ResultModel):
    """A validation error of the form: what an update with these changes
    would be refused for."""

    field: str = Field(
        description="The field the error is about, as the form names it."
    )
    attribute: str | None = Field(
        description="The attribute OpenProject names in the error's details; "
        "null when it names none."
    )
    message: str | None = Field(
        description="OpenProject's message; null when it sends none."
    )


class AllowedValuesReport(ResultModel):
    """What get_work_package_allowed_values found in a work package's form, a
    dry run that saves nothing."""

    work_package_id: int | None = Field(
        description="The work package checked (a project-based ID given resolved "
        "to its numeric ID); null for a new work package."
    )
    project_id: int | None = Field(
        description="The project a new work package would be created in; null "
        "for an existing work package."
    )
    fields: list[AllowedField] = Field(
        description="The fields asked for, in the order asked, without the "
        "unknown ones."
    )
    validation_errors: list[FieldError] = Field(
        description="What an update with the proposed changes would be refused "
        "for; [] when OpenProject would accept them. A new work package's "
        "missing subject is left out."
    )
    notices: list[Notice] = Field(
        description="What to know about this answer. Codes: unknown_field (a "
        "field asked for that the form doesn't have; the message lists the "
        "ones it has)."
    )
    type_id_given: int | None = Field(
        exclude=True,
        description="The type the call proposed (type_id); null for none. Not sent.",
    )
    status_id_given: int | None = Field(
        exclude=True,
        description="The status the call proposed (status_id); null for none. "
        "Not sent.",
    )
    project_id_given: int | None = Field(
        exclude=True,
        description="The project the call proposed to move the work package to "
        "(project_id); null for none, and for a new work package. Not sent.",
    )
