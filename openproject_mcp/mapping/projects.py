"""Projects (``api.types.Project``) as the project tools' results.

A project's kind (project, program or portfolio, OpenProject 17+) comes from
its ``_type``, or, without a known one, from the path of its self link; its
parent's kind from the path of the parent link (/api/v3/programs/N): the
link carries no type. What OpenProject 15-18 always send is required: the
ID, identifier and name, the active flag and the parent link (its href null
for a top-level project), and for a single project the public flag and both
timestamps (results/projects.py; #277, Q5 (a), Q6 (a)). An answer without
them is op-mcp's error to report.

A project's status is the code at the end of its status link
(/api/v3/project_statuses/at_risk); the link's title is translated, and a
null href means none is set (#484).

A copy (copy_project, #61) is read from three answers: the template's copy
form, whose schema offers one Boolean per part that can be copied
(``copyWorkPackages``, at ``_meta``), named and counted in the API key's
language ("26 objects of this type"); the copy's background job; and the new
project, read back. OpenProject reports neither the parts left out nor what
they take with them, so the notices say it (#571).
"""

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any, NamedTuple

from openproject_mcp.api.types import (
    Collection,
    JobStatus,
    Project,
    ProjectStorage,
)
from openproject_mcp.mapping.base import (
    UNDISCLOSED,
    id_of_href,
    page_of_fetch_all,
    page_of_list,
    ref_of_link,
    timestamp_of,
)
from openproject_mcp.results import Notice, Ref
from openproject_mcp.results.projects import (
    ArchivedProject,
    CopyPart,
    CreatedProject,
    DeletedProject,
    ProjectCopy,
    ProjectItem,
    ProjectList,
    ProjectStorageList,
    UnarchivedProject,
    UpdatedProject,
)
from openproject_mcp.results.projects import Project as ProjectResult
from openproject_mcp.results.projects import ProjectStorage as ProjectStorageResult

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


# OpenProject links a project's status as this path followed by its code
# (project_representer.rb, 15-18).
STATUS_PATH = "/api/v3/project_statuses/"


def status_code_of(project: Mapping[str, Any]) -> str | None:
    """A project's status code, the end of ``_links.status`` after
    ``STATUS_PATH``, as sent, so a code OpenProject adds later is kept; None
    when the link, its href or the code is missing (no status set, or one
    the API key may not see), or the href isn't a status's."""
    link = (project.get("_links") or {}).get("status")
    href = link.get("href") if isinstance(link, Mapping) else None
    if not isinstance(href, str) or STATUS_PATH not in href:
        return None
    code = href.rsplit(STATUS_PATH, 1)[1].strip("/")
    return code if code and "/" not in code else None


def _raw(formattable: Any) -> str | None:
    """A formattable's raw Markdown; None for none, or an empty one."""
    raw = formattable.get("raw") if isinstance(formattable, Mapping) else None
    return raw if isinstance(raw, str) and raw else None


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
        "status_code": status_code_of(project),
        "status_explanation": _raw(project.get("statusExplanation")),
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


def _subprojects(found: Collection[Project], *, active: bool) -> list[Ref]:
    """The active, or the archived, of the subprojects read, a parent before
    its subprojects."""
    elements = (found.get("_embedded") or {}).get("elements") or []
    chosen = [item for item in elements if item["active"] is active]
    chosen.sort(key=lambda item: len(item["_links"].get("ancestors") or []))
    return [Ref(id=item["id"], name=item["name"]) for item in chosen]


def _cut_notices(found: Collection[Project], field: str) -> list[Notice]:
    """A notice when the subprojects read aren't all of them."""
    page = page_of_fetch_all(found)
    if not page.truncated:
        return []
    return [
        Notice(
            code="subprojects_cut",
            field=field,
            message=f"The project has {page.total} subprojects, more than are "
            "read here: the list isn't complete.",
        )
    ]


def archived_project(project: Project, before: Collection[Project]) -> ArchivedProject:
    """The project archive_project archived, from OpenProject's answer, and
    the subprojects that were active ``before``."""
    return ArchivedProject(
        **_fields(project),
        archived_subprojects=_subprojects(before, active=True),
        notices=[
            Notice(
                code="administrator_restores",
                field=None,
                message="Only an OpenProject administrator can restore an "
                "archived project, or still see it: for an API key that isn't "
                'an administrator\'s, it is now "Not found", with its work '
                "packages.",
            ),
            *_cut_notices(before, "archived_subprojects"),
        ],
    )


def unarchived_project(
    project: Project, before: Collection[Project]
) -> UnarchivedProject:
    """The project unarchive_project restored, from OpenProject's answer, and
    the subprojects that were archived ``before``, and still are."""
    return UnarchivedProject(
        **_fields(project),
        still_archived_subprojects=_subprojects(before, active=False),
        notices=_cut_notices(before, "still_archived_subprojects"),
    )


