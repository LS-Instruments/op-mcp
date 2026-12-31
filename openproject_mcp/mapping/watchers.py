"""A work package's watchers (``api.types.User``) as the watcher tools'
results (#53).

OpenProject 15-18 send a watcher, a candidate and an add's answer as a user,
always with an ID and a name; an answer without them is op-mcp's error to
report. The watchers come whole, the candidates a page at a time.
"""

from openproject_mcp.api.types import Collection, User
from openproject_mcp.mapping.base import page_of_list, page_of_window
from openproject_mcp.results import Ref
from openproject_mcp.results.watchers import (
    AddedWatcher,
    AvailableWatcherList,
    RemovedWatcher,
    Watcher,
    WatcherList,
)


def _watchers(result: Collection[User]) -> list[Watcher]:
    elements = (result.get("_embedded") or {}).get("elements") or []
    return [Watcher(id=user["id"], name=user["name"]) for user in elements]


def watcher_list(result: Collection[User], work_package_id: int) -> WatcherList:
    """The watchers of work package ``work_package_id``, all of them."""
    items = _watchers(result)
    return WatcherList(
        work_package_id=work_package_id,
        items=items,
        page=page_of_list(items),
        notices=[],
    )


def available_watcher_list(
    result: Collection[User], offset: int, *, work_package_id: int
) -> AvailableWatcherList:
    """The page of candidates list_available_watchers read from ``offset``
    (``fetch_window``)."""
    return AvailableWatcherList(
        work_package_id=work_package_id,
        items=_watchers(result),
        page=page_of_window(result, offset),
        notices=[],
    )


def added_watcher(user: User, work_package_id: int) -> AddedWatcher:
    """The user add_work_package_watcher added, from OpenProject's answer."""
    return AddedWatcher(
        work_package_id=work_package_id, user=Ref(id=user["id"], name=user["name"])
    )


def removed_watcher(work_package_id: int, user_id: int) -> RemovedWatcher:
    """The user remove_work_package_watcher removed."""
    return RemovedWatcher(work_package_id=work_package_id, user_id=user_id)
