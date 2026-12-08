"""The Markdown of the project results (tools/projects.py).

The text is the one the tools wrote before they returned result models,
byte for byte (ADR 0002, part 6): ``tests/test_cov_projects.py`` and
``tests/contract/test_contract.py`` compare it with ``utils.formatting``'s
project formatters. What it doesn't say yet that the structured content
carries, the parity check lists in ``tests/parity_lists.py`` (GAPS), for the
area's parity text pull request (ADR 0006, Q7, as amended by ADR 0008).

list_projects prints the flat list, or, when the call asked for it
(``show_hierarchy``), the tree: each subproject under its parent, and a
project whose parent isn't in the list at the top level, every project once.
The flat list prints a description on one line, so a line break in it can't
start a line that reads as another project (#423), cut at 100 characters.
Project names can't hold a line break (OpenProject 15-18 squish them). A
detail prints the description as OpenProject sent it. createdAt and
updatedAt are printed from the timestamps in the form OpenProject sends them
(``sent_time``; #277, Q2).
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import one_line, sent_time, yes_no
from openproject_mcp.results.projects import (
    CreatedProject,
    DeletedProject,
    Project,
    ProjectItem,
    ProjectList,
    UpdatedProject,
)

# How many characters of a description the flat list shows.
DESCRIPTION_PREVIEW = 100


def _label(project: ProjectItem) -> str:
    """One-line project label: bold name plus ID and identifier, and the kind
    of workspace if it isn't a project (a portfolio or program, 17+)."""
    label = f"**{project.name}** ("
    if project.kind != "project":
        label += f"{project.kind}, "
    label += f"ID: {project.id}"
    if project.identifier:
        label += f", identifier: {project.identifier}"
    return label + ")"


def _status(project: ProjectItem) -> str:
    return "Active" if project.active else "Inactive"


def _header(result: ProjectList, view: str | None = None) -> str:
    """The list's first line, which never implies that a list the safety
    limit cut is complete."""
    shown, total = len(result.items), result.page.total
    suffix = f" in {view}" if view else ""
    if total is not None and total > shown:
        return (
            f"⚠️ Showing {shown} of {total} project(s){suffix} -- the list is "
            f"truncated. Narrow it with name_contains to find a specific project.\n\n"
        )
    return f"✅ Found {shown} project(s){suffix}:\n\n"


def _flat(result: ProjectList) -> str:
    text = _header(result)
    for project in result.items:
        text += f"- {_label(project)}\n"
        text += f"  Status: {_status(project)}\n"
        # Its lines joined before the cut (#423).
        preview = one_line(project.description or "")[:DESCRIPTION_PREVIEW]
        if preview:
            text += f"  Description: {preview}...\n"
        text += "\n"
    return text


def _tree(result: ProjectList) -> str:
    """The hierarchy view: each project under its parent, a project whose
    parent is not in the list (filtered out, archived, or one the API key
    can't see) at the top level, so every project appears exactly once."""
    present = {project.id for project in result.items}
    children: dict[int, list[ProjectItem]] = {}
    roots: list[ProjectItem] = []
    for project in result.items:
        parent_id = project.parent.id if project.parent else None
        if parent_id is not None and parent_id in present:
            children.setdefault(parent_id, []).append(project)
        else:
            roots.append(project)

    shown: set[int] = set()

    def branch(project: ProjectItem, indent: int = 0) -> str:
        if project.id in shown:  # guard against cycles and duplicates
            return ""
        shown.add(project.id)
        prefix = "  " * indent
        text = f"{prefix}- {_label(project)}\n"
        text += f"{prefix}  Status: {_status(project)}\n"
        parent = project.parent
        if indent == 0 and parent is not None and parent.id is not None:
            text += (
                f"{prefix}  Parent: {project.parent_kind} {parent.id} "
                "(not in this list)\n"
            )
        for child in children.get(project.id, []):
            text += branch(child, indent + 1)
        return text

    return _header(result, view="hierarchical view") + "".join(
        branch(root) for root in roots
    )


@render.register
def _(result: ProjectList) -> str:
    if not result.items:
        return "No projects found."
    return _tree(result) if result.show_hierarchy else _flat(result)


def _parent(result: Project) -> str:
    """The parent as "<name> (#id)" ("<name> (<kind> #id)" for a portfolio or
    program, 17+), or what to say instead (#178)."""
    parent = result.parent
    if parent is None:
        return f"none (top-level {result.kind})"
    if parent.id is None:
        return "a project you can't see (undisclosed)"
    kind = result.parent_kind
    number = f"#{parent.id}" if kind == "project" else f"{kind} #{parent.id}"
    return f"{parent.name or 'Unknown'} ({number})"


@render.register
def _(result: Project) -> str:
    text = f"✅ {result.kind.capitalize()} #{result.id}\n\n"
    text += f"**Name**: {result.name}\n"
    text += f"**Identifier**: {result.identifier}\n"
    text += f"**Status**: {_status(result)}\n"
    text += f"**Public**: {yes_no(result.public)}\n"
    text += f"**Parent**: {_parent(result)}\n"
    if result.description:
        text += f"\n**Description**:\n{result.description}\n"
    text += f"\n**Created**: {sent_time(result.created_at)}\n"
    text += f"**Updated**: {sent_time(result.updated_at)}\n"
    return text


@render.register
def _(result: CreatedProject) -> str:
    text = "✅ Project created successfully!\n\n"
    text += f"**Name**: {result.name}\n"
    text += f"**ID**: #{result.id}\n"
    text += f"**Identifier**: {result.identifier}\n"
    text += f"**Public**: {yes_no(result.public)}\n"
    text += f"**Active**: {yes_no(result.active)}\n"
    parent = result.parent
    if parent is not None:
        # The created project's own parent link (#277, Q27 (a)).
        text += f"**Parent project**: {parent.name or 'N/A'} (ID: #{parent.id})\n"
    return text


@render.register
def _(result: UpdatedProject) -> str:
    text = f"✅ Project #{result.id} updated successfully!\n\n"
    text += f"**Name**: {result.name}\n"
    text += f"**Identifier**: {result.identifier}\n"
    text += f"**Public**: {yes_no(result.public)}\n"
    text += f"**Active**: {yes_no(result.active)}\n"
    return text


@render.register
def _(result: DeletedProject) -> str:
    return f"✅ Project #{result.id} deleted successfully"
