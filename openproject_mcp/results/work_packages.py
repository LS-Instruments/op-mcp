"""The results of the work-package read tools: list_work_packages,
search_work_packages and get_work_package (tools/work_packages.py), and
list_work_package_children (tools/hierarchy.py); and of the reference lists
and activities: list_types, list_statuses, list_priorities,
list_work_package_activities and get_work_package_allowed_values (#277
area 7), and list_categories (#57).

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

Whether a work package's status is closed is published as ``is_closed``,
from the status's own setting, not its name (#569), and a parent as
``ParentRef``, with the ID OpenProject shows for it (17.5+).

``WorkPackageSearchList`` publishes the call's query, project and open-only
flag, which its text states: a value the call gave that the text echoes is
a fact in both forms (ADR 0006, Q4; #277 area 5, decision 4 (a)), as
list_projects publishes ``show_hierarchy``.

``AllowedValuesReport`` types a field's values as #277 Q3 (b) decided
(``FieldValue``), and keeps a duration as OpenProject's ISO 8601 string
(ADR 0005, Q10 (a)). It publishes the changes the call proposed, which its
text echoes (``proposed_type_id``, ``proposed_status_id``,
``proposed_project_id``; ADR 0006, Q4; #277 area 7, decision 2), named so
that they don't clash with ``project_id``, a new work package's project.
A link that names no resource by ID (costsByType's, on OpenProject 15-16) is
null, not a reference: ``Ref(id=null, name=null)`` means one the API key
can't see (#277 area 7, decision 3).

An activity's ``kind`` is op-mcp's word for OpenProject's ``_type``
("comment", "changes"; #277 area 7, decision 1), snake_case like every other
kind.

The writes (#277 area 8): ``CreatedWorkPackage`` and ``UpdatedWorkPackage``
are the work package as ``WorkPackage`` publishes it, flat, with the custom
fields the call set (``custom_fields_set``, in the shape of ADR 0002, part
5, "Custom fields"; named so that ``custom_fields`` stays free for all of a
work package's custom fields, #277 area 8, decision 2), the fields
OpenProject set or changed on its own (``FieldChange``, typed as
``FieldValue``, #277 Q3 (b)), the other work packages it rescheduled
(results/rescheduling.py) and the notices beside it (#277, Q23 (a)). A
change names its field as the work package's own fields do, snake_case, with
one name, ``versions``, on every major, as ``rescheduled`` names its fields
(#277 area 8, decision 1). An update also lists the custom fields the
new project or type doesn't use (``DroppedCustomField``, #568), whose keys
OpenProject's answer leaves out, not null: those a move hid, whose values
OpenProject keeps, and those a type change removed, whose values it
deleted. ``DeletedWorkPackage`` publishes what went with a deleted work
package and what OpenProject kept (``Deletion``), and
``WorkPackageComment`` the comment posted, as an activity, as
``UpdatedWorkPackageComment`` publishes an edited one, with the text it
replaced (#59). They hide no value: their text states what they publish (ADR 0006; #277 area 8, the
parity text pull request removed ``fields_given`` and a change's
``api_name``, ADR 0004, D3).
"""

from datetime import date, datetime

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel
from openproject_mcp.results.rescheduling import Rescheduling


class ProjectRef(Ref):
    """The project a work package belongs to, with its identifier (#277,
    Q18 (a))."""

    identifier: str | None = Field(
        description="Its identifier, the short name in its URL and in "
        "project-based work package IDs such as 'PROJ-42'; null when "
        "OpenProject doesn't send it."
    )


class ParentRef(Ref):
    """A work package's parent, with the ID OpenProject shows for it
    (#569)."""

    display_id: str | None = Field(
        description="The ID OpenProject shows for it: the ID as text, or a "
        "project-based ID such as 'PROJ-42' where the instance uses them; null "
        "where OpenProject doesn't send it (before 17.5), and when the API key "
        "can't see the parent."
    )


