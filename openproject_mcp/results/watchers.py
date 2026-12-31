"""The results of the watcher tools (tools/watchers.py, #53).

A watcher is a user OpenProject notifies about a work package's changes. The
tools publish who, by ID and name; get_user has the rest. OpenProject 15-18
send every watcher and candidate as a user, always with both. No hidden
fields.
"""

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel


class Watcher(ResultModel):
    """A user who watches a work package, or who could."""

    id: int = Field(
        description="User ID: what add_work_package_watcher and "
        "remove_work_package_watcher take as user_id."
    )
    name: str = Field(description="The user's name, as OpenProject shows it.")


class WatcherList(ResultModel):
    """The users watching a work package."""

    work_package_id: int = Field(
        description="The work package they watch (a project-based ID given "
        "resolved to its numeric ID)."
    )
    items: list[Watcher] = Field(description="The watchers.")
    page: Page = Field(description="Where these watchers sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class AvailableWatcherList(ResultModel):
    """The users OpenProject proposes as new watchers of a work package."""

    work_package_id: int = Field(
        description="The work package they could watch (a project-based ID "
        "given resolved to its numeric ID)."
    )
    items: list[Watcher] = Field(description="The candidates.")
    page: Page = Field(description="Where these candidates sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class AddedWatcher(ResultModel):
    """The user add_work_package_watcher made a watcher, or who was one
    already: OpenProject's answer is the same."""

    work_package_id: int = Field(
        description="The work package the user watches (a project-based ID "
        "given resolved to its numeric ID)."
    )
    user: Ref = Field(description="The user who watches it now.")


class RemovedWatcher(ResultModel):
    """The user remove_work_package_watcher removed, or who wasn't a watcher:
    OpenProject's answer is the same."""

    work_package_id: int = Field(
        description="The work package the user doesn't watch any more (a "
        "project-based ID given resolved to its numeric ID)."
    )
    user_id: int = Field(description="ID of the user who doesn't watch it any more.")
