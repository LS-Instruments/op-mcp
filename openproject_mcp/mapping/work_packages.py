"""Work packages (``api.types.WorkPackage``) as the work-package read tools'
results, and the shared item every list of work packages shows.

OpenProject 15-18 send every work package's ID and subject, and link its
type, status and priority, each titled with its name; a single work package
(GET /work_packages/{id}) also embeds them, with its project, and sends its
scheduling mode, lock version and timestamps (work_package_representer.rb;
every recorded response). The mapping is strict (#277, Q6 (a)): an answer
without one of them is an "Internal error", and none of them is null.

A list's work packages embed nothing (15-18), so a type, status or priority
is read from its link; where a response embeds it, as a single work package
does, the embedded resource's ID and name are read first, as 1.x's text read
the name. Nothing else of it is kept: whether a listed work package's status
is closed comes from the status's name (presentation/work_packages.py), as
1.x's lists read it for a linked status. 1.x's lists took an embedded
status's isClosed instead, but no list collection of OpenProject 15-18
embeds one (every recorded collection, the sprint and backlog ones
included), so no real answer's text differs. A work
package's assignee and parent are always read from their links: a link
without an href is none (OpenProject marks "unassigned" and "top-level" so,
and a parent the API key can't see too).
"""

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any, Literal

from openproject_mcp.api.types import Collection, WorkPackage
from openproject_mcp.mapping.base import (
    date_of,
    id_of_href,
    page_of_window,
    ref_of_link,
)
from openproject_mcp.results import Notice, Page, Ref
from openproject_mcp.results.work_packages import (
    ProjectRef,
    WorkPackageItem,
    WorkPackageList,
    WorkPackageListItem,
    WorkPackageSearchList,
)
from openproject_mcp.results.work_packages import WorkPackage as WorkPackageResult

# list_work_packages' notice codes (WorkPackageList.notices).
PROGRESS_UNSET = "progress_unset"
SCAN_CAPPED = "scan_capped"

# OpenProject's percentageDone filter (>=, <=) never matches a work package
# whose progress is not set (null; the default on 15+ until someone sets it),
# not even for 0-100 (#192). Its filters are AND-combined, so "null or at
# least N" can't be asked for; the answer says so instead.
UNSET_PROGRESS = Notice(
    code=PROGRESS_UNSET,
    field=None,
    message="Work packages whose progress is not set are not included: "
    "OpenProject's filter leaves them out. List without percentage_done_min "
    "and percentage_done_max to see them too.",
)


def scan_capped(
    *,
    scanned: int,
    server_total: int,
    total: int,
    no_parent_only: bool,
    percentage_range: bool,
) -> Notice:
    """list_work_packages' notice when the scan for the conditions
    OpenProject can't apply ("no parent", the maximum of a percentage range)
    stopped at its safety limit: ``scanned`` of the ``server_total`` work
    packages OpenProject matched were checked, and ``total`` passed."""
    checked = " and ".join(
        what
        for what, used in (
            ("for a parent", no_parent_only),
            ("against percentage_done_max", percentage_range),
        )
        if used
    )
    kind = " ".join(
        part
        for part, used in (
            ("top-level ones", no_parent_only),
            ("in the percentage range", percentage_range),
        )
        if used
    )
    return Notice(
        code=SCAN_CAPPED,
        field=None,
        message=f"Only the first {scanned} of {server_total} matching work "
        f"packages were checked {checked} (safety limit), so there are at "
        f"least {total} {kind}. Narrow the other filters (project_id, "
        "type_ids, ...) to see them all.",
    )


def is_milestone(wp: Mapping[str, Any]) -> bool:
    """Whether a work package is a milestone: it has a single ``date``
    instead of ``startDate``/``dueDate`` (OpenProject 15-18 render one or the
    other), or the embedded type says so."""
    if "date" in wp and "startDate" not in wp and "dueDate" not in wp:
        return True
    work_type = (wp.get("_embedded") or {}).get("type") or {}
    return bool(work_type.get("isMilestone"))


def _dates(wp: Mapping[str, Any]) -> tuple[date | None, date | None]:
    """(start, due): a milestone's one date as both (#277, Q19 (a))."""
    if is_milestone(wp):
        day = date_of(wp.get("date"))
        return day, day
    return date_of(wp.get("startDate")), date_of(wp.get("dueDate"))


def _named(wp: Mapping[str, Any], name: str) -> Ref | None:
    """The type, status or priority: the embedded resource when it has a
    name, else the link; None when neither is there."""
    embedded = ((wp.get("_embedded") or {}).get(name)) or {}
    if isinstance(embedded, Mapping) and embedded.get("name"):
        return Ref(id=embedded.get("id"), name=embedded["name"])
    return ref_of_link((wp.get("_links") or {}).get(name))


def display_id(wp: Mapping[str, Any]) -> str | None:
    """``displayId`` as OpenProject sends it (17.4+); None before."""
    value = wp.get("displayId")
    return None if value is None else str(value)


