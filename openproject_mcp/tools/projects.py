"""Project management tools."""

import json
from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import Field

from openproject_mcp.api.errors import AuthError, NotFound
from openproject_mcp.arguments import InvalidArgument, nothing_to_update
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import id_of_href
from openproject_mcp.params import ADDITIVE, DESTRUCTIVE, READ_ONLY
from openproject_mcp.registry import Area
from openproject_mcp.services import projects as project_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    failure,
    require_created,
    require_updated,
    tool_error,
)
from openproject_mcp.utils.formatting import (
    format_project_label,
    format_project_list,
    format_success,
    project_list_header,
    workspace_kind,
    workspace_kind_of_href,
    yes_no,
)

AREA = Area("projects", "Projects")


@AREA.tool(annotations=READ_ONLY)
async def list_projects(
    active_only: Annotated[
        bool,
        Field(
            description="Only active projects (true, the default); false also "
            "lists archived ones"
        ),
    ] = True,
    show_hierarchy: Annotated[
        bool,
        Field(
            description="Indent subprojects under their parent. A project whose "
            "parent is not in the list is shown at the top level"
        ),
    ] = False,
    name_contains: Annotated[
        str | None,
        Field(
            description="Only projects whose name or identifier contains this "
            "text (case-insensitive). Use it to resolve a project by name."
        ),
    ] = None,
    parent_id: Annotated[
        int | None,
        Field(gt=0, description="Only the direct subprojects of this project (ID)"),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> str:
    """List the projects visible to the API key, all of them (not a page).

    Each project is shown with its numeric ID and its identifier. On
    OpenProject 17+ the list also has the portfolios and programs, marked as
    such. Project names are not unique (e.g. "Tasks" vs "Team Tasks"), so check the identifier
    before using a project, or narrow the list with name_contains. The filters
    combine (AND). The header gives the total reported by OpenProject and warns
    if the list was cut at the safety limit.
    """
    filters = encode(
        project_queries.list_filters(active_only, name_contains, parent_id)
    )

    result = await client.get_all_projects(filters)
    projects = result.get("_embedded", {}).get("elements", [])
    total = result.get("total", len(projects))

    if not show_hierarchy:
        return format_project_list(projects, total=total)

    return _format_project_hierarchy(projects, total=total)


def _is_about_the_parent(exc: NotFound | AuthError) -> bool:
    """Whether a failed parent lookup is about the parent: OpenProject has no
    such project this key can see (404, which OpenProject 15-18 send for a
    missing or hidden project, and to a non-admin for an archived one), or
    refused it as a missing permission (403 MissingPermission: 15-18 don't
    send it for GET /projects/{id}, but #409 decided it names the parent
    should one come). A 401, a 407 or another 403 is about the key, the
    proxy or the token instead (#409)."""
    return isinstance(exc, NotFound) or (
        exc.status == 403 and exc.has("MissingPermission")
    )


def _parent_id(project: Mapping[str, Any]) -> int | None:
    """Return the parent project ID from a project's _links, or None."""
    return id_of_href((project.get("_links", {}).get("parent") or {}).get("href"))


def _parent_label(project: Mapping[str, Any]) -> str:
    """The parent as "<name> (#id)" ("<name> (<kind> #id)" for a portfolio or
    program, 17+), or what to say instead (#178).

    The parent link has no href for a top-level project; for a parent the
    API key can't see, OpenProject (15-17; 18 not checked) sends an "undisclosed" URN.
    """
    link = project.get("_links", {}).get("parent") or {}
    href = link.get("href")
    if not href:
        return f"none (top-level {workspace_kind(project)})"
    parent_id = _parent_id(project)
    if parent_id is None:
        return "a project you can't see (undisclosed)"
    kind = workspace_kind_of_href(href)
    number = f"#{parent_id}" if kind == "project" else f"{kind} #{parent_id}"
    return f"{link.get('title') or 'Unknown'} ({number})"


def _format_project_hierarchy(projects: list[Any], total: int | None = None) -> str:
    """Format projects in hierarchical structure.

    A project whose parent is not in the result set (filtered out, inactive, or
    not visible) is shown as a root, so every project appears exactly once.

    Args:
        projects: List of project dictionaries
        total: Size of the whole collection as reported by the API

    Returns:
        Formatted hierarchical string
    """
    if not projects:
        return "No projects found."

    ids_present = {p.get("id") for p in projects}
    children_map: dict[Any, list[dict[str, Any]]] = {}
    root_projects = []

    for project in projects:
        parent_id = _parent_id(project)
        if parent_id is not None and parent_id in ids_present:
            children_map.setdefault(parent_id, []).append(project)
        else:
            root_projects.append(project)

    shown: set[Any] = set()

    def format_tree(project: dict[str, Any], indent: int = 0) -> str:
        if project.get("id") in shown:  # guard against cycles
            return ""
        shown.add(project.get("id"))
        prefix = "  " * indent
        text = f"{prefix}- {format_project_label(project)}\n"
        text += (
            f"{prefix}  Status: {'Active' if project.get('active') else 'Inactive'}\n"
        )
        parent_id = _parent_id(project)
        if indent == 0 and parent_id is not None:
            kind = workspace_kind_of_href(project["_links"]["parent"]["href"])
            text += f"{prefix}  Parent: {kind} {parent_id} (not in this list)\n"
        for child in children_map.get(project.get("id"), []):
            text += format_tree(child, indent + 1)
        return text

    text = project_list_header(len(projects), total, view="hierarchical view")
    for root in root_projects:
        text += format_tree(root)

    return text


def _not_a_project(value: str) -> str:
    """Why ``value`` names no project, and what to pass instead."""
    return (
        f"invalid project ID or identifier: {value!r}; pass a project's numeric "
        "ID or its identifier, such as 'tasks' (see list_projects)"
    )


@AREA.tool(annotations=READ_ONLY)
async def get_project(
    project_id: Annotated[
        int | str,
        Field(
            description="Numeric project ID, or the project's identifier "
            "(e.g. 'tasks'). The identifier is unique, unlike the name."
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> str:
    """Get a project: ID, name, identifier, active, public, its parent project
    (or that it is top-level), description, and when it was created and last
    updated. On OpenProject 17+ it may be a portfolio or program; the
    heading says so."""
    if isinstance(project_id, str):
        project_id = project_id.strip()
        if not project_id or "/" in project_id:
            raise InvalidArgument(_not_a_project(project_id))
        try:
            project_id.encode()
        except UnicodeEncodeError:
            # A lone surrogate can't go into the URL (#275).
            raise InvalidArgument(_not_a_project(project_id)) from None
        # isdigit() alone is true for '²', which int() refuses (#275).
        digits = project_id
        if digits.isascii() and digits.isdigit():
            try:
                project_id = int(digits)
            except ValueError:  # over sys.int_max_str_digits: int() raises
                raise InvalidArgument(
                    f"invalid project ID: {digits[:20]}... has {len(digits)} "
                    "digits; pass a project's ID or identifier (see list_projects)"
                ) from None

    project = await client.get_project(project_id)

    kind = workspace_kind(project).capitalize()
    text = f"✅ {kind} #{project.get('id')}\n\n"
    text += f"**Name**: {project.get('name', 'Unknown')}\n"
    text += f"**Identifier**: {project.get('identifier', 'N/A')}\n"
    text += f"**Status**: {'Active' if project.get('active') else 'Inactive'}\n"
    text += f"**Public**: {yes_no(project.get('public'))}\n"
    text += f"**Parent**: {_parent_label(project)}\n"

    if project.get("description"):
        desc = project["description"]
        desc_text = desc.get("raw", "") if isinstance(desc, dict) else str(desc)
        if desc_text:
            text += f"\n**Description**:\n{desc_text}\n"

    if project.get("createdAt"):
        text += f"\n**Created**: {project['createdAt']}\n"
    if project.get("updatedAt"):
        text += f"**Updated**: {project['updatedAt']}\n"

    return text


@AREA.tool(annotations=ADDITIVE)
async def create_project(
    name: Annotated[
        str,
        Field(
            description="Project name (need not be unique)",
            min_length=1,
            max_length=255,
        ),
    ],
    identifier: Annotated[
        str,
        Field(
            description="Unique identifier used in URLs: lowercase letters, "
            "digits, '-' and '_', starting with a letter (e.g. 'new-project')",
            min_length=1,
            max_length=100,
        ),
    ],
    description: Annotated[
        str | None,
        Field(description="Project description (Markdown). Omit for none."),
    ] = None,
    public: Annotated[
        bool | None,
        Field(
            description="Whether the project is public (visible to every user). "
            "Omit for OpenProject's default."
        ),
    ] = None,
    parent_id: Annotated[
        int | None,
        Field(
            description="Create it as a subproject of this (active) project (ID). "
            "Omit for a top-level project.",
            gt=0,
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> str:
    """Create a project, optionally as a subproject of another.

    Example:
        {"name": "New Project", "identifier": "new-project", "public": false}
    """
    data: dict[str, Any] = {
        "name": name,
        "identifier": identifier,
    }

    if description is not None:
        data["description"] = description
    if public is not None:
        data["public"] = public
    if parent_id is not None:
        # Checked first, so a missing or archived parent is named as such
        # rather than as a failed create. Only an answer about the parent
        # itself is named as a parent failure: a 404, or a 403
        # MissingPermission (_is_about_the_parent). Any other failure says
        # nothing about the parent and reaches the registration as "Failed to
        # create project", with its own category and hint: a rejected key
        # (401), a proxy login (407), a token scope or other 403, no
        # connection, a server error, an answer that isn't JSON.
        try:
            parent = await client.get_project(parent_id)
        except (NotFound, AuthError) as e:
            if not _is_about_the_parent(e):
                raise
            raise tool_error(
                e, f"Parent project #{parent_id} not found or inaccessible: {e}"
            ) from e
        if not parent.get("active", False):
            raise InvalidArgument(
                f"parent project #{parent_id} is not active (it is archived); "
                "pass an active project as parent_id (see list_projects)"
            )
        data["parent_id"] = parent_id

    result = await client.create_project(data)
    created_id = require_created(
        result,
        f"created the project {json.dumps(identifier)}",
        f"Check it with get_project (project_id={json.dumps(identifier)})",
    )

    text = format_success("Project created successfully!\n\n")
    text += f"**Name**: {result.get('name', 'N/A')}\n"
    text += f"**ID**: #{created_id}\n"
    text += f"**Identifier**: {result.get('identifier', 'N/A')}\n"
    text += f"**Public**: {yes_no(result.get('public'))}\n"
    text += f"**Active**: {yes_no(result.get('active', True))}\n"
    if parent_id is not None:
        text += f"**Parent project**: {parent.get('name', 'N/A')} (ID: #{parent_id})\n"

    return text


@AREA.tool(annotations=None)
async def update_project(
    project_id: Annotated[int, Field(description="ID of the project to update", gt=0)],
    name: Annotated[
        str | None,
        Field(description="New project name", min_length=1, max_length=255),
    ] = None,
    identifier: Annotated[
        str | None,
        Field(
            description="New identifier (same rules as in create_project). "
            "Changing it changes the project's URLs.",
            min_length=1,
            max_length=100,
        ),
    ] = None,
    description: Annotated[
        str | None,
        Field(description="New description (Markdown); replaces the current one"),
    ] = None,
    public: Annotated[
        bool | None,
        Field(description="Whether the project is public (visible to every user)"),
    ] = None,
    parent_id: Annotated[
        int | None,
        Field(description="Move it under this parent project (ID)", gt=0),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> str:
    """Update a project. Omitted parameters stay unchanged; at least one is
    needed."""
    update_data: dict[str, Any] = {}

    if name is not None:
        update_data["name"] = name
    if identifier is not None:
        update_data["identifier"] = identifier
    if description is not None:
        update_data["description"] = description
    if public is not None:
        update_data["public"] = public
    if parent_id is not None:
        update_data["parent_id"] = parent_id

    if not update_data:
        raise nothing_to_update(
            "name", "identifier", "description", "public", "parent_id"
        )

    result = await client.update_project(project_id, update_data)
    # An answer with no project: the change may be made all the same (#431).
    require_updated(
        result,
        f"updated project #{project_id}",
        f"Check it with get_project (project_id={project_id})",
    )

    text = format_success(f"Project #{project_id} updated successfully!\n\n")
    text += f"**Name**: {result.get('name', 'N/A')}\n"
    text += f"**Identifier**: {result.get('identifier', 'N/A')}\n"
    text += f"**Public**: {yes_no(result.get('public'))}\n"
    text += f"**Active**: {yes_no(result.get('active', True))}\n"

    return text


@AREA.tool(annotations=DESTRUCTIVE)
async def delete_project(
    project_id: Annotated[int, Field(gt=0, description="ID of the project to delete")],
    client: OpenProjectClient = CLIENT,
) -> str:
    """Delete a project permanently, with its work packages and subprojects.

    This cannot be undone. OpenProject may finish the deletion in the
    background.
    """
    success = await client.delete_project(project_id)

    if success:
        return format_success(f"Project #{project_id} deleted successfully")
    raise failure(OPENPROJECT_ERROR, f"Failed to delete project #{project_id}")
