"""The results of the project tools (tools/projects.py).

A project, and from OpenProject 17 on a program or a portfolio: /projects
lists all three, and get_project reads each (#270). What OpenProject 15-18
send of each (project_representer.rb; the recorded responses): its ID,
identifier and name, whether it is active and public, its description (raw
Markdown, "" for none), when it was created and last changed, and its
parent link, whose href is null for a top-level one and the "undisclosed"
URN for a parent the API key can't see. 17 and 18 also say what it is
(``_type``: Project, Program or Portfolio) and link a program or portfolio
parent under its own path (/api/v3/programs/N, /api/v3/portfolios/N).
OpenProject leaves the description out (with the status explanation and
the custom fields) unless the API key has view_project in the project or
add_project globally: a key whose only access to the project is a shared
work package sees it without one, which the mapping reads as null.

createdAt and updatedAt are printed from the timestamps in the form
OpenProject sends them (#277, Q2). ``ProjectList`` publishes
``show_hierarchy``, whether the call asked for the hierarchy view: the
items are the same flat list either way, each project with its parent (ADR
0002, part 5, "Structure"), and the Markdown arranges them as a tree when
it is true. The text states it, so it is a fact in both forms (ADR 0006,
Q4; #277 area 10, decision 1).
"""

from datetime import datetime

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel


class ProjectItem(ResultModel):
    """A project, program or portfolio, as list_projects shows it."""

    id: int = Field(
        description="Project ID: what the other tools take as project_id, for "
        "a program or a portfolio too."
    )
    identifier: str = Field(
        description="The project's identifier: unique, used in its URLs; "
        "get_project takes it as project_id too."
    )
    name: str = Field(description="Its name. Names are not unique.")
    kind: str = Field(
        description="What it is: project, program or portfolio. Programs and "
        "portfolios exist from OpenProject 17 on; before 17 it is always "
        "project. New kinds may be added."
    )
    active: bool = Field(description="false when the project is archived.")
    parent: Ref | None = Field(
        description="The project, program or portfolio it belongs to; null "
        "for a top-level one. When the API key can't see the parent, its id "
        "and name are null."
    )
    parent_kind: str | None = Field(
        description="What the parent is: project, program or portfolio "
        "(always project before OpenProject 17); null when there is no "
        "parent or the API key can't see it. New kinds may be added."
    )
    description: str | None = Field(
        description="Its description, as raw Markdown; null when it has none, "
        "or when the API key may not see it (OpenProject hides it from a key "
        "whose only access to the project is a shared work package)."
    )


class ProjectList(ResultModel):
    """The projects list_projects found, in one answer rather than a page:
    every one up to op-mcp's safety limit (page.truncated says when the
    limit cut the list)."""

    items: list[ProjectItem] = Field(
        description="The projects, programs and portfolios, in OpenProject's order."
    )
    page: Page = Field(description="Where these projects sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")
    show_hierarchy: bool = Field(
        description="Whether the call asked for the hierarchy view "
        "(show_hierarchy): each subproject arranged under its parent. The "
        "items are the same either way, each with its parent."
    )


class Project(ProjectItem):
    """A project, program or portfolio, as get_project shows it: a list's
    fields, whether it is public, and when it was created and last
    changed."""

    public: bool = Field(
        description="Whether the project is public: visible to every user."
    )
    created_at: datetime = Field(description="When it was created.")
    updated_at: datetime = Field(description="When it last changed.")


class CreatedProject(Project):
    """The project create_project created, as OpenProject returned it."""


class UpdatedProject(Project):
    """The project update_project changed, as OpenProject returned it."""


class DeletedProject(ResultModel):
    """The project delete_project deleted. OpenProject archives it at once
    and finishes the deletion in the background: for a while, get_project
    can still find it, archived."""

    id: int = Field(description="The deleted project's ID.")
