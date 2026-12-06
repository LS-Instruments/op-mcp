"""The results of the versions tools (tools/versions.py).

The hidden field (``Field(exclude=True)``) holds what OpenProject sent, in
the form the Markdown prints it, whose fact the payload carries in its own
form: the defining project's link, whose title list_versions prints, an
undisclosed project's included (ADR 0004's "sent" kind). It is never in the
payload or the schema. It keeps the text the one the tools wrote before
they returned result models, byte for byte (ADR 0002, part 6), until the
area's parity text pull request rewrites that line (ADR 0006, Q7 and Q8).
"""

from datetime import date

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel, SentLink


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
    project: Ref | None = Field(
        description="The project that defines the version (a shared version "
        "is listed in other projects too). When the API key can't see that "
        "project, its id and name are null (OpenProject 15 and 16 may still "
        "give them: they cache a version's answer for all users). Null only "
        "for a version without a project, which OpenProject doesn't send."
    )
    project_link: SentLink | None = Field(
        exclude=True,
        description="The definingProject link as sent; null without one. Not sent.",
    )


class VersionList(ResultModel):
    """The versions available in a project, its own and those shared with it."""

    project_id: int = Field(description="The project whose versions these are.")
    items: list[Version] = Field(description="The versions.")
    page: Page = Field(description="Where these versions sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class CreatedVersion(Version):
    """The version create_version created, as OpenProject returned it."""
