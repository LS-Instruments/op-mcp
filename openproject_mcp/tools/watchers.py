"""Work package watcher tools: who OpenProject notifies about changes (#53)."""

from typing import Annotated, cast

from pydantic import Field

from openproject_mcp.api.errors import AuthError, NotFound, ValidationError
from openproject_mcp.api.types import Collection, User
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import watchers as watchers_mapping
from openproject_mcp.params import ADDITIVE, DESTRUCTIVE, READ_ONLY, WorkPackageRef
from openproject_mcp.registry import Area
from openproject_mcp.results.watchers import (
    AddedWatcher,
    AvailableWatcherList,
    RemovedWatcher,
    WatcherList,
)
from openproject_mcp.services import watchers as watcher_queries
from openproject_mcp.services import work_package_refs
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    after_write,
    failure,
    require_created,
    tool_error,
)
from openproject_mcp.utils.paging import MAX_PAGE_SIZE, check_paging, fetch_window

AREA = Area("watchers", "Watchers")

# The role permissions, as OpenProject 15-18 name them in a role's settings.
VIEW = "View watchers list"
ADD = "Add watchers"
DELETE = "Delete watchers"


def _refused(exc: AuthError, doing: str, permission: str) -> Exception:
    """A 403 with the role permission it is about: each of these calls needs
    one of its own, so a key that reads the work package can lack it. A
    rejected key (401) stays as it is."""
    if exc.status != 403:
        return exc
    return tool_error(
        exc,
        f"Failed to {doing}: {exc}\n\nThis needs the role permission "
        f"'{permission}' in the work package's project.",
    )


@AREA.tool(
    annotations=READ_ONLY, failing="list watchers of work package #{work_package_id}"
)
async def list_work_package_watchers(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="Work package ID, or a project-based ID such as "
            "'PROJ-42' (OpenProject 17.4+)",
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> WatcherList:
    """List the watchers of a work package: the users OpenProject notifies
    about its changes, each with their ID. All of them at once.

    Users whose account is locked are left out. The API key's user needs the
    permission to view watchers in the project; reading the work package
    isn't enough.
    """
    wp_id = await work_package_refs.resolve(client, work_package_id)
    try:
        result = await client.list_work_package_watchers(wp_id)
    except AuthError as e:
        doing = f"list watchers of work package #{work_package_id}"
        raise _refused(e, doing, VIEW) from e
    return watchers_mapping.watcher_list(result, wp_id)


@AREA.tool(
    annotations=READ_ONLY,
    failing="list available watchers of work package #{work_package_id}",
)
async def list_available_watchers(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="The work package to find watchers for: its ID, or a "
            "project-based ID such as 'PROJ-42' (OpenProject 17.4+)",
        ),
    ],
    offset: Annotated[
        int,
        Field(
            ge=0,
            description="0-based index of the first candidate to show; each "
            "answer gives the offset of the next page when there is one",
        ),
    ] = 0,
    page_size: Annotated[
        int,
        Field(ge=1, le=100, description="Number of candidates to show (1-100)"),
    ] = 20,
    client: OpenProjectClient = CLIENT,
) -> AvailableWatcherList:
    """List the users who could be added as watchers of a work package, a page
    at a time: the user_id values add_work_package_watcher takes.

    They are the users who can see the work package and don't watch it yet.
    OpenProject leaves out administrators who aren't members of a private
    project, although they can be added. The API key's user needs the
    permission to add watchers in the project.
    """
    check_paging(offset=offset, page_size=page_size, most=MAX_PAGE_SIZE)
    wp_id = await work_package_refs.resolve(client, work_package_id)
    try:
        result = await fetch_window(
            lambda page, size: client.list_available_watchers(
                wp_id, offset=page, page_size=size
            ),
            offset,
            page_size,
        )
    except AuthError as e:
        doing = f"list available watchers of work package #{work_package_id}"
        raise _refused(e, doing, ADD) from e
    # fetch_window keeps the collection's shape: a window of users.
    return watchers_mapping.available_watcher_list(
        cast(Collection[User], result), offset, work_package_id=wp_id
    )


