"""The results of the sprint tools (tools/sprints.py, OpenProject 17.3+):
list_sprints, get_sprint, list_sprint_work_packages and
list_backlog_work_packages.

A sprint is OpenProject's sprint resource (/api/v3/sprints), which the
Backlogs module sends from 17.3 on; before 17.3 the tools refuse the call
("Unavailable"), so no older major has a shape to map. What 17.3-18 always
send is never null (#277, Q5 (a), Q6 (a); sprint_representer.rb, every
recorded response): a sprint's ID, name, status and defining project, and
in full its timestamps. A sprint in planning, or a completed one, may lack
either date. Its end date is ``due_date``, as a version's and a work
package's are, from OpenProject's ``finishDate`` (#277).

The two work-package lists hold the shared ``WorkPackageItem``
(results/work_packages.py), with the sprint or the project the list
belongs to (#277, Q1 (a)). They return the first page only: their page
never has a next offset, and is ``truncated`` whenever there are more than
that page, a cut by the caller's page_size included, not only at a safety
limit (#277, Q22 (a)).

list_sprints publishes the project and the status the call listed, which
its text states (#277 area 6, decision 3: ADR 0002's Names row); the
top-level ``status`` is that filter, not a sprint's status.
"""

from datetime import date, datetime

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel
from openproject_mcp.results.work_packages import WorkPackageItem


class SprintItem(ResultModel):
    """A sprint, as a list shows it."""

    id: int = Field(description="Sprint ID: what sprint_id takes.")
    name: str = Field(description="Its name.")
    status: str = Field(
        description="in_planning, active or completed. OpenProject may add values."
    )
    project: Ref = Field(
        description="The project that defines the sprint, which can also be "
        "a program or a portfolio (one sharing its sprints with its "
        "subprojects). When the API key can't see it, its id and name are null."
    )
    start_date: date | None = Field(
        description="When it starts; null when not set (a sprint in planning "
        "or a completed one may have none)."
    )
    due_date: date | None = Field(
        description="Due date, the sprint's end date; null when not set (a "
        "sprint in planning or a completed one may have none)."
    )


class Sprint(SprintItem):
    """A sprint, as get_sprint shows it."""

    created_at: datetime = Field(description="When it was created.")
    updated_at: datetime = Field(description="When it last changed.")


class SprintList(ResultModel):
    """The sprints list_sprints found."""

    items: list[SprintItem] = Field(description="The sprints.")
    page: Page = Field(
        description="Where these sprints sit in the whole list (with status: "
        "in the sprints that have it)."
    )
    notices: list[Notice] = Field(
        description="What to know about this answer. Codes: scan_capped (op-mcp "
        "stopped checking the sprints' status at its safety limit: there may "
        "be more), scan_incomplete (OpenProject returned fewer sprints than it "
        "reported, so not every sprint was checked)."
    )
    project_id: int | None = Field(
        description="The project the call listed the sprints of (project_id); "
        "null for every project the API key can see."
    )
    status: str | None = Field(
        description="The status the call filtered the sprints by (status): "
        "in_planning, active or completed; null when it didn't filter. Not a "
        "sprint's status: each sprint gives its own."
    )


class SprintWorkPackageList(ResultModel):
    """The work packages of a sprint: the first page only."""

    sprint_id: int = Field(description="The sprint.")
    items: list[WorkPackageItem] = Field(description="The work packages.")
    page: Page = Field(
        description="How many work packages there are. Only the first page "
        "is returned (the tool takes no offset, so next_offset is always "
        "null), and truncated is true whenever there are more than this page, "
        "not only at a safety limit: a larger page_size (up to 100) returns "
        "more; past 100, narrow the filters."
    )
    notices: list[Notice] = Field(description="What to know about this answer.")


class BacklogWorkPackageList(ResultModel):
    """The work packages of a project's product backlog, in no sprint: the
    first page only."""

    project_id: int = Field(description="The project whose backlog this is.")
    items: list[WorkPackageItem] = Field(description="The work packages.")
    page: Page = Field(
        description="How many work packages there are. Only the first page "
        "is returned (the tool takes no offset, so next_offset is always "
        "null), and truncated is true whenever there are more than this page, "
        "not only at a safety limit: a larger page_size (up to 100) returns "
        "more; past 100, narrow the filters."
    )
    notices: list[Notice] = Field(description="What to know about this answer.")
