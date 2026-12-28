"""Project management tools."""

import asyncio
import json
import re
import time
from collections.abc import Sequence
from typing import Annotated, Any

from pydantic import Field

from openproject_mcp.api.errors import (
    AuthError,
    NotFound,
    OpenProjectAPIError,
    UnreadableAnswer,
    ValidationError,
)
from openproject_mcp.api.types import JobStatus
from openproject_mcp.arguments import InvalidArgument, nothing_to_update
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import projects as projects_mapping
from openproject_mcp.params import ADDITIVE, DESTRUCTIVE, READ_ONLY, NameList
from openproject_mcp.registry import Area
from openproject_mcp.results.projects import (
    ArchivedProject,
    CreatedProject,
    DeletedProject,
    Project,
    ProjectCopy,
    ProjectList,
    ProjectStorageList,
    UnarchivedProject,
    UpdatedProject,
)
from openproject_mcp.services import projects as project_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    after_write,
    failure,
    require_created,
    require_updated,
    tool_error,
)

AREA = Area("projects", "Projects")

# How long copy_project waits for OpenProject's copy job: its own cap, until
# a per-call deadline (#293) can replace it (#61, decided in the 2.1.0
# grooming: 60-120 s). A copy of 25 work packages took 1.6-2.7 s on
# OpenProject 15-18 (#571).
COPY_WAIT_SECONDS = 60.0
# The pause between two reads of the job: the first, growing by half each
# time up to the last.
COPY_POLL_FIRST, COPY_POLL_MAX = 0.5, 3.0
# A copy job that still runs, and one that failed (OpenProject's job
# statuses: in_queue, in_process, success, failure, error, cancelled). A
# failed copy can also end with "success" and no new project (#571).
_RUNNING = frozenset({"in_queue", "in_process"})
_FAILED = frozenset({"failure", "error", "cancelled"})
# What a copy needs, for a refusal (#61).
_COPY_PERMISSIONS = (
    'Copying needs the permission "Copy projects" ("Duplicate projects" in '
    'OpenProject 18) in the template project, and with parent_id "Create '
    'subprojects" in the parent project.'
)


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
            description="Ask for the hierarchy view: each subproject under its "
            "parent, and a project whose parent is not in the list at the top "
            "level. Every project names its parent in either view"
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
) -> ProjectList:
    """List the projects visible to the API key, all of them (not a page).

    Each project comes with its numeric ID, its identifier, and its project
    status (such as on_track or at_risk) when one is set. On
    OpenProject 17+ the list also has the portfolios and programs, each with
    its kind. Project names are not unique (e.g. "Tasks" vs "Team Tasks"), so check the identifier
    before using a project, or narrow the list with name_contains. The filters
    combine (AND). The answer gives the total reported by OpenProject and
    says if the list was cut at the safety limit.
    """
    filters = encode(
        project_queries.list_filters(active_only, name_contains, parent_id)
    )

    result = await client.get_all_projects(filters)
    return projects_mapping.project_list(result, show_hierarchy=show_hierarchy)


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
) -> Project:
    """Get a project: ID, name, identifier, active, public, its parent project
    (or that it is top-level), description, its project status as set in
    OpenProject (such as on_track, at_risk or off_track) with the status's
    explanation, and when it was created and last updated. On OpenProject
    17+ it may be a portfolio or program; its kind says so."""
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
    return projects_mapping.project(project)


