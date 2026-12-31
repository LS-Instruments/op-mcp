"""The Markdown of the watcher results (tools/watchers.py, #53).

Each user by name and ID, on one line in the lists and quoted where the name
could read as list syntax (#423, #463), as sent in the confirmation; then the
pieces every list prints. A confirmation says how things stand now ("watches",
"doesn't watch"), which also holds when nothing changed: OpenProject's answer
doesn't tell the two apart.
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    list_value,
    notices_block,
    pagination_footer,
    truncation_warning,
)
from openproject_mcp.results.watchers import (
    AddedWatcher,
    AvailableWatcherList,
    RemovedWatcher,
    Watcher,
    WatcherList,
)

WATCHERS = "watchers"
WATCHER = "watcher"
CANDIDATES = "candidates"
CANDIDATE = "candidate"


def _watcher(watcher: Watcher) -> str:
    return f"- **{list_value(watcher.name)}** (ID: {watcher.id})\n"


def _list(
    result: WatcherList | AvailableWatcherList,
    *,
    title: str,
    none: str,
    noun: str,
    singular: str,
) -> str:
    footer = pagination_footer(result.page, noun, singular=singular)
    end = footer + notices_block(result.notices)
    if not result.items:
        # An empty list, or a page past the end of a longer one: the footer
        # then says so, with the total.
        past = (
            f"✅ No {noun} for work package #{result.work_package_id} on this page.\n"
        )
        return (past if footer else none) + end
    text = f"✅ **{title}:**\n\n"
    text += truncation_warning(result.page, noun, singular=singular)
    return text + "".join(_watcher(item) for item in result.items) + end


@render.register
def _(result: WatcherList) -> str:
    work_package = f"work package #{result.work_package_id}"
    return _list(
        result,
        title=f"Watchers of {work_package}",
        none=f"Nobody watches {work_package}.",
        noun=WATCHERS,
        singular=WATCHER,
    )


@render.register
def _(result: AvailableWatcherList) -> str:
    work_package = f"work package #{result.work_package_id}"
    return _list(
        result,
        title=f"Users who could watch {work_package}",
        none=f"OpenProject proposes no more watchers for {work_package}.",
        noun=CANDIDATES,
        singular=CANDIDATE,
    )


@render.register
def _(result: AddedWatcher) -> str:
    user = result.user
    return (
        f"✅ {user.name or 'Unknown'} (ID: {user.id}) watches work package "
        f"#{result.work_package_id}\n"
    )


@render.register
def _(result: RemovedWatcher) -> str:
    return (
        f"✅ User #{result.user_id} doesn't watch work package "
        f"#{result.work_package_id} any more\n"
    )
