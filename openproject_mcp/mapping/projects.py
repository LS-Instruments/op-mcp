"""Projects (``api.types.Project``) as the project tools' results.

A project's kind (project, program or portfolio, OpenProject 17+) comes from
its ``_type``, or, without a known one, from the path of its self link; its
parent's kind from the path of the parent link (/api/v3/programs/N): the
link carries no type. What OpenProject 15-18 always send is required: the
ID, identifier and name, the active flag and the parent link (its href null
for a top-level project), and for a single project the public flag and both
timestamps (results/projects.py; #277, Q5 (a), Q6 (a)). An answer without
them is op-mcp's error to report.
"""

from collections.abc import Mapping
from typing import Any

from openproject_mcp.api.types import Collection, Project
from openproject_mcp.mapping.base import (
    UNDISCLOSED,
    page_of_fetch_all,
    ref_of_link,
    timestamp_of,
)
from openproject_mcp.results.projects import (
    CreatedProject,
    DeletedProject,
    ProjectItem,
    ProjectList,
    UpdatedProject,
)
from openproject_mcp.results.projects import Project as ProjectResult

# The kinds of workspace OpenProject 17+ has, each with its own _type and its
# own path (/api/v3/programs/N); /projects lists them all (#270).
_KINDS = {"Project": "project", "Program": "program", "Portfolio": "portfolio"}


def workspace_kind_of_href(href: str | None) -> str:
    """ "portfolio" or "program" for a link to one ("/api/v3/portfolios/5"),
    else "project": only the API path counts, not a server installed under
    a path such as /programs."""
    for kind in ("portfolio", "program"):
        if f"/api/v3/{kind}s/" in (href or ""):
            return kind
    return "project"


def workspace_kind(project: Mapping[str, Any]) -> str:
    """ "project", "program" or "portfolio"; always "project" before
    OpenProject 17."""
    kind = _KINDS.get(str(project.get("_type")))
    if kind:
        return kind
    self_link = (project.get("_links") or {}).get("self") or {}
    return workspace_kind_of_href(self_link.get("href"))


def _parent_kind(link: Mapping[str, Any] | None) -> str | None:
    """What a parent link points to; None for no parent (a null href) or one
    the API key can't see (the undisclosed URN)."""
    href = (link or {}).get("href")
    if not href or href == UNDISCLOSED:
        return None
    return workspace_kind_of_href(href)


def _item_fields(project: Project) -> dict[str, Any]:
    """The fields of ``ProjectItem``."""
    parent = project["_links"]["parent"]
    return {
        "id": project["id"],
        "identifier": project["identifier"],
        "name": project["name"],
        "kind": workspace_kind(project),
        "active": project["active"],
        "parent": ref_of_link(parent),
        "parent_kind": _parent_kind(parent),
        "description": (project.get("description") or {}).get("raw") or None,
    }


def _fields(project: Project) -> dict[str, Any]:
    """The fields of ``Project``."""
    return {
        **_item_fields(project),
        "public": project["public"],
        "created_at": timestamp_of(project["createdAt"]),
        "updated_at": timestamp_of(project["updatedAt"]),
    }


def project_item(project: Project) -> ProjectItem:
    """A project as list_projects shows it."""
    return ProjectItem(**_item_fields(project))


def project_list(result: Collection[Project], *, show_hierarchy: bool) -> ProjectList:
    """The projects list_projects read: every page, up to the gateway's
    safety limit (``page_of_fetch_all``), shown as a tree when
    ``show_hierarchy``."""
    elements = (result.get("_embedded") or {}).get("elements") or []
    return ProjectList(
        items=[project_item(element) for element in elements],
        page=page_of_fetch_all(result),
        notices=[],
        show_hierarchy=show_hierarchy,
    )


def project(project: Project) -> ProjectResult:
    """A project as get_project shows it."""
    return ProjectResult(**_fields(project))


def created_project(project: Project) -> CreatedProject:
    """The project create_project created, from OpenProject's answer."""
    return CreatedProject(**_fields(project))


def updated_project(project: Project) -> UpdatedProject:
    """The project update_project changed, from OpenProject's answer."""
    return UpdatedProject(**_fields(project))


def deleted_project(project_id: int) -> DeletedProject:
    """The project delete_project deleted, or that OpenProject archived and
    is still deleting in the background."""
    return DeletedProject(id=project_id)