@AREA.tool(
    annotations=ADDITIVE,
    failing="add user #{user_id} as a watcher of work package #{work_package_id}",
)
async def add_work_package_watcher(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="The work package to watch: its ID, or a project-based "
            "ID such as 'PROJ-42' (OpenProject 17.4+)",
        ),
    ],
    user_id: Annotated[
        int,
        Field(
            gt=0,
            description="ID of the user to add (see list_available_watchers, or "
            "list_users to find one by name); a group can't watch",
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> AddedWatcher:
    """Add a user as a watcher of a work package, so that OpenProject notifies
    them about its changes.

    OpenProject also emails someone else you add, unless they switched
    notifications for watched items off. Adding a user who watches it already
    changes nothing and succeeds.

    The user must be able to see the work package, and their account must not
    be locked: list_available_watchers lists who can be added. Adding anyone but the API key's own user needs
    the permission to add watchers in the project.
    """
    # OpenProject's answer names only the user; the result names the numeric ID.
    wp_id = await work_package_refs.resolve(client, work_package_id)
    doing = f"add user #{user_id} as a watcher of work package #{work_package_id}"
    try:
        user = await client.add_work_package_watcher(wp_id, user_id)
    except AuthError as e:
        raise _refused(e, doing, ADD) from e
    except NotFound as e:
        next_step = (
            f"list_available_watchers (work_package_id={wp_id}) lists the users "
            "who can be added; someone missing there may not be in the project."
        )
        why = await watcher_queries.not_found(client, wp_id, user_id, next_step)
        raise tool_error(e, f"Failed to {doing}: {why}") from e
    except ValidationError as e:
        # The user can't see the work package, or their account is locked.
        raise tool_error(
            e,
            f"Failed to {doing}: {e}\n\nlist_available_watchers "
            f"(work_package_id={wp_id}) lists the users who can be added.",
        ) from e
    done = f"added user #{user_id} as a watcher of work package #{wp_id}"
    check = f"Check it with list_work_package_watchers (work_package_id={wp_id})"
    require_created(user, done, check)
    try:
        return watchers_mapping.added_watcher(user, wp_id)
    except Exception as e:
        raise after_write(e, done, check) from e


@AREA.tool(
    annotations=DESTRUCTIVE,
    failing="remove watcher #{user_id} from work package #{work_package_id}",
)
async def remove_work_package_watcher(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="The work package to stop watching: its ID, or a "
            "project-based ID such as 'PROJ-42' (OpenProject 17.4+)",
        ),
    ],
    user_id: Annotated[
        int,
        Field(
            gt=0,
            description="ID of the user to remove (see list_work_package_watchers)",
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> RemovedWatcher:
    """Remove a watcher from a work package: OpenProject no longer notifies
    them because they watch it. The user and the work package are kept, and
    add_work_package_watcher adds them again.

    OpenProject also emails someone else you remove, unless they switched
    notifications for watched items off. Removing a user who doesn't watch it
    changes nothing and succeeds. Removing anyone but the API key's own user
    needs the permission to delete watchers in the project.
    """
    wp_id = await work_package_refs.resolve(client, work_package_id)
    doing = f"remove watcher #{user_id} from work package #{work_package_id}"
    try:
        success = await client.remove_work_package_watcher(wp_id, user_id)
    except AuthError as e:
        raise _refused(e, doing, DELETE) from e
    except NotFound as e:
        next_step = (
            f"list_work_package_watchers (work_package_id={wp_id}) lists who "
            "watches it."
        )
        why = await watcher_queries.not_found(client, wp_id, user_id, next_step)
        raise tool_error(e, f"Failed to {doing}: {why}") from e
    if not success:
        raise failure(OPENPROJECT_ERROR, f"Failed to {doing}")
    return watchers_mapping.removed_watcher(wp_id, user_id)
