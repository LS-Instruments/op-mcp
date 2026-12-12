"""Versions (``api.types.Version``) as the versions tools' results."""

from collections.abc import Mapping, Sequence
from typing import Any

from openproject_mcp.api.types import Collection, Version, WorkPackage
from openproject_mcp.mapping.base import (
    date_of,
    page_of_list,
    ref_of_link,
    ref_of_resource,
)
from openproject_mcp.results.base import Ref
from openproject_mcp.results.versions import (
    CreatedVersion,
    DeletedVersion,
    UnlinkedWorkPackage,
    UpdatedVersion,
    VersionList,
)
from openproject_mcp.results.versions import Version as VersionResult


def _defining_project(
    link: Mapping[str, Any] | None, resource: Mapping[str, Any] | None
) -> Ref:
    """The defining project, from its link or its embedded resource.
    OpenProject links it; a version that embeds it instead is read from
    there, and so is the name of a linked project whose link has no title,
    as the text named it before (ADR 0002, part 6). Every version has one,
    so a version with neither has one the API key can't see: 15 and 16
    leave its link out, where 17 and later send the undisclosed URN. Both
    map to ``Ref(id=None, name=None)`` (#277, decision 1)."""
    linked = ref_of_link(link)
    embedded_ref = ref_of_resource(resource)
    if linked is None:
        return embedded_ref or Ref(id=None, name=None)
    if linked.name is None and linked.id is not None and embedded_ref is not None:
        return Ref(id=linked.id, name=embedded_ref.name)
    return linked


def _fields(version: Version) -> dict[str, Any]:
    """The fields of ``Version``. OpenProject sends "" for a version without
    a description, which is null here."""
    links = version.get("_links") or {}
    embedded = version.get("_embedded") or {}
    project = _defining_project(
        links.get("definingProject"), embedded.get("definingProject")
    )
    return {
        "id": version["id"],
        "name": version["name"],
        "description": (version.get("description") or {}).get("raw") or None,
        "start_date": date_of(version.get("startDate")),
        "due_date": date_of(version.get("endDate")),
        "status": version["status"],
        "sharing": version["sharing"],
        "project": project,
    }


def version_item(version: Version) -> VersionResult:
    """A version as list_versions and get_version show it."""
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


def unlinked_work_package(work_package: WorkPackage) -> UnlinkedWorkPackage:
    """A work package the narrower sharing took the version from, as it
    was before the change. Its project is one the API key can see, as the
    work package is; a link without one reads as hidden."""
    links = work_package.get("_links") or {}
    project = ref_of_link(links.get("project")) or Ref(id=None, name=None)
    return UnlinkedWorkPackage(
        work_package=Ref(
            id=work_package["id"], name=work_package.get("subject") or None
        ),
        project=project,
    )


def updated_version(
    version: Version,
    unlinked: Sequence[WorkPackage] = (),
    unlinked_checked: bool = True,
) -> UpdatedVersion:
    """The version update_version changed, as OpenProject returned it, with
    the work packages the change took it from."""
    return UpdatedVersion(
        **_fields(version),
        unlinked_work_packages=[unlinked_work_package(wp) for wp in unlinked],
        unlinked_checked=unlinked_checked,
    )


def deleted_version(version_id: int) -> DeletedVersion:
    """The version delete_version deleted."""
    return DeletedVersion(id=version_id)