def _item_fields(wp: Mapping[str, Any]) -> dict[str, Any]:
    links = wp.get("_links") or {}
    start, due = _dates(wp)
    return {
        "id": wp["id"],
        "display_id": display_id(wp),
        "subject": wp["subject"],
        "type": _named(wp, "type"),
        "status": _named(wp, "status"),
        "priority": _named(wp, "priority"),
        "assignee": ref_of_link(links.get("assignee")),
        "parent": ref_of_link(links.get("parent")),
        "start_date": start,
        "due_date": due,
        "is_milestone": is_milestone(wp),
        "percentage_done": wp.get("percentageDone"),
    }


def work_package_item(wp: WorkPackage) -> WorkPackageItem:
    """A work package, as a list shows it."""
    return WorkPackageItem(**_item_fields(wp))


# Which days list_work_packages counts: since the due date (overdue_only),
# until it (due_within_days), or none.
Days = Literal["overdue", "left"] | None


def listed_work_package(
    wp: WorkPackage, *, days: Days = None, today: date | None = None
) -> WorkPackageListItem:
    """A work package, as list_work_packages shows it: with ``days``, the
    days since its due date ("overdue") or until it ("left"), counted from
    ``today``, when it has one."""
    fields = _item_fields(wp)
    due = fields["due_date"]
    overdue = left = None
    if days is not None and due is not None and today is not None:
        if days == "overdue":
            overdue = (today - due).days
        else:
            left = (due - today).days
    return WorkPackageListItem(**fields, days_overdue=overdue, days_left=left)


def work_package_list(
    work_packages: Sequence[WorkPackage],
    page: Page,
    *,
    days: Days = None,
    today: date | None = None,
    notices: Sequence[Notice] = (),
) -> WorkPackageList:
    """The page of work packages list_work_packages read (``page``: from
    ``page_of_window``, or ``page_of_matching_window`` when op-mcp applied a
    condition itself)."""
    return WorkPackageList(
        items=[listed_work_package(wp, days=days, today=today) for wp in work_packages],
        page=page,
        notices=list(notices),
    )


def _elements(result: Collection[WorkPackage]) -> list[WorkPackage]:
    return list((result.get("_embedded") or {}).get("elements") or [])


def work_package_search_list(
    result: Collection[WorkPackage],
    offset: int,
    *,
    query: str,
    project_id: int | None,
    active_only: bool,
) -> WorkPackageSearchList:
    """The page search_work_packages read from ``offset`` (``fetch_window``),
    with the call's query, project and open-only flag, which its text
    echoes (hidden: #277, Q1 (a))."""
    return WorkPackageSearchList(
        items=[work_package_item(wp) for wp in _elements(result)],
        page=page_of_window(result, offset),
        notices=[],
        query_given=query,
        project_id_given=project_id,
        active_only_given=active_only,
    )


def version_refs(links: Mapping[str, Any]) -> list[Ref]:
    """A work package's versions, each once: the ``version`` link, up to
    OpenProject 17.6, and ``targetVersions``, a list, which 17.7 adds next to
    it and which from 17.8 replaces it while the work_package_multiple_versions
    setting is on, its default; with the setting off ``version`` repeats the
    first of the list (#161, #350)."""
    seen: set[str] = set()
    found = []
    for link in [links.get("version"), *(links.get("targetVersions") or [])]:
        if isinstance(link, Mapping) and link.get("href") and link["href"] not in seen:
            seen.add(link["href"])
            found.append(
                Ref(id=id_of_href(link["href"]), name=link.get("title") or None)
            )
    return found


def _project(wp: Mapping[str, Any]) -> ProjectRef | None:
    """The project: embedded with its identifier, as a single work package
    sends it; else from its link, without one; None without either, which
    the model refuses."""
    embedded = (wp.get("_embedded") or {}).get("project")
    if isinstance(embedded, Mapping):
        return ProjectRef(
            id=embedded.get("id"),
            name=embedded.get("name") or None,
            identifier=embedded.get("identifier") or None,
        )
    ref = ref_of_link((wp.get("_links") or {}).get("project"))
    if ref is None:
        return None
    return ProjectRef(id=ref.id, name=ref.name, identifier=None)


def _description(wp: Mapping[str, Any]) -> str | None:
    """The raw Markdown of the description; None for none or ""."""
    description = wp.get("description")
    raw = description.get("raw") if isinstance(description, Mapping) else description
    return str(raw) if raw else None


def work_package(wp: WorkPackage) -> WorkPackageResult:
    """A work package in full, as get_work_package shows it."""
    links = wp.get("_links") or {}
    fields = _item_fields(wp)
    return WorkPackageResult(
        id=fields["id"],
        display_id=fields["display_id"],
        subject=fields["subject"],
        description=_description(wp),
        type=fields["type"],
        status=fields["status"],
        priority=fields["priority"],
        project=_project(wp),  # type: ignore[arg-type]  # None: refused
        assignee=fields["assignee"],
        parent=fields["parent"],
        versions=version_refs(links),
        start_date=fields["start_date"],
        due_date=fields["due_date"],
        is_milestone=fields["is_milestone"],
        schedule_manually=wp["scheduleManually"],
        percentage_done=fields["percentage_done"],
        lock_version=wp["lockVersion"],
        created_at=datetime.fromisoformat(wp["createdAt"]),
        updated_at=datetime.fromisoformat(wp["updatedAt"]),
    )
