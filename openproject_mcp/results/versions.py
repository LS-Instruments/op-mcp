"""The results of the versions tools (tools/versions.py).

No hidden fields: the text prints only what the payload carries. The
defining project's link, whose title the list printed until the area's
parity text pull request rewrote that line from the published reference,
was one (ADR 0004's "sent" kind; ADR 0006, Q8).
"""

from datetime import date

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel


class Version(ResultModel):
    """A version (milestone, release) of a project."""

    id: int = Field(
        description="Version ID: what the work-package tools take as version_id."
    )
    name: str = Field(description="Version name, unique within its project.")
    description: str | None = Field(
        description="Its description, as plain text; null when it has none."
    )
    start_date: date | None = Field(description="Start date; null when not set.")
    due_date: date | None = Field(
        description="Due date, the version's end date; null when not set."
    )
    status: str = Field(
        description="open (work packages can be assigned to it), locked (no "
        "new assignments) or closed (done, no new assignments)."
    )
    sharing: str = Field(
        description="Which other projects can use the version: none (only "
        "its own project), descendants (its subprojects too), hierarchy (its "
        "ancestors and subprojects), tree (every project in its project "
        "tree) or system (every project)."
    )
    project: Ref | None = Field(
        description="The project that defines the version (a shared version "
        "is listed in other projects too). When the API key can't see that "
        "project, its id and name are null (OpenProject 15 and 16 may still "
        "give them: they cache a version's answer for all users). Null only "
        "for a version without a project, which OpenProject doesn't send."
    )


class VersionList(ResultModel):
    """The versions available in a project, its own and those shared with it."""

    project_id: int = Field(description="The project whose versions these are.")
    items: list[Version] = Field(description="The versions.")
    page: Page = Field(description="Where these versions sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class CreatedVersion(Version):
    """The version create_version created, as OpenProject returned it."""


class UnlinkedWorkPackage(ResultModel):
    """A work package OpenProject took the version from, because the
    version's narrower sharing no longer reaches its project."""

    work_package: Ref = Field(
        description="The work package, named by its subject before the change."
    )
    project: Ref = Field(
        description="Its project, which the version is no longer shared with."
    )


class UpdatedVersion(Version):
    """The version update_version changed, as OpenProject stored it, with
    the work packages OpenProject took it from on its own."""

    unlinked_work_packages: list[UnlinkedWorkPackage] = Field(
        description="The work packages OpenProject removed the version from "
        "because the narrower sharing no longer reaches their projects. [] "
        "when it removed none, when the call didn't narrow the sharing (only "
        "a narrowing does this), or when op-mcp didn't check "
        "(unlinked_checked). Only work packages the API key can see are "
        "checked."
    )
    unlinked_checked: bool = Field(
        description="false when the call narrowed the sharing but the "
        "version had more than 1000 work packages, too many for op-mcp to "
        "compare: list them with list_work_packages to see which lost the "
        "version. true otherwise."
    )


class DeletedVersion(ResultModel):
    """The version delete_version deleted."""

    id: int = Field(description="ID of the deleted version.")