def deleted_project(project_id: int) -> DeletedProject:
    """The project delete_project deleted, or that OpenProject archived and
    is still deleting in the background."""
    return DeletedProject(id=project_id)


# --- copy_project (#61) ---------------------------------------------------


class CopyOption(NamedTuple):
    """A part of a project its copy form offers to copy."""

    key: str  # OpenProject's _meta key: copyWorkPackages
    part: str  # as copy_project takes it: work_packages
    name: str  # OpenProject's name for it: Work packages
    in_template: int | None  # how many the template holds, if readable


def copy_part(key: str) -> str:
    """A copy form's key as copy_project names the part:
    "copyWorkPackages" -> "work_packages"; "" for one that names none."""
    name = key.removeprefix("copy")
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


# How OpenProject 15-18 count the objects of a part in English: "No objects
# of this type", "One object of this type" (15-17), "1 object of this type"
# (18), "26 objects of this type".
_WORDS = {"no": 0, "one": 1}


def _count(description: Any) -> int | None:
    """How many objects a copy option's description counts; None when it
    can't be read, such as in another language without a digit."""
    raw = description.get("raw") if isinstance(description, Mapping) else None
    if not isinstance(raw, str):
        return None
    if digits := re.search(r"[0-9]+", raw):
        return int(digits.group())
    words = raw.split()
    return _WORDS.get(words[0].lower()) if words else None


def copy_options(form: Mapping[str, Any]) -> list[CopyOption]:
    """The parts the copy form offers: each Boolean of its schema at
    ``_meta`` whose key starts with "copy", in the schema's order. Its
    other ``_meta`` option, sendNotifications, is no part."""
    schema = (form.get("_embedded") or {}).get("schema") or {}
    options = []
    for key, field in schema.items():
        if not (isinstance(key, str) and isinstance(field, Mapping)):
            continue
        part = copy_part(key) if key.startswith("copy") else ""
        if not part or field.get("location") != "_meta":
            continue
        if field.get("type") != "Boolean":
            continue
        name = field.get("name")
        options.append(
            CopyOption(
                key=key,
                part=part,
                name=name if isinstance(name, str) and name else part,
                in_template=_count(field.get("description")),
            )
        )
    return options


def copied_project_id(job: JobStatus) -> int | None:
    """The ID of the project a finished copy job links, or None: a copy
    that failed can end with "success" and no link (#571)."""
    payload = job.get("payload") or {}
    links = payload.get("_links") if isinstance(payload, Mapping) else None
    link = links.get("project") if isinstance(links, Mapping) else None
    href = link.get("href") if isinstance(link, Mapping) else None
    return id_of_href(href) if isinstance(href, str) else None


def _copy_errors(job: JobStatus) -> list[str]:
    """What a finished copy job lists as not copied (``payload.errors``):
    each as text."""
    payload = job.get("payload") or {}
    errors = payload.get("errors") if isinstance(payload, Mapping) else None
    if not isinstance(errors, list):
        return []
    found = []
    for error in errors:
        if isinstance(error, Mapping) and isinstance(error.get("message"), str):
            found.append(error["message"])
        elif isinstance(error, str):
            found.append(error)
        else:
            found.append(json.dumps(error, ensure_ascii=False))
    return found


# What leaving a part out takes with it. Without the members, a work package
# with an assignee or an accountable who isn't a member of the copy isn't
# copied on 15 and 16, which list it in the job's errors, and comes out without
# them on 17 and 18, which say nothing (live on 15-18, #626).
_LEFT_OUT = {
    "members": (
        "members_not_copied",
        "Members are left out of the copy. OpenProject 15 and 16 don't copy "
        "a work package whose assignee or accountable isn't a member of the "
        "copy, and report each one; from 17 on it is copied without them, and "
        "OpenProject doesn't say so. To keep both, copy the members too; or "
        "add them (create_membership), then create or assign that work again.",
    ),
}
# A category's default assignee must be a member of its project
# (app/models/category.rb, the same on 15-18), so without the members such a
# category fails to copy (#626); 15 and 16 don't report it. Not every one:
# from 17 on, whoever copies becomes a member before the categories are
# copied, unless they are an administrator.
_CATEGORIES_NEED_MEMBERS = (
    " A category whose default assignee isn't a member of the copy isn't "
    "copied, and the work packages filed under it have no category there: to "
    "keep such categories, copy the members too."
)


