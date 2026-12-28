"""The results of the project tools (tools/projects.py).

A project, and from OpenProject 17 on a program or a portfolio: /projects
lists all three, and get_project reads each (#270). What OpenProject 15-18
send of each (project_representer.rb; the recorded responses): its ID,
identifier and name, whether it is active and public, its description (raw
Markdown, "" for none), its status (``_links.status``, an href ending in
the status code, null when none is set) and the status's explanation
(raw Markdown, "" for none), when it was created and last changed, and its
parent link, whose href is null for a top-level one and the "undisclosed"
URN for a parent the API key can't see. 17 and 18 also say what it is
(``_type``: Project, Program or Portfolio) and link a program or portfolio
parent under its own path (/api/v3/programs/N, /api/v3/portfolios/N).
OpenProject leaves the description out (with the status, its explanation
and the custom fields) unless the API key has view_project in the project
or add_project globally: a key whose only access to the project is a shared
work package sees it without them, which the mapping reads as null.

The status codes are the same on OpenProject 15-18 (Project.status_code;
the projects schema's allowed values): on_track, at_risk, off_track,
not_started, finished and discontinued (#484). The link's title is
translated, so the code is read from the href. It is published as
``status_code``, a string (ADR 0002: a vocabulary OpenProject may extend),
not a ``Ref``, whose null ID would read as hidden; and not ``status``,
the word the text used for the active flag before #484.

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
    status_code: str | None = Field(
        description="The project's status, as set in OpenProject: on_track, "
        "at_risk, off_track, not_started, finished or discontinued "
        "(OpenProject 15-18; new values may be added). null when none is set, "
        "or when the API key may not see it (as for the description)."
    )
    status_explanation: str | None = Field(
        description="The explanation of the project's status, as raw "
        "Markdown; null when it has none, or when the API key may not see it "
        "(as for the description)."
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


class ArchivedProject(Project):
    """The project archive_project archived, as OpenProject returned it, and
    the subprojects archived with it."""

    archived_subprojects: list[Ref] = Field(
        description="The subprojects, at every level, that were active and "
        "are now archived with it, a parent before its subprojects."
    )
    notices: list[Notice] = Field(description="What to know about this answer.")


class UnarchivedProject(Project):
    """The project unarchive_project restored, as OpenProject returned it,
    and the subprojects that are still archived."""

    still_archived_subprojects: list[Ref] = Field(
        description="Its subprojects, at every level, that stay archived: "
        "OpenProject doesn't restore them with it. Restore each with "
        "unarchive_project, a parent before its subprojects."
    )
    notices: list[Notice] = Field(description="What to know about this answer.")


class DeletedProject(ResultModel):
    """The project delete_project deleted. OpenProject archives it at once
    and finishes the deletion in the background: for a while, get_project
    can still find it, archived."""

    id: int = Field(description="The deleted project's ID.")


class CopyPart(ResultModel):
    """A part of a project that copy_project can copy, as the template's copy
    form offers it on this OpenProject version."""

    part: str = Field(
        description="The part, as copy_project's copy takes it, such as "
        "work_packages or members. Which parts exist depends on the "
        "OpenProject version: phases from 16, sprints and backlog_buckets "
        "from 17. New parts may be added."
    )
    name: str = Field(
        description="Its name in OpenProject, such as 'Work packages: categories'."
    )
    copied: bool = Field(
        description="Whether it is copied: the call asked for it. A part not "
        "copied is left out of the new project; OpenProject doesn't report "
        "that, nor what it takes with it."
    )
    in_template: int | None = Field(
        description="How many of it the template holds, as OpenProject's copy "
        "form counts them before the copy; null when op-mcp can't read the "
        "count (OpenProject words it in the API key's language)."
    )


class ProjectCopy(ResultModel):
    """What copy_project did: the copy OpenProject made of a template project
    in a background job, read back once the job finished, and the parts it
    copied and left out. A copy that failed is an error, not this result."""

    template_id: int = Field(description="The project copied: the template.")
    finished: bool = Field(
        description="Whether the copy finished while op-mcp waited for it. "
        "false: OpenProject still runs it in the background, and project is "
        "null; a notice says how to check for it later."
    )
    project: Project | None = Field(
        description="The new project, read back after the copy: its parent is "
        "the one it got. null while the copy still runs."
    )
    job_id: str = Field(
        description="The ID of OpenProject's background job for the copy; its "
        "status is at /api/v3/job_statuses/ followed by this ID."
    )
    job_status: str = Field(
        description="The job's status as OpenProject last reported it: "
        "in_queue, in_process or success. New values may be added."
    )
    job_message: str | None = Field(
        description="The job's message, such as 'Created project ...'; null "
        "when it has none."
    )
    parts: list[CopyPart] = Field(
        description="Every part the template's copy form offers, copied or not."
    )
    errors: list[str] = Field(
        description="What OpenProject reported it couldn't copy, such as "
        "a work package or a category, with the reason; [] when it reported "
        "nothing. It doesn't report everything: see the notices."
    )
    notices: list[Notice] = Field(
        description="What to know about the copy: what leaving a part out "
        "takes with it, a parent other than the one asked for, how to check "
        "on a copy that still runs."
    )


class ProjectStorage(ResultModel):
    """A file storage a project uses, as list_project_storages shows it."""

    id: int = Field(
        description="ID of the link between the project and the storage, not "
        "the storage's own."
    )
    storage: Ref | None = Field(
        description="The file storage, such as a Nextcloud or OneDrive: its ID "
        "and name."
    )
    folder_mode: str = Field(
        description="How the project's folder is set up: manual (an existing "
        "folder was chosen; its permissions are managed in the storage), "
        "automatic (OpenProject creates the folder and manages its "
        "permissions) or inactive (no specific folder). New modes may be added."
    )
    folder_id: str | None = Field(
        description="The project folder's ID in the storage; not its name, "
        "which OpenProject doesn't give here. null when no folder is set, "
        "also for an automatic one OpenProject hasn't created yet."
    )


class ProjectStorageList(ResultModel):
    """The file storages of a project that list_project_storages found."""

    items: list[ProjectStorage] = Field(description="The file storages.")
    page: Page = Field(description="Where these storages sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")
