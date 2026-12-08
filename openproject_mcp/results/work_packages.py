"""The results of the work-package read tools: list_work_packages,
search_work_packages and get_work_package (tools/work_packages.py), and
list_work_package_children (tools/hierarchy.py).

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
"""

from datetime import date, datetime

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel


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
