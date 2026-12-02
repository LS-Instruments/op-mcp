"""Project management tools."""

from typing import Annotated, Any

from pydantic import Field

from openproject_mcp.server import get_client, mcp
from openproject_mcp.services import projects as project_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    failure,
    invalid_input,
    tool_error,
)
from openproject_mcp.utils.formatting import (
    format_project_label,
    format_project_list,
    format_success,
    project_list_header,
)


@mcp.tool(output_schema=None)
async def list_projects(
    active_only: bool = True,
    show_hierarchy: bool = False,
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
) -> str:
    """List OpenProject projects, following pagination so none are missed.

    Each project is shown with its numeric ID and its identifier. Project names
    are not unique (e.g. "Tasks" vs "CS Tasks"), so check the identifier before
    using a project, or narrow the list with name_contains.

    Args:
        active_only: If True, only show active projects (default: True)
        show_hierarchy: If True, display projects in hierarchical structure (default: False)
        name_contains: Optional case-insensitive filter on name or identifier
        parent_id: Only the direct subprojects of this project

    Returns:
        Formatted list of projects. The header states the total reported by
        OpenProject and warns if the list had to be truncated.
    """
    try:
        client = get_client()

        filters = encode(
            project_queries.list_filters(active_only, name_contains, parent_id)
        )

        result = await client.get_all_projects(filters)
        projects = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", len(projects))

        if not show_hierarchy:
            return format_project_list(projects, total=total)

        return _format_project_hierarchy(projects, total=total)

    except Exception as e:
        raise tool_error(e, f"Failed to list projects: {e}") from e


def _parent_id(project: dict[str, Any]) -> int | None:
    """Return the parent project ID from a project's _links, or None."""
    href = (project.get("_links", {}).get("parent") or {}).get("href")
    if not href:
        return None
    try:
        return int(href.rstrip("/").split("/")[-1])
    except ValueError:
        return None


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
            text += f"{prefix}  Parent: project {parent_id} (not in this list)\n"
        for child in children_map.get(project.get("id"), []):
            text += format_tree(child, indent + 1)
        return text

    text = project_list_header(len(projects), total, view="hierarchical view")
    for root in root_projects:
        text += format_tree(root)

    return text


@mcp.tool(output_schema=None)
async def get_project(
    project_id: Annotated[
        int | str,
        Field(
            description="Numeric project ID, or the project's identifier "
            "(e.g. 'tasks'). The identifier is unique, unlike the name."
        ),
    ],
) -> str:
    """Get detailed information about a specific project.

    Args:
        project_id: The numeric project ID or the project identifier

    Returns:
        Detailed project information including description and settings
    """
    try:
        if isinstance(project_id, str):
            project_id = project_id.strip()
            if not project_id or "/" in project_id:
                raise invalid_input(f"invalid project ID or identifier: {project_id!r}")
            if project_id.isdigit():
                project_id = int(project_id)

        client = get_client()
        project = await client.get_project(project_id)

        text = f"✅ Project #{project.get('id')}\n\n"
        text += f"**Name**: {project.get('name', 'Unknown')}\n"
        text += f"**Identifier**: {project.get('identifier', 'N/A')}\n"
        text += f"**Status**: {'Active' if project.get('active') else 'Inactive'}\n"
        text += f"**Public**: {'Yes' if project.get('public') else 'No'}\n"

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

    except Exception as e:
        raise tool_error(e, f"Failed to get project: {e}") from e


@mcp.tool(output_schema=None)
async def create_project(
    name: Annotated[
        str, Field(description="Project name", min_length=1, max_length=255)
    ],
    identifier: Annotated[
        str,
        Field(
            description="Project identifier (lowercase, no spaces)",
            min_length=1,
            max_length=100,
        ),
    ],
    description: Annotated[str | None, Field(description="Project description")] = None,
    public: Annotated[
        bool | None, Field(description="Whether project is public")
    ] = None,
    parent_id: Annotated[
        int | None,
        Field(
            description="Create it as a subproject of this (active) project",
            gt=0,
        ),
    ] = None,
) -> str:
    """Create a new project.

    Returns:
        Success message with created project details

    Example:
        {
            "name": "New Project",
            "identifier": "new-project",
            "description": "This is a new project",
            "public": false
        }
    """
    try:
        client = get_client()

        data: dict[str, Any] = {
            "name": name,
            "identifier": identifier,
        }

        if description is not None:
            data["description"] = description
        if public is not None:
            data["public"] = public
        if parent_id is not None:
            try:
                parent = await client.get_project(parent_id)
            except Exception as e:
                raise tool_error(
                    e, f"Parent project #{parent_id} not found or inaccessible: {e}"
                ) from e
            if not parent.get("active", False):
                raise invalid_input(f"Parent project #{parent_id} is not active")
            data["parent_id"] = parent_id

        result = await client.create_project(data)

        text = format_success("Project created successfully!\n\n")
        text += f"**Name**: {result.get('name', 'N/A')}\n"
        text += f"**ID**: #{result.get('id', 'N/A')}\n"
        text += f"**Identifier**: {result.get('identifier', 'N/A')}\n"
        text += f"**Public**: {'Yes' if result.get('public') else 'No'}\n"
        text += f"**Active**: {'Yes' if result.get('active', True) else 'No'}\n"
        if parent_id is not None:
            text += (
                f"**Parent project**: {parent.get('name', 'N/A')} (ID: #{parent_id})\n"
            )

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to create project: {str(e)}") from e


@mcp.tool(output_schema=None)
async def update_project(
    project_id: Annotated[int, Field(description="Project ID to update", gt=0)],
    name: Annotated[
        str | None,
        Field(description="New project name", min_length=1, max_length=255),
    ] = None,
    identifier: Annotated[
        str | None,
        Field(description="New project identifier", min_length=1, max_length=100),
    ] = None,
    description: Annotated[
        str | None, Field(description="New project description")
    ] = None,
    public: Annotated[
        bool | None, Field(description="Whether project is public")
    ] = None,
    parent_id: Annotated[
        int | None, Field(description="New parent project ID", gt=0)
    ] = None,
) -> str:
    """Update an existing project.

    Returns:
        Success message with updated project details
    """
    try:
        client = get_client()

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
            raise invalid_input("No fields provided to update")

        result = await client.update_project(project_id, update_data)

        text = format_success(f"Project #{project_id} updated successfully!\n\n")
        text += f"**Name**: {result.get('name', 'N/A')}\n"
        text += f"**Identifier**: {result.get('identifier', 'N/A')}\n"
        text += f"**Public**: {'Yes' if result.get('public') else 'No'}\n"
        text += f"**Active**: {'Yes' if result.get('active', True) else 'No'}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to update project: {str(e)}") from e


@mcp.tool(output_schema=None)
async def delete_project(project_id: int) -> str:
    """Delete a project.

    Args:
        project_id: ID of the project to delete

    Returns:
        Success or error message
    """
    try:
        client = get_client()

        success = await client.delete_project(project_id)

        if success:
            return format_success(f"Project #{project_id} deleted successfully")
        else:
            raise failure(OPENPROJECT_ERROR, f"Failed to delete project #{project_id}")

    except Exception as e:
        raise tool_error(e, f"Failed to delete project: {str(e)}") from e
