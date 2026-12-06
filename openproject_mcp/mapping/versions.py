"""Versions (``api.types.Version``) as the versions tools' results.

Besides the payload's fields, each result gets a hidden one
(``results/versions.py``) that only the Markdown reads: the defining
project's link as OpenProject sent it, an undisclosed project's included,
whose title the text prints.
"""

from typing import Any

from openproject_mcp.api.types import Collection, Version
from openproject_mcp.mapping.base import (
    date_of,
    page_of_list,
    ref_of_link,
    ref_of_resource,
    sent_link,
)
from openproject_mcp.results.versions import CreatedVersion, VersionList
from openproject_mcp.results.versions import Version as VersionResult


def _fields(version: Version) -> dict[str, Any]:
    """The fields of ``Version``. OpenProject sends "" for a version without
    a description, which is null here. It links the defining project; a
    version that embeds it instead is read from there."""
    links = version.get("_links") or {}
    embedded = version.get("_embedded") or {}
    project = ref_of_link(links.get("definingProject")) or ref_of_resource(
        embedded.get("definingProject")
    )
    return {
        "id": version["id"],
        "name": version["name"],
        "description": (version.get("description") or {}).get("raw") or None,
        "start_date": date_of(version.get("startDate")),
        "due_date": date_of(version.get("endDate")),
        "status": version["status"],
        "project": project,
        "project_link": sent_link(links, "definingProject"),
    }


def version_item(version: Version) -> VersionResult:
    """A version as list_versions shows it."""
    return VersionResult(**_fields(version))


def version_list(result: Collection[Version], project_id: int) -> VersionList:
    """The versions list_versions read for project ``project_id``: the whole
    list, which OpenProject doesn't page."""
    elements = (result.get("_embedded") or {}).get("elements") or []
    items = [version_item(version) for version in elements]
    return VersionList(
        project_id=project_id, items=items, page=page_of_list(items), notices=[]
    )


def created_version(version: Version) -> CreatedVersion:
    """The version create_version created, as OpenProject returned it."""
    return CreatedVersion(**_fields(version))
