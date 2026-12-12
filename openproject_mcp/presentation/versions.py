"""The Markdown of the versions results (tools/versions.py).

The text carries every fact the structured content carries (ADR 0006, #277
area 1): each version's defining project by its name and ID, from the
published reference; a project the API key can't see, whose reference has
neither (``{id: null, name: null}``), as hidden; and, in a list, the notices,
the safety limit's warning and the footer, which says when the list is
whole and gives an empty page past the end its total, although
list_versions reads the whole list today and sends no notice. The
confirmation of create_version names the project as the list does.

A list prints each name and description on one line, its lines joined with
single spaces, so a line break in either can't start a line that reads as
another version (#423: OpenProject 15-18 keep line breaks in both); a
description of whitespace only gets no line there. create_version's
confirmation prints them as OpenProject sent them.
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    list_value,
    notices_block,
    one_line,
    pagination_footer,
    truncation_warning,
)
from openproject_mcp.results import Ref
from openproject_mcp.results.versions import CreatedVersion, VersionList

NOUN = "versions"
SINGULAR = "version"
# A defining project the API key can't see: its reference has no ID and no
# name, on every major (#277, decision 1).
HIDDEN_PROJECT = "hidden (a project you can't see)"


def _project(project: Ref | None, *, listed: bool = False) -> str | None:
    """The defining project: its name and ID ("Platform (ID: 7402)"), "hidden"
    for one the API key can't see, None for none; ``listed``, its name as a
    list prints it (``list_value``, #463)."""
    if project is None:
        return None
    if project.id is None and project.name is None:
        return HIDDEN_PROJECT
    name = project.name or "Unknown Project"
    if listed:
        name = list_value(name)
    return name if project.id is None else f"{name} (ID: {project.id})"


@render.register
def _(result: VersionList) -> str:
    footer = pagination_footer(result.page, NOUN, singular=SINGULAR)
    if not result.items:
        # An empty list, or an empty page of a longer one: the footer says
        # where the page is and how many versions the list holds in all.
        head = (
            f"✅ No versions for project #{result.project_id} on this page.\n"
            if footer
            else f"No versions found for project #{result.project_id}."
        )
        return head + footer + notices_block(result.notices)
    text = (
        f"✅ **Versions for Project #{result.project_id} ({len(result.items)}):**\n\n"
    )
    text += truncation_warning(result.page, NOUN)
    for version in result.items:
        text += f"**{list_value(version.name)}** (ID: {version.id})\n"
        if version.description and (description := one_line(version.description)):
            text += f"  Description: {description}\n"
        if version.start_date:
            text += f"  Start: {version.start_date}\n"
        if version.due_date:
            text += f"  End: {version.due_date}\n"
        text += f"  Status: {version.status}\n"
        project = _project(version.project, listed=True)
        if project:
            text += f"  Project: {project}\n"
        text += "\n"
    return text + footer + notices_block(result.notices)


@render.register
def _(result: CreatedVersion) -> str:
    text = "✅ Version created successfully!\n\n"
    text += f"**Name**: {result.name}\n"
    text += f"**ID**: #{result.id}\n"
    project = _project(result.project)
    if project:
        text += f"**Project**: {project}\n"
    if result.description:
        text += f"**Description**: {result.description}\n"
    if result.start_date:
        text += f"**Start Date**: {result.start_date}\n"
    if result.due_date:
        text += f"**End Date**: {result.due_date}\n"
    text += f"**Status**: {result.status}\n"
    return text
