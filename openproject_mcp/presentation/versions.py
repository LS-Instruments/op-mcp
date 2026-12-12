"""The Markdown of the versions results (tools/versions.py).

The text carries every fact the structured content carries (ADR 0006, #277
area 1): each version's defining project by its name and ID, from the
published reference; a project the API key can't see, whose reference has
neither (``{id: null, name: null}``), as hidden; and, in a list, the notices,
the safety limit's warning and the footer, which says when the list is
whole and gives an empty page past the end its total, although
list_versions reads the whole list today and sends no notice. get_version,
and the confirmations of create_version and update_version, print the same
fields as one version's detail, naming the project as the list does.

update_version's answer also lists the work packages OpenProject took the
version from after a narrower sharing, each subject and project name as a
list prints it (``list_value``), or says that it didn't check them.

A list prints each name and description on one line, its lines joined with
single spaces, so a line break in either can't start a line that reads as
another version (#423: OpenProject 15-18 keep line breaks in both); a
description of whitespace only gets no line there. A detail prints them as
OpenProject sent them.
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
from openproject_mcp.results.versions import (
    CreatedVersion,
    DeletedVersion,
    UpdatedVersion,
    Version,
    VersionList,
)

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
        text += f"  Sharing: {version.sharing}\n"
        project = _project(version.project, listed=True)
        if project:
            text += f"  Project: {project}\n"
        text += "\n"
    return text + footer + notices_block(result.notices)


def _detail(version: Version) -> str:
    """One version's fields, as get_version and the confirmations print
    them: a field that is not set gets no line."""
    text = f"**Name**: {version.name}\n"
    text += f"**ID**: #{version.id}\n"
    project = _project(version.project)
    if project:
        text += f"**Project**: {project}\n"
    if version.description:
        text += f"**Description**: {version.description}\n"
    if version.start_date:
        text += f"**Start Date**: {version.start_date}\n"
    if version.due_date:
        text += f"**End Date**: {version.due_date}\n"
    text += f"**Status**: {version.status}\n"
    text += f"**Sharing**: {version.sharing}\n"
    return text


@render.register
def _(result: Version) -> str:
    return f"✅ **Version #{result.id}**\n\n" + _detail(result)


@render.register
def _(result: CreatedVersion) -> str:
    return "✅ Version created successfully!\n\n" + _detail(result)


# The service's limit (services/versions.py, MAX_CHECKED).
UNCHECKED = (
    "\n⚠️ The sharing was narrowed, but the version has more than 1000 work "
    "packages, too many to check which ones OpenProject removed it from: "
    "list them with list_work_packages (version_ids=[{id}]).\n"
)


def _unlinked(version: UpdatedVersion) -> str:
    """The work packages the narrower sharing took the version from, each
    subject and project name as a list prints it (``list_value``: on one
    line, #423; quoted when it could read as list syntax, #463); nothing
    when there are none."""
    if not version.unlinked_work_packages:
        return ""
    count = len(version.unlinked_work_packages)
    noun = "work package" if count == 1 else "work packages"
    text = (
        f"\n⚠️ OpenProject removed this version from {count} {noun} in "
        "projects its new sharing doesn't reach:\n"
    )
    for unlinked in version.unlinked_work_packages:
        subject = list_value(unlinked.work_package.name or "")
        subject = f" {subject}" if subject else ""
        project = _project(unlinked.project, listed=True)
        text += f"  - #{unlinked.work_package.id}{subject} (Project: {project})\n"
    return text


@render.register
def _(result: UpdatedVersion) -> str:
    text = f"✅ Version #{result.id} updated successfully!\n\n" + _detail(result)
    text += _unlinked(result)
    if not result.unlinked_checked:
        text += UNCHECKED.format(id=result.id)
    return text


@render.register
def _(result: DeletedVersion) -> str:
    return f"✅ Version #{result.id} has been permanently deleted."