def copy_notices(
    options: Iterable[CopyOption],
    copied: set[str],
    *,
    project: Project | None,
    parent_id: int | None,
    identifier: str,
    job_id: str,
    waited: float,
) -> list[Notice]:
    """What to know about a copy: what a part left out takes with it, a
    parent other than the one asked for, or the template's when none was
    (read back), and, for a copy that still runs, how to check on it
    later."""
    categories = any(
        option.part == "categories" and option.in_template != 0
        for option in options
        if option.part in copied
    )
    notices = [
        Notice(
            code=_LEFT_OUT[option.part][0],
            field="copy",
            message=_LEFT_OUT[option.part][1]
            + (
                _CATEGORIES_NEED_MEMBERS
                if option.part == "members" and categories
                else ""
            ),
        )
        for option in options
        if option.part in _LEFT_OUT
        and option.part not in copied
        and option.in_template != 0
    ]
    parent = None if project is None else ref_of_link(project["_links"]["parent"])
    got = (
        "at the top level"
        if parent is None
        else (
            f"under project #{parent.id}"
            if parent.id is not None
            else "under a project the API key can't see"
        )
    )
    if project is not None and parent_id is None and parent is not None:
        # Without a parent, OpenProject keeps the template's, when the key
        # may create subprojects in it (#61): a copy can land under a
        # parent the caller never named.
        notices.append(
            Notice(
                code="parent_inherited",
                field="parent_id",
                message=f"OpenProject put the copy {got}, the template's "
                "parent: without parent_id, a copy keeps the template's "
                "parent. Move it with update_project if needed.",
            )
        )
    if (
        project is not None
        and parent_id is not None
        and (parent is None or parent.id != parent_id)
    ):
        notices.append(
            Notice(
                code="parent_not_applied",
                field="parent_id",
                message=f"OpenProject put the copy {got}, not under project "
                f"#{parent_id} as asked. Move it with update_project if needed.",
            )
        )
    if project is None:
        notices.append(
            Notice(
                code="copy_running",
                field=None,
                message=f"The copy was still running after {waited:g} s; "
                "OpenProject finishes it in the background. Check for it "
                f"later with list_projects(name_contains={json.dumps(identifier)}) "
                "before copying again. The copy job's status is at "
                f"/api/v3/job_statuses/{job_id}.",
            )
        )
    return notices


def project_copy(
    template_id: int,
    job_id: str,
    job: JobStatus,
    project: Project | None,
    options: Iterable[CopyOption],
    copied: set[str],
    notices: list[Notice],
) -> ProjectCopy:
    """What copy_project did: the new project once the job finished
    (``project``, read back), or a copy that still runs (None)."""
    message = job.get("message")
    return ProjectCopy(
        template_id=template_id,
        finished=project is not None,
        project=None if project is None else ProjectResult(**_fields(project)),
        job_id=job_id,
        job_status=job["status"],
        job_message=message if isinstance(message, str) else None,
        parts=[
            CopyPart(
                part=option.part,
                name=option.name,
                copied=option.part in copied,
                in_template=option.in_template,
            )
            for option in options
        ],
        errors=_copy_errors(job) if project is not None else [],
        notices=notices,
    )


def _folder_id(link: Mapping[str, Any] | None) -> str | None:
    """The folder's ID in its storage, from the project folder's link
    (/api/v3/storages/3/files/4711 -> "4711"); None without a link. The
    storage defines the ID: a number on Nextcloud, letters and digits on
    OneDrive."""
    href: str | None = (link or {}).get("href")
    return href.rsplit("/files/", 1)[1] if href else None


def project_storage(item: ProjectStorage) -> ProjectStorageResult:
    """A project's file storage: OpenProject 15-18 always send its ID, folder
    mode and storage, and a folder link only when a folder is set
    (project_storage_representer.rb; the recorded lists)."""
    links = item["_links"]
    return ProjectStorageResult(
        id=item["id"],
        storage=ref_of_link(links["storage"]),
        folder_mode=item["projectFolderMode"],
        folder_id=_folder_id(links.get("projectFolder")),
    )


def project_storage_list(result: Collection[ProjectStorage]) -> ProjectStorageList:
    """The storages list_project_storages read: the whole list, which
    OpenProject doesn't page. It leaves storages the API key may not see out
    without a word, an administrator's too while the Work packages module,
    which the permission belongs to, is off (15-18): an empty list says so."""
    elements = (result.get("_embedded") or {}).get("elements") or []
    items = [project_storage(item) for item in elements]
    notices = (
        []
        if items
        else [
            Notice(
                code="storages_may_be_hidden",
                field=None,
                message="OpenProject also answers with an empty list when the "
                "project's Work packages module is off, or the API key's user "
                'lacks the "View file links" permission in the project.',
            )
        ]
    )
    return ProjectStorageList(items=items, page=page_of_list(items), notices=notices)
