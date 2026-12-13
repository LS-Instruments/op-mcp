"""Time entries (``api.types.TimeEntry``) and time entry activities as the
time-entries tools' results.

OpenProject 15-18 send every time entry's ID, date (``spentOn``, validated
present), hours (null while its timer runs), whether its timer runs
(``ongoing``), project link (validated present) and user link (validated
present, and linked always: a deleted user's time is reassigned to the
Deleted user) (time_entry.rb, time_entry_representer.rb; every recorded
response). The mapping is strict, so an answer without the ID, the date,
``ongoing``, the project or the user, or with hours that don't read as a
finite duration (``hours_of``), is an "Internal error" (#277, Q6), and the
project and the user are never null. The activity is optional, and so is
the work package: on 15 time can be logged on the project alone
(base_contract.rb checks the work package only when one is set), and from
16 on the work package is the entity, which may be a meeting. Both may be
null.

An entry's project, work package, user and activity come from its links,
not from what a write's answer also embeds: a list embeds nothing (15-18),
and the links' titles are the embedded resources' names.
"""

from collections.abc import Mapping, Sequence
from fractions import Fraction
from typing import Any

from openproject_mcp.api.types import Collection, TimeEntry, TimeEntryActivity
from openproject_mcp.mapping.base import (
    UNDISCLOSED,
    date_of,
    exact_hours_of,
    hours_of,
    page_of_fetch_all,
    page_of_list,
    ref_of_link,
)
from openproject_mcp.results import Ref
from openproject_mcp.results.time_entries import (
    CreatedTimeEntry,
    DeletedTimeEntry,
    TimeEntryActivityList,
    TimeEntryList,
    UpdatedTimeEntry,
)
from openproject_mcp.results.time_entries import TimeEntry as TimeEntryResult
from openproject_mcp.results.time_entries import (
    TimeEntryActivity as TimeEntryActivityResult,
)


def _ref(link: Mapping[str, Any] | None) -> Ref | None:
    """The resource ``link`` points to, as ``ref_of_link`` reads it, except
    a link whose href neither is the undisclosed URN nor ends in an ID and
    that has no title: it names nothing, so it is none (null), not one the
    API key can't see. OpenProject doesn't send one."""
    ref = ref_of_link(link)
    if (
        ref is not None
        and ref.id is None
        and ref.name is None
        and (link or {}).get("href") != UNDISCLOSED
    ):
        return None
    return ref


def _work_package_link(links: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The link to the work package the time is logged on: ``workPackage``,
    or, without it, the ``entity`` (16+) when that is a work package."""
    work_package = links.get("workPackage")
    entity = links.get("entity") or {}
    # 16+ deprecate workPackage for entity, which may be a meeting instead:
    # the path segment before the ID says which ("/api/v3/work_packages/38").
    kind = str(entity.get("href") or "").rstrip("/").rsplit("/", 2)[-2:-1]
    if work_package is None and kind == ["work_packages"]:
        return entity
    return work_package


def _fields(entry: TimeEntry) -> dict[str, Any]:
    """The fields of ``TimeEntry``. OpenProject sends "" for an entry
    without a comment, which is null here."""
    links = entry.get("_links") or {}
    return {
        "id": entry["id"],
        "hours": hours_of(entry.get("hours")),
        "ongoing": entry["ongoing"],
        "spent_on": date_of(entry["spentOn"]),
        "project": _ref(links.get("project")),
        "work_package": _ref(_work_package_link(links)),
        "user": _ref(links.get("user")),
        "activity": _ref(links.get("activity")),
        "comment": (entry.get("comment") or {}).get("raw") or None,
    }


def time_entry(entry: TimeEntry) -> TimeEntryResult:
    """A time entry, as list_time_entries shows it."""
    return TimeEntryResult(**_fields(entry))


def time_entry_list(result: Collection[TimeEntry]) -> TimeEntryList:
    """The time entries list_time_entries read: the whole list, up to the
    client's safety limit, with their hours added up.

    The total is the float nearest the exact sum of the durations
    (``exact_hours_of``), each entry's hours being the float nearest its
    own, so the two follow one rule and the total carries no float noise
    ("PT6M" and "PT12M" make 0.3, not 0.30000000000000004). An entry whose
    timer is running counts as 0."""
    elements = (result.get("_embedded") or {}).get("elements") or []
    items = [time_entry(element) for element in elements]
    total = sum(
        (exact_hours_of(element.get("hours")) or Fraction(0) for element in elements),
        Fraction(0),
    )
    return TimeEntryList(
        items=items,
        total_hours=float(total),
        page=page_of_fetch_all(result),
        notices=[],
    )


def created_time_entry(entry: TimeEntry) -> CreatedTimeEntry:
    """The time entry create_time_entry logged, as OpenProject returned it."""
    return CreatedTimeEntry(**_fields(entry))


def updated_time_entry(entry: TimeEntry) -> UpdatedTimeEntry:
    """The time entry update_time_entry changed, as OpenProject returned it."""
    return UpdatedTimeEntry(**_fields(entry))


def deleted_time_entry(time_entry_id: int) -> DeletedTimeEntry:
    """The time entry delete_time_entry deleted."""
    return DeletedTimeEntry(id=time_entry_id)


def activity(activity: TimeEntryActivity) -> TimeEntryActivityResult:
    """An activity the time entry form allows. OpenProject 15-18 send its ID,
    name and whether it is the default (``default``;
    time_entries_activity_representer.rb, every recorded form)."""
    return TimeEntryActivityResult(
        id=activity["id"], name=activity["name"], is_default=activity["default"]
    )


def activity_list(
    activities: Sequence[TimeEntryActivity],
    work_package_id: int | None,
    project_id: int | None,
) -> TimeEntryActivityList:
    """The activities list_time_entry_activities read for work package
    ``work_package_id`` or, without one, in project ``project_id``: the
    whole list, which OpenProject doesn't page."""
    items = [activity(element) for element in activities]
    return TimeEntryActivityList(
        work_package_id=work_package_id,
        # The work package takes precedence: the project isn't used then.
        project_id=None if work_package_id is not None else project_id,
        items=items,
        page=page_of_list(items),
        notices=[],
    )
