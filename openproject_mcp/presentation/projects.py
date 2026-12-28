"""The Markdown of the project results (tools/projects.py).

The text carries every fact the structured content carries (ADR 0006, #277
area 10):

- each project's kind as the published value, "project" included, in the
  list ("**Website** (ID: 3, identifier: website, kind: project)") and in
  get_project and both write confirmations ("**Kind**: program");
- the parent by name, ID and kind ("Launch (ID: 2, kind: program)"), in
  both views of the list, in get_project and in both write confirmations;
  a parent the API key can't see, whose reference has neither ID nor name,
  as hidden ("hidden (a project you can't see)", as versions word a hidden
  project), so that the project doesn't read as a top-level one. A
  top-level project gets no parent line in the list, and "none (top-level
  project)" elsewhere;
- the description, in both views of the list, cut at 100 characters with
  "..." only when it was cut, and whole in get_project and both write
  confirmations; and when the project was created and last changed, in the
  confirmations too;
- the project's status as its code ("Project status: at_risk") and its
  explanation, cut like the description in the list and whole elsewhere
  (#484). A list leaves out a status or an explanation that isn't set; the
  detail and the confirmations say "not set" for no status. The active flag
  is "Active: Yes" (it was "Status: Active" before #484), so that "status"
  means one thing;
- whether the call asked for the hierarchy view (``show_hierarchy``): the
  list is then a tree, under a heading that says so;
- in the list, the notices, the safety limit's warning and the footer,
  which says when the list is whole ("Showing 1-3 of 3 projects total: the
  whole list"; "1 project" for one, #418) and gives an empty page past the
  end its total, although list_projects reads the whole list and sends no
  notice today.

The tree puts each subproject under its parent, and a project whose parent
isn't in the list at the top level, every project once; there, a parent
with an ID is marked "(not in this list)". A project on a cycle of parent
links, which no top-level project reaches, goes at the top level too,
without the mark. A subproject's parent line names the parent the tree
puts it under, from the subproject's own reference. A list prints a
description on one line, so a line break in it can't start a line that
reads as another project (#423). Project names can't hold a line break
(OpenProject 15-18 squish them). A detail and a confirmation print the
description as OpenProject sent it. createdAt and updatedAt are printed
from the timestamps in the form OpenProject sends them (``sent_time``;
#277, Q2).
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    list_value,
    notices_block,
    one_line,
    pagination_footer,
    sent_time,
    truncation_warning,
    yes_no,
)
from openproject_mcp.results import Ref
from openproject_mcp.results.projects import (
    ArchivedProject,
    CopyPart,
    CreatedProject,
    DeletedProject,
    Project,
    ProjectCopy,
    ProjectItem,
    ProjectList,
    ProjectStorageList,
    UnarchivedProject,
    UpdatedProject,
)

NOUN = "projects"
SINGULAR = "project"
# How many characters of a description a list shows.
DESCRIPTION_PREVIEW = 100
# A parent the API key can't see: a reference without ID or name (the
# undisclosed URN), worded as versions word a hidden project.
HIDDEN_PARENT = "hidden (a project you can't see)"
NARROW = "Narrow it with name_contains to find a specific project."


def _label(project: ProjectItem) -> str:
    """One-line project label: bold name, as a list prints it
    (``list_value``, #463), then its ID, identifier and kind."""
    label = f"**{list_value(project.name)}** (ID: {project.id}"
    if project.identifier:
        label += f", identifier: {project.identifier}"
    return label + f", kind: {project.kind})"


def _parent(project: ProjectItem, *, listed: bool = False) -> str | None:
    """The parent by name, ID and kind ("Launch (ID: 2, kind: program)"),
    "hidden" for one the API key can't see, None for none; ``listed``, its
    name as a list prints it (``list_value``, #463)."""
    parent = project.parent
    if parent is None:
        return None
    if parent.id is None and parent.name is None:
        return HIDDEN_PARENT
    about = [] if parent.id is None else [f"ID: {parent.id}"]
    if project.parent_kind is not None:
        about.append(f"kind: {project.parent_kind}")
    name = parent.name or "Unknown"
    if listed:
        name = list_value(name)
    return f"{name} ({', '.join(about)})" if about else name


def _preview(description: str | None) -> str:
    """A description, or a status explanation, as a list shows it: on one
    line (#423), its first ``DESCRIPTION_PREVIEW`` characters, and "..."
    only when it was cut."""
    text = one_line(description or "")
    if len(text) > DESCRIPTION_PREVIEW:
        return text[:DESCRIPTION_PREVIEW] + "..."
    return text


def _item(
    project: ProjectItem, prefix: str = "", *, unlisted_parent: bool = False
) -> str:
    """A project as a list item, its lines indented by ``prefix``;
    ``unlisted_parent``, at the top of the tree: the parent isn't in the
    list."""
    text = f"{prefix}- {_label(project)}\n"
    text += f"{prefix}  Active: {yes_no(project.active)}\n"
    if project.status_code is not None:
        text += f"{prefix}  Project status: {project.status_code}\n"
    parent = _parent(project, listed=True)
    if parent is not None:
        unlisted = unlisted_parent and parent != HIDDEN_PARENT
        text += f"{prefix}  Parent: {parent}{' (not in this list)' * unlisted}\n"
    preview = _preview(project.description)
    if preview:
        text += f"{prefix}  Description: {preview}\n"
    explanation = _preview(project.status_explanation)
    if explanation:
        text += f"{prefix}  Status explanation: {explanation}\n"
    return text


def _flat(result: ProjectList) -> str:
    return "".join(_item(project) + "\n" for project in result.items)


def _tree(result: ProjectList) -> str:
    """The hierarchy view: each project under its parent, a project whose
    parent is not in the list (filtered out, archived, or one the API key
    can't see) at the top level, so every project appears exactly once. A
    project on a cycle of parent links, which no root reaches (a list read
    across pages while projects moved), goes at the top level too, its
    parent line without "(not in this list)": its parent is listed."""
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
        if project.id in shown:  # a cycle's walk comes back to its start
            return ""
        shown.add(project.id)
        parent_id = project.parent.id if project.parent else None
        text = _item(
            project,
            "  " * indent,
            unlisted_parent=indent == 0 and parent_id not in present,
        )
        for child in children.get(project.id, []):
            text += branch(child, indent + 1)
        return text

    # Then what no root reached: the projects on a cycle of parent links.
    return "".join(branch(project) for project in [*roots, *result.items])


@render.register
def _(result: ProjectList) -> str:
    footer = pagination_footer(result.page, NOUN, singular=SINGULAR)
    view = " in hierarchical view" if result.show_hierarchy else ""
    if not result.items:
        # An empty list, or an empty page of a longer one: the footer says
        # where the page is and how many projects the list holds in all.
        head = (
            f"✅ No projects on this page{view}.\n"
            if footer
            else f"No projects found{view}."
        )
        return head + footer + notices_block(result.notices)
    count = len(result.items)
    text = f"✅ Found {count} {SINGULAR if count == 1 else NOUN}{view}:\n\n"
    text += truncation_warning(result.page, NOUN, NARROW)
    text += _tree(result) if result.show_hierarchy else _flat(result)
    return text + footer + notices_block(result.notices)


def _parent_line(result: Project) -> str:
    """The parent as get_project and the write confirmations give it."""
    parent = _parent(result)
    if parent is None:
        parent = f"none (top-level {result.kind})"
    return f"**Parent**: {parent}\n"


def _status_line(result: Project) -> str:
    """The project's status as get_project and the confirmations give it."""
    return f"**Project status**: {result.status_code or 'not set'}\n"


def _description_and_times(result: Project) -> str:
    """The description and the status explanation, as OpenProject sent
    them, and when the project was created and last changed."""
    text = ""
    if result.description:
        text += f"\n**Description**:\n{result.description}\n"
    if result.status_explanation:
        text += f"\n**Status explanation**:\n{result.status_explanation}\n"
    text += f"\n**Created**: {sent_time(result.created_at)}\n"
    text += f"**Updated**: {sent_time(result.updated_at)}\n"
    return text


@render.register
def _(result: Project) -> str:
    text = f"✅ {result.kind.capitalize()} #{result.id}\n\n"
    text += f"**Name**: {result.name}\n"
    text += f"**Identifier**: {result.identifier}\n"
    text += f"**Kind**: {result.kind}\n"
    text += f"**Active**: {yes_no(result.active)}\n"
    text += f"**Public**: {yes_no(result.public)}\n"
    text += _status_line(result)
    text += _parent_line(result)
    return text + _description_and_times(result)


def _confirmed(result: Project) -> str:
    """What both write confirmations give after the name (and ID): the
    project as get_project gives it, its active flag as "Active"."""
    text = f"**Identifier**: {result.identifier}\n"
    text += f"**Kind**: {result.kind}\n"
    text += f"**Public**: {yes_no(result.public)}\n"
    text += f"**Active**: {yes_no(result.active)}\n"
    text += _status_line(result)
    # The project's own parent link (#277, Q27 (a)).
    text += _parent_line(result)
    return text + _description_and_times(result)


@render.register
def _(result: CreatedProject) -> str:
    text = "✅ Project created successfully!\n\n"
    text += f"**Name**: {result.name}\n"
    text += f"**ID**: #{result.id}\n"
    return text + _confirmed(result)


@render.register
def _(result: UpdatedProject) -> str:
    text = f"✅ Project #{result.id} updated successfully!\n\n"
    text += f"**Name**: {result.name}\n"
    return text + _confirmed(result)


def _subproject_lines(heading: str, subprojects: list[Ref]) -> str:
    """The subprojects an archiving or a restoring names, one per line."""
    if not subprojects:
        return f"\n**{heading}**: none\n"
    lines = "".join(f"- {list_value(s.name or '')} (ID: {s.id})\n" for s in subprojects)
    return f"\n**{heading}**:\n{lines}"


@render.register
def _(result: ArchivedProject) -> str:
    text = f"✅ Project #{result.id} archived\n\n"
    text += f"**Name**: {result.name}\n"
    text += _confirmed(result)
    text += _subproject_lines("Subprojects archived too", result.archived_subprojects)
    return text + notices_block(result.notices)


@render.register
def _(result: UnarchivedProject) -> str:
    text = f"✅ Project #{result.id} restored\n\n"
    text += f"**Name**: {result.name}\n"
    text += _confirmed(result)
    text += _subproject_lines(
        "Subprojects still archived", result.still_archived_subprojects
    )
    return text + notices_block(result.notices)


@render.register
def _(result: DeletedProject) -> str:
    return f"✅ Project #{result.id} deleted successfully"


def _copy_part(part: CopyPart) -> str:
    """A part of a copy as a bullet: its name, as a list prints it
    (``list_value``), the part as copy_project takes it, and how many the
    template holds."""
    count = "count unknown" if part.in_template is None else part.in_template
    return f"- {list_value(part.name)} ({part.part}): {count} in the template\n"


def _copy_parts(result: ProjectCopy) -> str:
    """The parts copied (or being copied) and those left out."""
    copied = [part for part in result.parts if part.copied]
    left_out = [part for part in result.parts if not part.copied]
    verb = "copied" if result.finished else "being copied"
    text = ""
    for heading, parts in ((f"Parts {verb}", copied), ("Parts left out", left_out)):
        if parts:
            text += f"\n**{heading}**:\n" + "".join(map(_copy_part, parts))
        else:
            text += f"\n**{heading}**: none\n"
    return text


@render.register
def _(result: ProjectCopy) -> str:
    project = result.project
    if result.finished:
        text = f"✅ Project #{result.template_id} copied"
        text += f" as project #{project.id}.\n\n" if project else ".\n\n"
    else:
        text = (
            f"⏳ Project #{result.template_id} is still being copied: "
            "OpenProject hadn't finished when op-mcp stopped waiting.\n\n"
        )
    if project is not None:
        text += f"**Name**: {project.name}\n"
        text += f"**ID**: #{project.id}\n"
        text += _confirmed(project)
    text += _copy_parts(result)
    if result.errors:
        text += "\n**Not copied, as OpenProject reported**:\n"
        text += "".join(f"- {one_line(error)}\n" for error in result.errors)
    text += f"\n**Copy job**: {result.job_id}, status {result.job_status}"
    if result.job_message is not None:
        text += f": {result.job_message}"
    text += f"\n**Job status**: /api/v3/job_statuses/{result.job_id}\n"
    return text + notices_block(result.notices)


# What each folder mode means, after its published value (#540); a mode
# OpenProject adds later is printed alone.
_FOLDER_MODES = {
    "manual": "an existing folder, its permissions managed in the storage",
    "automatic": "OpenProject creates the folder and manages its permissions",
    "inactive": "no specific folder",
}


@render.register
def _(result: ProjectStorageList) -> str:
    noun, singular = "file storages", "file storage"
    footer = pagination_footer(result.page, noun, singular=singular)
    if not result.items:
        head = f"✅ No {noun} on this page.\n" if footer else f"No {noun} found."
        return head + footer + notices_block(result.notices)
    text = "✅ **File storages of the project:**\n\n"
    text += truncation_warning(result.page, noun)
    for item in result.items:
        storage = item.storage
        if storage is None or storage.id is None:
            text += "- hidden (a storage you can't see)\n"
        else:
            name = list_value(storage.name or "Unknown")
            text += f"- **{name}** (storage ID: {storage.id})\n"
        text += f"  Link to the project: ID {item.id}\n"
        meaning = _FOLDER_MODES.get(item.folder_mode)
        text += f"  Folder mode: {item.folder_mode}"
        text += f" ({meaning})\n" if meaning else "\n"
        folder = "not set" if item.folder_id is None else f"ID {item.folder_id}"
        text += f"  Project folder: {folder}\n"
    return text + footer + notices_block(result.notices)