@AREA.tool(
    annotations=READ_ONLY, failing="list the file storages of project #{project_id}"
)
async def list_project_storages(
    project_id: Annotated[
        int,
        Field(
            gt=0,
            description="Project whose file storages to list (ID; see list_projects)",
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> ProjectStorageList:
    """List the file storages a project uses (Nextcloud, OneDrive or
    SharePoint, ...) and, for each, how its project folder is set up and the
    folder's ID in the storage.

    Use it to check a link the user made in OpenProject's web interface:
    OpenProject's API only reads these links, it can't create or change them
    (Project settings > Files > External file storages). It gives the
    folder's ID, not its name or its files. The files attached to a work
    package in OpenProject itself are read with list_attachments.

    Args:
        project_id: The project whose file storages to list

    Returns:
        The project's file storages, each with its folder mode and folder ID
    """
    filters = encode(project_queries.storage_filters(project_id))
    try:
        result = await client.get_project_storages(filters)
    except OpenProjectAPIError as e:
        if e.status != 400:
            raise
        # The filter takes only active projects the API key can see, and
        # calls any other "missing or malformed" (15-18): the project's own
        # answer says which it is.
        project = await client.get_project(project_id)
        if project.get("active") is False:
            raise InvalidArgument(
                f"project #{project_id} is archived, and OpenProject lists "
                "file storages only for active projects"
            ) from e
        raise
    return projects_mapping.project_storage_list(result)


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
) -> CreatedProject:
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

    # A failure of the request is the registry's to report; one reading its
    # answer is not: OpenProject has created the project by then.
    try:
        return projects_mapping.created_project(result)
    except Exception as e:
        # Say that it was created, so that a retry doesn't fail on (or
        # create) the project again.
        raise after_write(
            e,
            f"created the project {json.dumps(identifier)} as project #{created_id}",
            f"Check it with get_project (project_id={created_id})",
        ) from e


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
) -> UpdatedProject:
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

    try:
        return projects_mapping.updated_project(result)
    except Exception as e:
        raise after_write(
            e,
            f"updated project #{project_id}",
            f"Check it with get_project (project_id={project_id})",
        ) from e


@AREA.tool(annotations=DESTRUCTIVE, failing="archive project #{project_id}")
async def archive_project(
    project_id: Annotated[int, Field(gt=0, description="ID of the project to archive")],
    client: OpenProjectClient = CLIENT,
) -> ArchivedProject:
    """Archive a project and all its subprojects: nothing is deleted, but
    their members can no longer open them or their work packages.

    Only an OpenProject administrator can undo it (unarchive_project), one
    project at a time. So first tell the user which subprojects go with it
    (list_projects with parent_id, level by level) and get their yes.
    A program or a portfolio takes its projects along in the same way.
    Archiving needs the permission "Archive project" in the project and in
    each active subproject. OpenProject refuses it while work packages of
    other projects use one of their versions.
    """
    # Read before: who may archive a project may not see it afterwards.
    before = await client.get_all_projects(
        encode(project_queries.subproject_filters(project_id))
    )
    result = await client.set_project_active(project_id, active=False)
    done = f"archived project #{project_id}"
    check = (
        "Check it with list_projects (active_only=false), as an administrator: "
        "nobody else sees an archived project"
    )
    require_updated(result, done, check)
    try:
        return projects_mapping.archived_project(result, before)
    except Exception as e:
        raise after_write(e, done, check) from e


@AREA.tool(annotations=ADDITIVE, failing="unarchive project #{project_id}")
async def unarchive_project(
    project_id: Annotated[
        int,
        Field(
            gt=0,
            description="ID of the archived project to restore (list_projects "
            "with active_only=false shows archived ones to administrators)",
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> UnarchivedProject:
    """Restore an archived project. Only an OpenProject administrator can.

    Its subprojects stay archived; the answer names them. A project under an
    archived one can't be restored before its parent.
    """
    before = await client.get_all_projects(
        encode(project_queries.subproject_filters(project_id))
    )
    try:
        result = await client.set_project_active(project_id, active=True)
    except NotFound as e:
        raise tool_error(
            e,
            f"Failed to unarchive project #{project_id}: {e} It doesn't exist, "
            "or it is archived and the API key isn't an administrator's: "
            "nobody else can see or restore an archived project.",
        ) from e
    done = f"restored project #{project_id}"
    check = f"Check it with get_project (project_id={project_id})"
    require_updated(result, done, check)
    try:
        return projects_mapping.unarchived_project(result, before)
    except Exception as e:
        raise after_write(e, done, check) from e


@AREA.tool(annotations=DESTRUCTIVE)
async def delete_project(
    project_id: Annotated[int, Field(gt=0, description="ID of the project to delete")],
    client: OpenProjectClient = CLIENT,
) -> DeletedProject:
    """Delete a project permanently, with its work packages and subprojects.

    This cannot be undone. OpenProject may finish the deletion in the
    background.
    """
    success = await client.delete_project(project_id)

    if success:
        return projects_mapping.deleted_project(project_id)
    raise failure(OPENPROJECT_ERROR, f"Failed to delete project #{project_id}")


def _part(text: str) -> str:
    """A part as the caller wrote it, as copy_project names it:
    "work_packages", also "Work packages", "work-packages",
    "workPackages" or OpenProject's "copyWorkPackages"."""
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", text.strip())
    text = re.sub(r"[\s-]+", "_", text).lower()
    return text.removeprefix("copy_")


def _parts_to_copy(asked: Sequence[str] | None, offered: Sequence[str]) -> set[str]:
    """The parts to copy: every one the form offers when none are named,
    else those named, each of which the form must offer: OpenProject
    ignores a part it doesn't know, so an unknown one is refused here
    (#571)."""
    if asked is None:
        return set(offered)
    wanted = {_part(text) for text in asked if text.strip()}
    unknown = sorted(wanted - set(offered))
    if unknown:
        raise InvalidArgument(
            f"unknown part(s) to copy: {', '.join(unknown)}; this OpenProject "
            f"can copy: {', '.join(offered)}"
        )
    return wanted


def _copy_refused(e: AuthError | ValidationError, parent_id: int | None) -> bool:
    """Whether a refused copy is about a permission: a 403, or a parent
    OpenProject won't take (422 on "parent": "Subproject of does not exist"
    on 15-16, "is invalid" on 17-18, for a parent the key isn't a member
    of; #571)."""
    if isinstance(e, AuthError):
        return e.status == 403
    return parent_id is not None and e.has("PropertyConstraintViolation", "parent")


async def _copy_job(client: OpenProjectClient, job_id: str) -> JobStatus:
    """The copy job's status once it ended, or as it was when the wait
    (``COPY_WAIT_SECONDS``) ran out."""
    deadline = time.monotonic() + COPY_WAIT_SECONDS
    pause = COPY_POLL_FIRST
    while True:
        job = await client.get_job_status(job_id)
        left = deadline - time.monotonic()
        if job.get("status") not in _RUNNING or left <= 0:
            return job
        await asyncio.sleep(min(pause, left))
        pause = min(pause * 1.5, COPY_POLL_MAX)


@AREA.tool(annotations=ADDITIVE, failing="copy project #{template_id}")
async def copy_project(
    template_id: Annotated[
        int,
        Field(
            gt=0,
            description="ID of the project to copy, the template (see list_projects)",
        ),
    ],
    name: Annotated[
        str,
        Field(
            description="The new project's name (need not be unique)",
            min_length=1,
            max_length=255,
        ),
    ],
    identifier: Annotated[
        str,
        Field(
            description="The new project's unique identifier, used in its URLs "
            "(same rules as in create_project)",
            min_length=1,
            max_length=100,
        ),
    ],
    parent_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Make the copy a subproject of this project (ID). Omit "
            "to keep the template's parent (top level if the template has "
            "none, or if the API key may not create subprojects in its "
            "parent); the answer gives the parent the copy got.",
        ),
    ] = None,
    copy: Annotated[
        NameList,
        Field(
            description="The parts to copy, such as work_packages, members, "
            "categories, versions, wiki, queries, boards. Omit to copy every "
            "part the server offers; [] copies none of them, only the project "
            "itself. A part the server doesn't offer is refused, with the list "
            "of those it does."
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> ProjectCopy:
    """Copy a project, such as a template, into a new project, and wait for
    the copy.

    OpenProject copies in the background; this waits up to 60 seconds for
    it, then reads the new project back. The answer lists the parts copied
    and those left out, with how many of each the template holds, and what
    leaving a part out takes with it: without members, work assigned to a
    member comes out unassigned (OpenProject 17+) or isn't copied at all (15
    and 16), and a category whose default assignee is a member may not be
    copied. A copy still running after the wait is reported with how to
    check on it later; a copy that failed is an error that names the copy
    job's status. If the call is cancelled or times
    out, the copy keeps running in OpenProject: look for it with
    list_projects before copying again.

    Without parent_id, the copy keeps the template's parent, or goes to
    the top level if the template has none or the API key may not create
    subprojects in it.

    Needs the permission "Copy projects" ("Duplicate projects" in
    OpenProject 18) in the template and, with parent_id, "Create
    subprojects" in the parent.

    Example:
        {"template_id": 7, "name": "Assembly X", "identifier": "assembly-x",
         "parent_id": 3, "copy": ["work_packages", "categories", "versions"]}
    """
    target: dict[str, Any] = {"name": name, "identifier": identifier}
    if parent_id is not None:
        target["_links"] = {"parent": {"href": f"/api/v3/projects/{parent_id}"}}
    look = f"list_projects(name_contains={json.dumps(identifier)})"
    try:
        form = await client.get_project_copy_form(template_id, target)
        options = projects_mapping.copy_options(form)
        if not options:
            raise ValueError("the copy form offers no part to copy")
        copied = _parts_to_copy(copy, [option.part for option in options])
        meta: dict[str, bool] = {o.key: o.part in copied for o in options}
        meta["sendNotifications"] = False
        try:
            job_id = await client.copy_project(template_id, {**target, "_meta": meta})
        except Exception as e:
            if isinstance(e, OpenProjectAPIError) and e.status < 500:
                raise  # refused: no copy started
            # No answer, a server's failure or an answer without a job: the
            # copy may have started, since OpenProject copies once before it
            # queues the job, and a big template can outlast the request.
            hint = (
                f"Look for it with {look} before retrying."
                if isinstance(e, UnreadableAnswer)  # says it may have started
                else "OpenProject may have started the copy: look for it with "
                f"{look} before retrying."
            )
            why = str(e) or type(e).__name__
            raise tool_error(
                e, f"Failed to copy project #{template_id}: {why} {hint}"
            ) from e
    except (AuthError, ValidationError) as e:
        if not _copy_refused(e, parent_id):
            raise
        raise tool_error(
            e, f"Failed to copy project #{template_id}: {e} {_COPY_PERMISSIONS}"
        ) from e

    status_at = f"/api/v3/job_statuses/{job_id}"
    # OpenProject has started the copy: a failure from here on says so, and
    # keeps its category (no answer op-mcp couldn't read).
    try:
        job = await _copy_job(client, job_id)
    except Exception as e:
        why = str(e) or type(e).__name__
        raise tool_error(
            e,
            f"Failed to copy project #{template_id}: OpenProject started the "
            f"copy, but op-mcp couldn't follow it ({why}). Its status is at "
            f"{status_at}. Look for the copy with {look} before retrying.",
        ) from e

    status = job.get("status")
    new_id = projects_mapping.copied_project_id(job)
    if status in _RUNNING:
        project = None
    elif new_id is None or status in _FAILED:
        made = (
            f" It links project #{new_id} all the same: check it with "
            f"get_project (project_id={new_id})."
            if new_id is not None
            else f" Look for a copy with {look} before retrying."
        )
        raise failure(
            OPENPROJECT_ERROR,
            f"Failed to copy project #{template_id}: OpenProject's copy job "
            f"ended {json.dumps(status)} without the new project: "
            f"{job.get('message') or 'no message'}. Its status is at "
            f"{status_at}.{made}",
        )
    else:
        try:
            project = await client.get_project(new_id)
        except Exception as e:
            why = str(e) or type(e).__name__
            raise tool_error(
                e,
                f"Failed to copy project #{template_id}: OpenProject copied it "
                f"as project #{new_id}, but op-mcp couldn't read that back "
                f"({why}). Check it with get_project (project_id={new_id}) "
                "before retrying.",
            ) from e

    try:
        notices = projects_mapping.copy_notices(
            options,
            copied,
            project=project,
            parent_id=parent_id,
            identifier=identifier,
            job_id=job_id,
            waited=COPY_WAIT_SECONDS,
        )
        return projects_mapping.project_copy(
            template_id, job_id, job, project, options, copied, notices
        )
    except Exception as e:
        done = (
            f"copied project #{template_id} as project #{new_id}"
            if project is not None
            else f"started copying project #{template_id} (job {job_id})"
        )
        check = (
            f"Check it with get_project (project_id={new_id})"
            if project is not None
            else f"Look for the copy with {look}"
        )
        raise after_write(e, done, check) from e