IS_CLOSED = (
    "true when its status is a closed one, as the status's own setting says "
    "(see list_statuses), not its name; false for an open one; null when "
    "op-mcp couldn't tell. A change to a status's closed setting shows "
    "within 5 minutes."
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
    is_closed: bool | None = Field(description=IS_CLOSED)
    priority: Ref = Field(description="Its priority (see list_priorities).")
    assignee: Ref | None = Field(
        description="Who it is assigned to: a user, group or placeholder user; "
        "null when nobody is."
    )
    parent: ParentRef | None = Field(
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
    is_closed: bool | None = Field(description=IS_CLOSED)
    priority: Ref = Field(description="Its priority (see list_priorities).")
    project: ProjectRef = Field(description="The project it belongs to.")
    assignee: Ref | None = Field(
        description="Who it is assigned to: a user, group or placeholder user; "
        "null when nobody is."
    )
    parent: ParentRef | None = Field(
        description="Its parent work package; null when it has none, or when "
        "the API key can't see it: OpenProject sends both the same way."
    )
    versions: list[Ref] = Field(
        description="The versions it is planned for (see list_versions): one at "
        "most, or several from OpenProject 17.7 on, where the instance allows "
        "several; [] for none."
    )
    category: Ref | None = Field(
        description="Its category, one of its project's (see list_categories); "
        "null when it has none."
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


class WorkPackageCategory(ResultModel):
    """A project's work package category, as list_categories shows it."""

    id: int = Field(description="Category ID: what category_id and category_ids take.")
    name: str = Field(description="Its name, as OpenProject shows it.")
    default_assignee: Ref | None = Field(
        description="Its default assignee, a member of the project: OpenProject "
        "assigns it to a new work package filed under this category when the "
        "call gives no assignee; not on later updates or moves. null when none "
        "is set."
    )


class WorkPackageCategoryList(ResultModel):
    """The categories of a project that list_categories found."""

    items: list[WorkPackageCategory] = Field(description="The categories.")
    page: Page = Field(description="Where these categories sit in the whole list.")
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
        description="What it is: comment for one with a comment (it may also have "
        "changes), or for changes that were made and then undone (see comment); "
        "changes for changes alone. New kinds may be added."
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
        description="Its value now; null when it is not set, for a link that names "
        "no resource by ID (costsByType, a collection, on OpenProject 15-16), and "
        "for a new work package; [] for a field that takes several values and has "
        "none. " + _VALUE
    )
    proposed: FieldValue = Field(
        description="Its value after the proposed changes, the same as current "
        "when they leave it as it is; for a new work package, the value it would "
        "be created with; null when not set and for a link that names no "
        "resource by ID, [] for a field that takes several values and has none. "
        "Typed as current."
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
    proposed_type_id: int | None = Field(
        description="The type the call proposed (type_id): for a new work package, "
        "the type it would have; null for none."
    )
    proposed_status_id: int | None = Field(
        description="The status the call proposed (status_id); null for none."
    )
    proposed_project_id: int | None = Field(
        description="The project the call proposed to move the work package to "
        "(project_id); null for none, and for a new work package, whose project "
        "is project_id."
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


class CustomField(ResultModel):
    """A custom field a work package type shows in a project."""

    key: str = Field(
        description="What the custom_fields parameter of create_work_package and "
        "update_work_package calls it ('customField3')."
    )
    name: str = Field(description="Its name, as OpenProject shows it.")
    kind: str = Field(
        description="The kind of value it holds: text, long text (Markdown), "
        "integer, decimal, boolean, date, date and time, link (a web address), "
        "list (one of its options), user (a user, group or placeholder user), "
        "version, hierarchy item (of a hierarchy or a weighted item list) or "
        "calculated value (OpenProject works it out). New values may be added; "
        "a kind op-mcp doesn't know is given by OpenProject's name."
    )
    multiple: bool = Field(description="true when it takes several values.")
    required: bool = Field(
        description="true when a work package of this type needs a value for it."
    )
    writable: bool = Field(
        description="false when OpenProject says this API key can't set it, such "
        "as a key that may neither create nor edit work packages in the project."
    )
    restricted: bool = Field(
        description="true when it accepts only certain values (allowed_values); "
        "false when it takes any value of its kind, within the length, range "
        "or format OpenProject may set for it."
    )
    allowed_values: list[AllowedValue] = Field(
        description="The values it accepts, or those that match value_contains, "
        "at most the first 50, each with its ID (a hierarchy item by its path, "
        "'Detector / Lens'); [] when it isn't restricted, when there are none, "
        "or when the values couldn't be read."
    )
    allowed_total: int | None = Field(
        description="How many values it accepts, or how many match "
        "value_contains: more than allowed_values holds when the list was cut at "
        "50; 0 when there are none; null when it isn't restricted, or when the "
        "values couldn't be read."
    )


class CustomFieldList(ResultModel):
    """The custom fields a work package type shows in a project."""

    project_id: int = Field(description="The project.")
    type: Ref = Field(description="The work package type.")
    field: str | None = Field(
        description="The one field asked for, by its key; null for all of them."
    )
    value_contains: str | None = Field(
        description="The text the listed values hold in their name; null for "
        "all values."
    )
    items: list[CustomField] = Field(description="The custom fields.")
    page: Page = Field(description="Where these fields sit in the whole list.")
    notices: list[Notice] = Field(
        description="What to know about this answer. Codes: values_unavailable "
        "(the values of restricted fields couldn't be read; the message says "
        "why), values_cut (fields with more values than the first 50 given), "
        "search_incomplete (fields with more values than value_contains could "
        "search)."
    )


# --- the work-package writes (#277 area 8) -------------------------------------
#
# create_work_package and update_work_package return the work package as
# get_work_package shows it, flat, with what the write did beside it (#277,
# Q23 (a)): the custom fields the call set, the fields OpenProject set or
# changed on its own (``changes``, typed as #277 Q3 (b) decided), the other
# work packages it rescheduled (``rescheduled``, results/rescheduling.py) and
# the notices. delete_work_package returns the ID with what OpenProject
# deleted with it and what it kept (``deleted``), and add_work_package_comment
# the comment, as list_work_package_activities shows an activity.

# The notice codes of the writes (``notices``): advice, or a part of the call
# that OpenProject didn't apply.
_WRITE_NOTICES = (
    "What to know about this answer. Codes: milestone_date (a milestone has "
    "one date: which of the dates given OpenProject kept), dates_from_parent "
    "(a new child took its parent's dates), status_not_set (the work package "
    "was created, but not in the status asked for), schedule_mode_not_applied "
    "(OpenProject kept the other scheduling mode), percentage_done_read_only "
    "(percentage_done was skipped; the other fields were updated)."
)


class FieldChange(ResultModel):
    """A field of the work package that OpenProject set or changed on its
    own: the call didn't ask for it."""

    field: str = Field(
        description="The field, by op-mcp's snake_case name, as this answer "
        "names the work package's own fields and rescheduled its changes: "
        "status, type, priority, assignee, responsible, category, versions, "
        "observed_in_versions, project, parent, start_date, due_date, date (a "
        "milestone's one date), percentage_done, schedule_manually or "
        "description. versions on every OpenProject version: one version at "
        "most, or several from 17.7 on. New values may be added. "
        "get_work_package_allowed_values' fields parameter takes OpenProject's "
        "API names instead: startDate, dueDate, percentageDone, "
        "scheduleManually, observedInVersions, and version for versions; the "
        "other names are the same."
    )
    before: FieldValue = Field(
        description="Its value before the call; null when it was not set, and "
        "for a new work package. A link is a reference; versions and "
        "observed_in_versions are always a list of references, [] for none; "
        "a date is a date; percentage_done a number, schedule_manually a "
        "boolean (true: manual), description its raw Markdown."
    )
    after: FieldValue = Field(
        description="Its value after the call, in the same form as before; "
        "null when it is not set now."
    )


class CustomFieldValue(ResultModel):
    """A custom field the call set, as OpenProject stored it."""

    key: str = Field(
        description="The custom field, as the custom_fields parameter names it "
        "('customField3')."
    )
    name: str | None = Field(
        description="Its name; null: OpenProject's answer to a write doesn't "
        "name it (get_work_package_allowed_values with fields=[key] does)."
    )
    value: str | None = Field(
        description="Its value now: text as its raw text; a linked value (a "
        "list option, a user, a version) as its name and ID, 'Ada Lovelace "
        "(ID: 5)', several joined with ', '; a number as written, a boolean as "
        "Yes or No. null when it is empty: the call cleared it, or OpenProject "
        "didn't store the value."
    )


class DroppedCustomField(ResultModel):
    """A custom field that had a value before the call and that the work
    package no longer shows: its new project or type doesn't use it (#568).
    Whether OpenProject kept the value depends on the list it is in."""

    key: str = Field(
        description="The custom field, as the custom_fields parameter names it "
        "('customField3')."
    )
    name: str | None = Field(
        description="Its name, from the schema of the work package's former "
        "project and type; null when op-mcp couldn't read it there."
    )
    value: str = Field(
        description="Its value before the call, in the form custom_fields_set "
        "gives a value."
    )


class CreatedWorkPackage(WorkPackage):
    """The work package create_work_package created, as OpenProject stored
    it, with what OpenProject did that the call didn't ask for."""

    custom_fields_set: list[CustomFieldValue] = Field(
        description="The custom fields the call set, by key, as OpenProject "
        "stored them; [] for none."
    )
    changes: list[FieldChange] = Field(
        description="The fields OpenProject filled in on its own (before is "
        "null): a child created without dates gets its parent's dates, a type "
        "can come with a description template; [] for none."
    )
    rescheduled: Rescheduling | None = Field(
        description="The other work packages OpenProject rescheduled on its "
        "own: a parent scheduled automatically takes its dates from its "
        "children. null without parent_id: a new work package without a "
        "parent moves no other, and op-mcp doesn't check."
    )
    notices: list[Notice] = Field(description=_WRITE_NOTICES)


class UpdatedWorkPackage(WorkPackage):
    """The work package update_work_package changed, as it is now, with what
    OpenProject did that the call didn't ask for."""

    custom_fields_set: list[CustomFieldValue] = Field(
        description="The custom fields the call set or cleared, by key, as "
        "OpenProject stored them; [] for none."
    )
    changes: list[FieldChange] = Field(
        description="The fields OpenProject changed on its own, which the call "
        "didn't set, among those op-mcp compares: status, type, priority, "
        "assignee, responsible, category, versions, observed_in_versions, "
        "project, parent, start_date, due_date, date, percentage_done and "
        "schedule_manually. A type change can reset the status, a status "
        "change can recompute percentage_done, a move to another project can "
        "drop the versions it can't use and changes the category: to the "
        "target project's category of the same name, or to none; [] for "
        "none. Other fields, such as Work, Remaining work and duration, are "
        "not compared (a percentage_done change can adjust Remaining work). "
        "get_work_package_allowed_values gives a field's value now and which "
        "values are allowed; its fields parameter takes OpenProject's API "
        "names (startDate, percentageDone, ...; see field)."
    )
    custom_fields_hidden: list[DroppedCustomField] = Field(
        description="The custom fields that had a value and that a move to "
        "another project hid, the type unchanged, because the target project "
        "doesn't use them. OpenProject keeps each value, and it comes back if "
        "the field is enabled there; [] for none. A field the call set is in "
        "custom_fields_set instead."
    )
    custom_fields_removed: list[DroppedCustomField] = Field(
        description="The custom fields that had a value and that a type "
        "change, with a move or not, removed because the new type doesn't use "
        "them there. OpenProject deleted each value: enabling the field again "
        "doesn't bring it back, and only the work package's activity still "
        "shows it; [] for none. A field the call set is in custom_fields_set "
        "instead."
    )
    rescheduled: Rescheduling | None = Field(
        description="The other work packages OpenProject rescheduled on its "
        "own; null when the call changed nothing that schedules (dates, "
        "scheduling mode, parent, type), for which op-mcp doesn't check."
    )
    notices: list[Notice] = Field(description=_WRITE_NOTICES)


class RemovedRelation(ResultModel):
    """A relation deleted with the work package, to a work package outside
    what was deleted."""

    id: int = Field(description="Relation ID.")
    type: str = Field(
        description="How from_work_package related to to_work_package, read as "
        '"from <type> to", as OpenProject stored it (a precedes relation is '
        "stored as follows, the two work packages swapped): relates, "
        "duplicates, duplicated, blocks, blocked, precedes, follows, includes, "
        "partof, requires or required. New values may be added."
    )
    from_work_package: Ref = Field(
        description='The work package the relation started from (A in "A '
        '<type> B"), named by its subject.'
    )
    to_work_package: Ref = Field(
        description='The work package the relation pointed to (B in "A <type> '
        'B"), named by its subject.'
    )


class KeptWorkPackage(ResultModel):
    """A descendant OpenProject kept: the API key may not delete it."""

    work_package: Ref = Field(description="The work package, named by its subject.")
    parent_removed: bool = Field(
        description="true when OpenProject removed its parent; false when it "
        "stays under another kept work package."
    )


class Deletion(ResultModel):
    """What OpenProject deleted with a work package, and what it kept."""

    descendants: list[Ref] = Field(
        description="Its descendants deleted with it (its children, theirs, "
        "and so on), those the API key can see, named by their subjects; [] "
        "for none."
    )
    descendants_complete: bool = Field(
        description="false when op-mcp stopped listing the descendants at "
        "200: there were more, and the relations and logged time are those of "
        "the work packages listed; also false when op-mcp couldn't list what "
        "was deleted (error)."
    )
    relations: list[RemovedRelation] = Field(
        description="The relations deleted with it to work packages outside "
        "what was deleted; the work packages at their other end are kept, and "
        "one that was a successor or predecessor lost it. [] for none."
    )
    relations_within: int = Field(
        description="How many relations between the deleted work packages were "
        "deleted with them."
    )
    time_entries: int = Field(
        description="How many time entries logged on the deleted work packages "
        "were deleted with them."
    )
    logged_hours: float = Field(
        description="The hours of those time entries, of those op-mcp could read."
    )
    kept: list[KeptWorkPackage] = Field(
        description="The descendants OpenProject kept, because the API key may "
        "not delete work packages in their project (OpenProject 17.7+); [] for "
        "none."
    )
    kept_unchecked: list[Ref] = Field(
        description="Descendants in other projects that op-mcp couldn't check "
        "after the delete (kept_error): listed in descendants, though "
        "OpenProject may have kept them (17.7+). [] for none."
    )
    kept_error: str | None = Field(
        description="Why op-mcp couldn't check which descendants OpenProject "
        "kept; null when it checked."
    )
    error: str | None = Field(
        description="Why op-mcp couldn't list what was deleted with it before "
        "the delete: then the lists are empty and the counts 0, and the "
        "descendants, their relations and their logged time may still have "
        "been deleted. null when it listed them."
    )


class DeletedWorkPackage(ResultModel):
    """The work package delete_work_package deleted, with what OpenProject
    deleted with it and what it rescheduled."""

    id: int = Field(description="ID of the deleted work package.")
    deleted: Deletion = Field(
        description="What OpenProject deleted with it, and the descendants it kept."
    )
    rescheduled: Rescheduling = Field(
        description="The other work packages OpenProject rescheduled on its "
        "own: a parent takes its dates from the children left, and a successor "
        "that lost its last predecessor can go back to manual scheduling."
    )


class WorkPackageComment(WorkPackageActivity):
    """The comment add_work_package_comment posted, as OpenProject stored
    it: an entry of the work package's activity. OpenProject merges a
    comment into the same user's recent journal, so the entry can hold
    changes made before the comment (#277 area 8, decision 4)."""

    created_at: datetime = Field(
        description="When the activity was made. OpenProject merges a comment "
        "into the same user's journal of the last few minutes (the instance's "
        "aggregation time), so this can be when that journal began, before "
        "the comment was posted."
    )
    details: list[str] = Field(
        description="The changes of the activity, each as OpenProject words it "
        "('Status changed from New to In progress'); [] for none. They belong "
        "to the journal OpenProject merged the comment into: changes the same "
        "user made shortly before, not changes the comment made."
    )

    work_package_id: int = Field(
        description="The work package commented on (a project-based ID given "
        "resolved to its numeric ID)."
    )
    notices: list[Notice] = Field(
        description="What to know about this answer. Codes: internal_ignored "
        "(internal=true was asked for, and OpenProject stored the comment "
        "publicly: everyone who can see the work package can read it)."
    )


class UpdatedWorkPackageComment(WorkPackageActivity):
    """The comment update_work_package_comment edited, as OpenProject stored
    it, with the text it replaced (#59)."""

    user: Ref | None = Field(
        description="Who wrote the comment, which an edit by someone else "
        "doesn't change. Its name is null when the API key can't see the user "
        "or op-mcp couldn't look the name up (a failed lookup); the whole "
        "reference is null when OpenProject names no user."
    )
    created_at: datetime = Field(
        description="When the activity was made, which an edit doesn't change."
    )
    details: list[str] = Field(
        description="The changes recorded in the same activity, each as "
        "OpenProject words it ('Status changed from New to In progress'); [] "
        "for none. The edit didn't make them."
    )

    work_package_id: int = Field(
        description="The work package commented on (a project-based ID given "
        "resolved to its numeric ID)."
    )
    previous_comment: str = Field(
        description="The comment's text before the edit, as raw Markdown, read "
        "just before it. OpenProject keeps no copy of it."
    )
