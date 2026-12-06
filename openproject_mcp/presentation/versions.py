"""The Markdown of the versions results (tools/versions.py).

The text is the one the tools wrote before they returned result models,
byte for byte (ADR 0002, part 6): ``tests/test_cov_versions.py`` and
``tests/contract/test_contract.py`` compare it with ``utils.formatting``'s
``format_version_list`` and ``format_created_version``. What it doesn't say yet that the structured
content carries, the parity check lists in ``tests/parity_lists.py``
(GAPS), for the area's parity text pull request (ADR 0006, Q7 (b1)).

A list names each version's defining project by the title of the link
OpenProject sent, an undisclosed project's included, which is ADR 0004's
hidden field (``results/versions.py``).
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.results.versions import CreatedVersion, Version, VersionList


def _project_name(version: Version) -> str | None:
    """The defining project as the list names it: the link's title, else the
    reference's name; None when there is neither."""
    link = version.project_link
    if link is not None and link.title:
        return link.title
    return version.project.name if version.project is not None else None


@render.register
def _(result: VersionList) -> str:
    if not result.items:
        return f"No versions found for project #{result.project_id}."
    text = (
        f"✅ **Versions for Project #{result.project_id} ({len(result.items)}):**\n\n"
    )
    for version in result.items:
        text += f"**{version.name}** (ID: {version.id})\n"
        if version.description:
            text += f"  Description: {version.description}\n"
        if version.start_date:
            text += f"  Start: {version.start_date}\n"
        if version.due_date:
            text += f"  End: {version.due_date}\n"
        text += f"  Status: {version.status}\n"
        project = _project_name(version)
        if project:
            text += f"  Project: {project}\n"
        text += "\n"
    return text


@render.register
def _(result: CreatedVersion) -> str:
    text = "✅ Version created successfully!\n\n"
    text += f"**Name**: {result.name}\n"
    text += f"**ID**: #{result.id}\n"
    if result.description:
        text += f"**Description**: {result.description}\n"
    if result.start_date:
        text += f"**Start Date**: {result.start_date}\n"
    if result.due_date:
        text += f"**End Date**: {result.due_date}\n"
    text += f"**Status**: {result.status}\n"
    return text
