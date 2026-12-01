"""Project management tools."""

import json
from typing import Annotated, Optional, Union
from src.server import mcp, get_client
from pydantic import Field
from src.utils.inputs import CoercibleModel
from src.utils.formatting import format_success, format_error
from src.utils.formatting import (
    format_project_list,
    format_project_label,
    project_list_header,
)


@mcp.tool
async def list_projects(
    active_only: bool = True,
    show_hierarchy: bool = False,
    name_contains: Annotated[
        Optional[str],
        Field(
            description="Only projects whose name or identifier contains this "
            "text (case-insensitive). Use it to resolve a project by name."
        ),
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

    Returns:
        Formatted list of projects. The header states the total reported by
        OpenProject and warns if the list had to be truncated.
    """
    try:
        client = get_client()

        filters_list = []
        if active_only:
            filters_list.append({"active": {"operator": "=", "values": ["t"]}})
        if name_contains and name_contains.strip():
            filters_list.append(
                {
                    "name_and_identifier": {
                        "operator": "~",
                        "values": [name_contains.strip()],
                    }
                }
            )
        filters = json.dumps(filters_list) if filters_list else None

        result = await client.get_all_projects(filters)
        projects = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", len(projects))

        if not show_hierarchy:
            return format_project_list(projects, total=total)

        return _format_project_hierarchy(projects, total=total)

    except Exception as e:
        return f"❌ Failed to list projects: {str(e)}"


def _parent_id(project: dict) -> Optional[int]:
    """Return the parent project ID from a project's _links, or None."""
    href = (project.get("_links", {}).get("parent") or {}).get("href")
    if not href:
        return None
    try:
        return int(href.rstrip("/").split("/")[-1])
    except ValueError:
        return None


def _format_project_hierarchy(projects: list, total: Optional[int] = None) -> str:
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
    children_map: dict = {}
    root_projects = []

    for project in projects:
        parent_id = _parent_id(project)
        if parent_id is not None and parent_id in ids_present:
            children_map.setdefault(parent_id, []).append(project)
        else:
            root_projects.append(project)

    shown: set = set()

    def format_tree(project, indent=0):
        if project.get("id") in shown:  # guard against cycles
            return ""
        shown.add(project.get("id"))
        prefix = "  " * indent
        text = f"{prefix}- {format_project_label(project)}\n"
        text += f"{prefix}  Status: {'Active' if project.get('active') else 'Inactive'}\n"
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


@mcp.tool
async def get_project(
    project_id: Annotated[
        Union[int, str],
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
                return "❌ Failed to get project: invalid project ID or identifier"
            if project_id.isdigit():
                project_id = int(project_id)

        client = get_client()
        project = await client.get_project(project_id)

        text = f"✅ Project #{project.get('id')}\n\n"
        text += f"**Name**: {project.get('name', 'Unknown')}\n"
        text += f"**Identifier**: {project.get('identifier', 'N/A')}\n"
        text += f"**Status**: {'Active' if project.get('active') else 'Inactive'}\n"
        text += f"**Public**: {'Yes' if project.get('public') else 'No'}\n"

        if project.get('description'):
            desc = project['description']
            if isinstance(desc, dict):
                desc_text = desc.get('raw', '')
            else:
                desc_text = str(desc)
            if desc_text:
                text += f"\n**Description**:\n{desc_text}\n"

        if project.get('createdAt'):
            text += f"\n**Created**: {project['createdAt']}\n"
        if project.get('updatedAt'):
            text += f"**Updated**: {project['updatedAt']}\n"

        return text

    except Exception as e:
        return f"❌ Failed to get project: {str(e)}"


class CreateProjectInput(CoercibleModel):
    """Input model for creating projects."""
    name: str = Field(..., description="Project name", min_length=1, max_length=255)
    identifier: str = Field(..., description="Project identifier (lowercase, no spaces)", min_length=1, max_length=100)
    description: Optional[str] = Field(None, description="Project description")
    public: Optional[bool] = Field(None, description="Whether project is public")
    status: Optional[str] = Field(None, description="Project status")
    parent_id: Optional[int] = Field(None, description="Parent project ID for sub-projects", gt=0)


class AddSubprojectInput(CoercibleModel):
    """Input model for adding subprojects."""
    parent_id: int = Field(..., description="Parent project ID", gt=0)
    name: str = Field(..., description="Subproject name", min_length=1, max_length=255)
    identifier: str = Field(..., description="Subproject identifier (lowercase, no spaces)", min_length=1, max_length=100)
    description: Optional[str] = Field(None, description="Subproject description")
    public: Optional[bool] = Field(None, description="Whether subproject is public")


class UpdateProjectInput(CoercibleModel):
    """Input model for updating projects."""
    project_id: int = Field(..., description="Project ID to update", gt=0)
    name: Optional[str] = Field(None, description="New project name", min_length=1, max_length=255)
    identifier: Optional[str] = Field(None, description="New project identifier", min_length=1, max_length=100)
    description: Optional[str] = Field(None, description="New project description")
    public: Optional[bool] = Field(None, description="Whether project is public")
    status: Optional[str] = Field(None, description="New project status")
    parent_id: Optional[int] = Field(None, description="New parent project ID", gt=0)


@mcp.tool
async def create_project(input: CreateProjectInput) -> str:
    """Create a new project.

    Args:
        input: Project data including name, identifier, and optional fields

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

        data = {
            "name": input.name,
            "identifier": input.identifier,
        }

        if input.description is not None:
            data["description"] = input.description
        if input.public is not None:
            data["public"] = input.public
        if input.status is not None:
            data["status"] = input.status
        if input.parent_id is not None:
            data["parent_id"] = input.parent_id

        result = await client.create_project(data)

        text = format_success("Project created successfully!\n\n")
        text += f"**Name**: {result.get('name', 'N/A')}\n"
        text += f"**ID**: #{result.get('id', 'N/A')}\n"
        text += f"**Identifier**: {result.get('identifier', 'N/A')}\n"
        text += f"**Public**: {'Yes' if result.get('public') else 'No'}\n"
        text += f"**Status**: {result.get('status', 'N/A')}\n"

        return text

    except Exception as e:
        return format_error(f"Failed to create project: {str(e)}")


@mcp.tool
async def add_subproject(input: AddSubprojectInput) -> str:
    """Add a subproject to an existing project.

    This is a convenient wrapper around create_project that makes it easier to create
    subprojects with proper parent-child relationships.

    Args:
        input: Subproject data including parent_id, name, identifier, and optional fields

    Returns:
        Success message with created subproject and parent project details

    Example:
        {
            "parent_id": 1,
            "name": "Frontend Development",
            "identifier": "frontend-dev",
            "description": "Frontend subproject",
            "public": false
        }
    """
    try:
        client = get_client()

        # Validate parent project exists and is active
        try:
            parent_project = await client.get_project(input.parent_id)
            if not parent_project.get('active', False):
                return format_error(f"Parent project #{input.parent_id} is not active")
        except Exception as e:
            return format_error(f"Parent project #{input.parent_id} not found or inaccessible: {str(e)}")

        # Create subproject with parent_id
        data = {
            "name": input.name,
            "identifier": input.identifier,
            "parent_id": input.parent_id,
        }

        if input.description is not None:
            data["description"] = input.description
        if input.public is not None:
            data["public"] = input.public

        result = await client.create_project(data)

        # Format output with both subproject and parent info
        text = format_success("Subproject created successfully!\n\n")
        text += f"**Subproject Name**: {result.get('name', 'N/A')}\n"
        text += f"**Subproject ID**: #{result.get('id', 'N/A')}\n"
        text += f"**Identifier**: {result.get('identifier', 'N/A')}\n"
        text += f"**Public**: {'Yes' if result.get('public') else 'No'}\n"
        text += f"\n**Parent Project**: {parent_project.get('name', 'N/A')} (ID: #{input.parent_id})\n"

        return text

    except Exception as e:
        return format_error(f"Failed to create subproject: {str(e)}")


@mcp.tool
async def get_subprojects(parent_id: int) -> str:
    """Get direct subprojects of a parent project.

    Args:
        parent_id: The parent project ID

    Returns:
        Formatted list of direct child projects (subprojects)

    Example:
        parent_id: 1
    """
    try:
        client = get_client()

        # Validate parent project exists
        try:
            parent_project = await client.get_project(parent_id)
        except Exception as e:
            return format_error(f"Parent project #{parent_id} not found: {str(e)}")

        # Get subprojects
        result = await client.get_subprojects(parent_id)
        subprojects = result.get("_embedded", {}).get("elements", [])

        if not subprojects:
            text = format_success(f"No subprojects found for project: {parent_project.get('name', 'Unknown')} (ID: #{parent_id})")
            return text

        text = format_success(f"Subprojects of: {parent_project.get('name', 'Unknown')} (ID: #{parent_id})\n\n")
        text += f"Found {len(subprojects)} subproject(s):\n\n"

        for idx, proj in enumerate(subprojects, 1):
            text += f"{idx}. **{proj.get('name', 'Unknown')}**\n"
            text += f"   - ID: #{proj.get('id', 'N/A')}\n"
            text += f"   - Identifier: {proj.get('identifier', 'N/A')}\n"
            text += f"   - Status: {'Active' if proj.get('active') else 'Inactive'}\n"
            text += f"   - Public: {'Yes' if proj.get('public') else 'No'}\n"
            text += "\n"

        return text

    except Exception as e:
        return format_error(f"Failed to get subprojects: {str(e)}")


@mcp.tool
async def update_project(input: UpdateProjectInput) -> str:
    """Update an existing project.

    Args:
        input: Project update data including project_id and fields to update

    Returns:
        Success message with updated project details
    """
    try:
        client = get_client()

        update_data = {}

        if input.name is not None:
            update_data["name"] = input.name
        if input.identifier is not None:
            update_data["identifier"] = input.identifier
        if input.description is not None:
            update_data["description"] = input.description
        if input.public is not None:
            update_data["public"] = input.public
        if input.status is not None:
            update_data["status"] = input.status
        if input.parent_id is not None:
            update_data["parent_id"] = input.parent_id

        if not update_data:
            return format_error("No fields provided to update")

        result = await client.update_project(input.project_id, update_data)

        text = format_success(f"Project #{input.project_id} updated successfully!\n\n")
        text += f"**Name**: {result.get('name', 'N/A')}\n"
        text += f"**Identifier**: {result.get('identifier', 'N/A')}\n"
        text += f"**Public**: {'Yes' if result.get('public') else 'No'}\n"
        text += f"**Status**: {result.get('status', 'N/A')}\n"

        return text

    except Exception as e:
        return format_error(f"Failed to update project: {str(e)}")


@mcp.tool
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
            return format_error(f"Failed to delete project #{project_id}")

    except Exception as e:
        return format_error(f"Failed to delete project: {str(e)}")
