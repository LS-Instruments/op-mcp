"""Sprints (``api.types.Sprint``, OpenProject 17.3+) as the sprint tools'
results, and the work packages of a sprint or of a backlog as the shared
work-package items (``mapping.work_packages``).

OpenProject 17.3-18 send every sprint's ID and name, link its status as a
URN and its defining project (``definingWorkspace``), and send both dates,
null when unset, and its timestamps (sprint_representer.rb in v17.3.0 and
v18.0.1; every recorded response). The mapping is strict (#277, Q6 (a)): an
answer without one of them, or with a status link that isn't the status
URN, is an "Internal error", and none of them is null. A defining project
the API key can't see comes as the undisclosed URN, read as
``Ref(id=None, name=None)``: a sprint can be shared with other projects.
Its end date, ``finishDate``, is published as ``due_date``, as versions and
work packages name theirs (#277).
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from openproject_mcp.api.types import Collection, Sprint, WorkPackage
from openproject_mcp.mapping.base import date_of, ref_of_link
from openproject_mcp.mapping.work_packages import work_package_item
from openproject_mcp.results import Notice, Page
from openproject_mcp.results.sprints import (
    BacklogWorkPackageList,
    SprintItem,
    SprintList,
    SprintWorkPackageList,
)
from openproject_mcp.results.sprints import Sprint as SprintResult

# OpenProject 17.3+ links a sprint's status as this URN followed by its value
# (in_planning, active or completed). The link's title is translated (into the
# API user's language, else the request's Accept-Language, else the instance's
# default language), so the status is read from the href (#351).
STATUS_URN = "urn:openproject-org:api:v3:sprints:status:"

# list_sprints' notice codes (SprintList.notices).
SCAN_CAPPED = "scan_capped"
SCAN_INCOMPLETE = "scan_incomplete"


def status_of(sprint: Mapping[str, Any]) -> str | None:
    """A sprint's status, the value after the URN of ``_links.status``, as
    sent, so a value OpenProject adds later is kept; None when the link, its
    href or the value is missing, or the href isn't the status URN."""
    href = ((sprint.get("_links") or {}).get("status") or {}).get("href")
    if isinstance(href, str) and href.startswith(STATUS_URN):
        return href.removeprefix(STATUS_URN) or None
    return None


def _status(sprint: Mapping[str, Any]) -> str:
    status = status_of(sprint)
    if status is None:
        raise ValueError("a sprint without a readable status link")
    return status


def _fields(sprint: Sprint) -> dict[str, Any]:
    links = sprint.get("_links") or {}
    return {
        "id": sprint["id"],
        "name": sprint["name"],
        "status": _status(sprint),
        "project": ref_of_link(links.get("definingWorkspace")),
        "start_date": date_of(sprint.get("startDate")),
        "due_date": date_of(sprint.get("finishDate")),
    }


def sprint_item(sprint: Sprint) -> SprintItem:
    """A sprint, as list_sprints shows it."""
    return SprintItem(**_fields(sprint))


def sprint(sprint: Sprint) -> SprintResult:
    """A sprint, as get_sprint shows it."""
    return SprintResult(
        **_fields(sprint),
        created_at=datetime.fromisoformat(sprint["createdAt"]),
        updated_at=datetime.fromisoformat(sprint["updatedAt"]),
    )


def scan_notice(
    *, scanned: int, reported: int, wanted: str, total: int, capped: bool, narrow: bool
) -> Notice:
    """list_sprints' notice when its scan for a status read fewer sprints
    than OpenProject reported: ``total`` counts the matches among the
    ``scanned`` ones only, so it is a lower bound (#357). Only the cap is the
    safety limit (``capped``), and only then does narrowing to a project
    help (``narrow``: no project was given)."""
    why = "safety limit" if capped else "the server returned no more"
    hint = " Pass project_id to narrow the search." if capped and narrow else ""
    return Notice(
        code=SCAN_CAPPED if capped else SCAN_INCOMPLETE,
        field=None,
        message=f"Only the first {scanned} of {reported} sprints were checked "
        f"for status '{wanted}' ({why}); {total} of them have it.{hint}",
    )


def page_of_matches(
    offset: int, count: int, total: int, *, complete: bool, capped: bool
) -> Page:
    """The page of the sprints with the status list_sprints was asked for:
    ``count`` of the ``total`` matches from ``offset``. ``total`` counts the
    matches among the sprints scanned, so it is exact only when the scan read
    every sprint OpenProject reported (``complete``); the scan stopped at
    its safety limit when ``capped`` and not ``complete``."""
    end = offset + count
    return Page(
        offset=offset,
        count=count,
        total=total,
        total_exact=complete,
        next_offset=end if count and end < total else None,
        truncated=capped and not complete,
    )


def sprint_list(
    sprints: Sequence[Sprint],
    page: Page,
    *,
    project_id: int | None,
    status: str | None,
    notices: Sequence[Notice] = (),
) -> SprintList:
    """The page of sprints list_sprints read (``page``: from
    ``page_of_window``, or built over the sprints that have the status
    asked for), with the project and the status the call listed, which it
    publishes (``status``: the filter, one of the statuses, or None)."""
    return SprintList(
        items=[sprint_item(s) for s in sprints],
        page=page,
        notices=list(notices),
        project_id=project_id,
        status=status,
    )


def _first_page(result: Collection[WorkPackage]) -> tuple[list[WorkPackage], Page]:
    """The work packages of a list read as its first page only, and its
    page: no next offset, since the tool takes none, and ``truncated`` when
    OpenProject reports more than came back (#277, Q22 (a)). ``count`` is
    what came back, not the page size asked for (#351)."""
    elements = list((result.get("_embedded") or {}).get("elements") or [])
    count = len(elements)
    total = result.get("total", count)
    return elements, Page(
        offset=0,
        count=count,
        total=total,
        total_exact=True,
        next_offset=None,
        truncated=total > count,
    )


def sprint_work_package_list(
    result: Collection[WorkPackage], sprint_id: int, *, closed: Mapping[int, bool]
) -> SprintWorkPackageList:
    """The first page of sprint ``sprint_id``'s work packages."""
    elements, page = _first_page(result)
    return SprintWorkPackageList(
        sprint_id=sprint_id,
        items=[work_package_item(wp, closed=closed) for wp in elements],
        page=page,
        notices=[],
    )


def backlog_work_package_list(
    result: Collection[WorkPackage], project_id: int, *, closed: Mapping[int, bool]
) -> BacklogWorkPackageList:
    """The first page of project ``project_id``'s product backlog."""
    elements, page = _first_page(result)
    return BacklogWorkPackageList(
        project_id=project_id,
        items=[work_package_item(wp, closed=closed) for wp in elements],
        page=page,
        notices=[],
    )
