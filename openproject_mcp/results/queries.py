"""The results of the saved-query tools (tools/queries.py, #54).

A saved query is what OpenProject's web interface calls a view: filters, an
order and a grouping someone saved under a name. ``SavedQuery`` publishes what
tells two of the same name apart; its filters are in OpenProject's own words,
in the language of the API key's user. ``QueryRun`` lists the work packages it
finds as every list does (``WorkPackageItem``).

The sums are those op-mcp can state plainly: work, remaining work and story
points. OpenProject counts costs the API key may not see as zero, so they are
left out. No hidden fields.
"""

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel
from openproject_mcp.results.work_packages import WorkPackageItem


class QueryFilter(ResultModel):
    """A condition of a saved query, in OpenProject's words."""

    name: str = Field(description="What it filters on, such as 'Status'.")
    operator: str = Field(description="How it compares, such as 'is (OR)'.")
    values: list[str] = Field(
        description="What it compares with, by name; [] when the operator "
        "needs nothing, such as 'open'."
    )


class SavedQuery(ResultModel):
    """A saved query: whose it is, where it is and what it selects."""

    id: int = Field(description="Query ID: what run_query takes as query_id.")
    name: str = Field(description="Its name. Several can have the same one.")
    project: Ref | None = Field(
        description="The project it is saved in; null for one saved outside any "
        "project, which covers every project."
    )
    public: bool = Field(
        description="true when everyone who can see its project can use it; "
        "false when only its owner can."
    )
    owner: Ref | None = Field(
        description="Who saved it; null when OpenProject doesn't say."
    )
    group_by: str | None = Field(
        description="What its work packages are grouped by, such as 'Assignee'; "
        "null when they aren't."
    )
    filters: list[QueryFilter] = Field(
        description="Its conditions, which all must hold; [] when it selects "
        "every work package, open and closed."
    )


class SavedQueryItem(SavedQuery):
    """A saved query, as list_queries shows it."""

    kind: str | None = Field(
        description="How OpenProject shows it: table, gantt, team_planner, "
        "calendar, or another kind OpenProject adds; null when op-mcp couldn't "
        "tell."
    )


class SavedQueryList(ResultModel):
    """The saved queries the API key can see."""

    project_id: int | None = Field(
        description="The project the call listed (project_id); null for all."
    )
    items: list[SavedQueryItem] = Field(description="The saved queries.")
    page: Page = Field(description="Where these queries sit in the whole list.")
    notices: list[Notice] = Field(
        description="What to know about this answer. Codes: unsaved_left_out "
        "(queries that aren't saved views, such as a board's columns, aren't "
        "listed)."
    )


class QuerySums(ResultModel):
    """Sums over all the work packages of a saved query, or of a group."""

    estimated_hours: float | None = Field(
        description="Work (estimated time), in hours; null when none has any."
    )
    remaining_hours: float | None = Field(
        description="Remaining work, in hours; null when none has any."
    )
    story_points: int | None = Field(
        description="Story points; null when none has any, or the project "
        "doesn't use them."
    )


class QueryGroup(ResultModel):
    """A group of the work packages a saved query finds."""

    value: Ref | list[Ref] | bool | str | None = Field(
        description="What they have in common: a reference, such as the "
        "assignee; a list of them for a field that takes several, such as "
        "target versions; true or false for a yes/no field; text for "
        "anything else, such as '50%'; null for those without a value."
    )
    count: int = Field(description="Number of work packages in it, on all pages.")
    sums: QuerySums | None = Field(
        description="Its sums; null when the query doesn't show sums."
    )


class QueryRun(ResultModel):
    """The work packages a saved query finds."""

    query: SavedQuery = Field(description="The query, as it ran.")
    groups: list[QueryGroup] = Field(
        description="Its groups over all pages; [] when it isn't grouped."
    )
    sums: QuerySums | None = Field(
        description="The sums over all pages; null when the query doesn't show sums."
    )
    items: list[WorkPackageItem] = Field(description="The work packages.")
    page: Page = Field(description="Where these work packages sit in the whole list.")
    notices: list[Notice] = Field(
        description="What to know about this answer. Codes: manual_order_cut "
        "(OpenProject gives only the start of a long query in manual order), "
        "groups_cut (only the first groups are listed)."
    )
