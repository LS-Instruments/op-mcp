"""Work packages OpenProject reschedules on its own after a write (#176).

Some writes make OpenProject move *other* work packages: creating or deleting
a follows/precedes relation, changing a work package's dates, scheduling mode,
parent or type, creating one under a parent, or deleting one. Successors move with their predecessors,
parents take their dates from their children, and a successor that loses its
last predecessor goes back to manual scheduling. The API answer to the write
shows none of it.

So the tools take a snapshot of the dates and the scheduling mode of the work
packages the write can affect, before writing (``watch``), and compare it with
the same work packages afterwards (``report``). Checked on OpenProject 17.9:
the rescheduling is done by the time the write's answer arrives.

Which work packages can move, starting from the one written (a "seed"):

- its successors (follows/precedes relations), and theirs, and so on;
- its parent and the parent's ancestors (their dates are derived);
- its children and their descendants (they move with an automatic parent);

and, for each work package reached, its successors again, its ancestors when
reached from below, its descendants when reached from above. Siblings are not
affected and are not inspected.

The search is breadth-first with a few requests per round (the work packages,
then their children and their relations at the same time; each for the whole
round at once, and none for what the tool has already read), and it
stops at ``MAX_WORK_PACKAGES`` work packages or ``MAX_ROUNDS`` rounds. The
answer then says that the list may be incomplete. Work packages the API key
can't see are not inspected either.

Only filters that exist on every supported version (15-18) are used: ``id``,
``parent`` and ``status`` on work packages, ``involved`` on relations.
"""

import asyncio
import logging
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from openproject_mcp.api.errors import NotFound, OpenProjectAPIError, ValidationError
from openproject_mcp.results import Ref
from openproject_mcp.results.rescheduling import (
    RescheduledWorkPackage,
    Rescheduling,
    ScheduleChange,
)
from openproject_mcp.services import relations as relation_queries
from openproject_mcp.services.filters import Filter, encode, status, where
from openproject_mcp.services.links import id_of_href
from openproject_mcp.utils.formatting import one_line

logger = logging.getLogger(__name__)

MAX_WORK_PACKAGES = 50
MAX_ROUNDS = 10
PAGE_SIZE = 100
# IDs per request in an ``id``/``parent``/``involved`` filter, which travels
# in the URL.
CHUNK = 50

# Directions the search follows from a work package.
SUCCESSORS = "successors"
PARENT = "parent"
CHILDREN = "children"
ALL_DIRECTIONS = frozenset({SUCCESSORS, PARENT, CHILDREN})

# update_work_package data keys that can make OpenProject reschedule others.
SCHEDULING_UPDATE_KEYS = frozenset(
    {"startDate", "dueDate", "schedule_manually", "parent_id", "type_id"}
)


@dataclass(frozen=True)
class ScheduleState:
    """What rescheduling changes on a work package."""

    subject: str
    start_date: str | None
    due_date: str | None
    date: str | None  # milestones have a single date instead of start/due
    manual: bool | None

    @classmethod
    def of(cls, wp: Mapping[str, Any]) -> ScheduleState:
        manual = wp.get("scheduleManually")
        return cls(
            subject=str(wp.get("subject") or ""),
            start_date=wp.get("startDate"),
            due_date=wp.get("dueDate"),
            date=wp.get("date"),
            manual=manual if isinstance(manual, bool) else None,
        )


@dataclass
class Watch:
    """The schedule of the work packages a write may change, before the write."""

    before: dict[int, ScheduleState] = field(default_factory=dict)
    complete: bool = True
    error: str | None = None


@dataclass
class Known:
    """What the tool has already read before the write, so ``watch`` doesn't
    read it again (all of it from before the write)."""

    # Work packages by ID.
    work_packages: Mapping[int, Mapping[str, Any]] = field(default_factory=dict)
    # Parent ID -> all its children, for the parents whose children were all read.
    children: Mapping[int, Sequence[Mapping[str, Any]]] = field(default_factory=dict)
    # Relations, complete for the work packages in ``relations_of``.
    relations: Sequence[Mapping[str, Any]] = ()
    relations_of: frozenset[int] = frozenset()


@dataclass(frozen=True)
class Change:
    work_package_id: int
    before: ScheduleState
    after: ScheduleState


# --- filters ----------------------------------------------------------------


def by_ids(ids: Sequence[int]) -> list[Filter]:
    """These work packages, in any status (open or closed)."""
    return [where("id", "=", ids), status(False)]


def children_of(ids: Sequence[int]) -> list[Filter]:
    """The direct children of these work packages, in any status."""
    return [where("parent", "=", ids), status(False)]


# --- reading ----------------------------------------------------------------


def chunks(ids: Sequence[int], size: int = CHUNK) -> Iterator[list[int]]:
    for start in range(0, len(ids), size):
        yield list(ids[start : start + size])


def _elements(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    return list((result.get("_embedded") or {}).get("elements") or [])


def _parent_id(wp: Mapping[str, Any]) -> int | None:
    return id_of_href(((wp.get("_links") or {}).get("parent") or {}).get("href"))


async def fetch(client: Any, ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    """The work packages with these IDs that exist and are visible.

    One request per CHUNK IDs. OpenProject rejects an ``id`` filter naming a
    work package that doesn't exist or isn't visible (400 "Id filter has
    invalid values", 17.9); that chunk is then read one by one, skipping the
    missing ones.
    """
    found: dict[int, dict[str, Any]] = {}
    for chunk in chunks(sorted(set(ids))):
        try:
            result = await client.get_work_packages(
                filters=encode(by_ids(chunk)), page_size=PAGE_SIZE
            )
            elements = _elements(result)
        except ValidationError:
            elements = []
            for wp_id in chunk:
                try:
                    elements.append(await client.get_work_package(wp_id))
                except NotFound:
                    continue
                except OpenProjectAPIError as exc:  # 403: not visible
                    if exc.status != 403:
                        raise
        for wp in elements:
            if isinstance(wp.get("id"), int):
                found[wp["id"]] = wp
    return found


async def children(
    client: Any, parent_ids: Sequence[int], limit: int
) -> tuple[list[dict[str, Any]], bool]:
    """The direct children of these work packages, at most ``limit``.

    Returns the children and whether all of them were read.
    """
    found: list[dict[str, Any]] = []
    groups = list(chunks(sorted(set(parent_ids))))
    for index, chunk in enumerate(groups):
        page = 1
        read = 0
        while True:
            result = await client.get_work_packages(
                filters=encode(children_of(chunk)), offset=page, page_size=PAGE_SIZE
            )
            batch = _elements(result)
            found.extend(batch)
            read += len(batch)
            # Count what came back: the server may send fewer than PAGE_SIZE
            # per page (its maximum page size is a setting).
            more = bool(batch) and read < result.get("total", read)
            if len(found) > limit or (
                len(found) == limit and (more or index < len(groups) - 1)
            ):
                return found[:limit], False
            if not more:
                break
            page += 1
    return found, True


async def relations_of(client: Any, ids: Sequence[int]) -> list[dict[str, Any]]:
    """Every relation from or to any of these work packages."""
    found: dict[Any, dict[str, Any]] = {}
    for chunk in chunks(sorted(set(ids))):
        result = await client.list_work_package_relations(
            encode(relation_queries.involving_any(chunk))
        )
        for rel in _elements(result):
            found[rel.get("id", id(rel))] = rel
    return list(found.values())


# --- watch and report -------------------------------------------------------


async def _children_known(
    client: Any, parent_ids: Sequence[int], limit: int, known: Known
) -> tuple[list[Mapping[str, Any]], bool]:
    """``children``, taking those already read from ``known``."""
    kids = [kid for i in parent_ids if i in known.children for kid in known.children[i]]
    rest = [i for i in parent_ids if i not in known.children]
    all_read = True
    if rest:
        more, all_read = await children(client, rest, max(limit - len(kids), 1))
        kids += more
    if len(kids) > limit:
        return kids[:limit], False
    return kids, all_read


async def _relations_known(
    client: Any, ids: set[int], known: Known
) -> list[Mapping[str, Any]]:
    """``relations_of``, taking those already read from ``known``."""
    have = ids & known.relations_of
    found: dict[Any, Mapping[str, Any]] = {}
    for rel in known.relations:
        ends = {
            relation_queries.end(rel, "from")[0],
            relation_queries.end(rel, "to")[0],
        }
        if ends & have:
            found[rel.get("id", id(rel))] = rel
    rest = sorted(ids - have)
    if rest:
        for rel in await relations_of(client, rest):
            found[rel.get("id", id(rel))] = rel
    return list(found.values())


async def _fetch_known(
    client: Any, ids: Sequence[int], known: Known
) -> dict[int, Mapping[str, Any]]:
    """``fetch``, taking the work packages already read from ``known``."""
    found: dict[int, Mapping[str, Any]] = {
        i: known.work_packages[i] for i in ids if i in known.work_packages
    }
    rest = [i for i in ids if i not in found]
    if rest:
        found.update(await fetch(client, rest))
    return found


async def _search(
    client: Any, start: Mapping[int, frozenset[str]], watch: Watch, known: Known
) -> None:
    pending: dict[int, set[str]] = {i: set(d) for i, d in start.items()}
    expanded: dict[int, set[str]] = {}
    work_packages: dict[int, Mapping[str, Any]] = {}
    rounds = 0

    while pending:
        if rounds >= MAX_ROUNDS:
            # Still watch the work packages found last, without searching on.
            watch.complete = False
            room = MAX_WORK_PACKAGES - len(work_packages)
            last = [i for i in pending if i not in work_packages][: max(room, 0)]
            work_packages.update(await _fetch_known(client, last, known))
            break
        rounds += 1

        missing = [i for i in pending if i not in work_packages]
        room = MAX_WORK_PACKAGES - len(work_packages)
        if len(missing) > room:
            watch.complete = False
            missing = missing[: max(room, 0)]
        work_packages.update(await _fetch_known(client, missing, known))

        layer: dict[int, set[str]] = {}
        for wp_id, directions in pending.items():
            todo = directions - expanded.get(wp_id, set())
            if wp_id in work_packages and todo:
                layer[wp_id] = todo
                expanded.setdefault(wp_id, set()).update(todo)
        found: dict[int, set[str]] = {}

        for wp_id, todo in layer.items():
            parent = _parent_id(work_packages[wp_id]) if PARENT in todo else None
            if parent is not None:
                found.setdefault(parent, set()).update({PARENT, SUCCESSORS})

        # The children and the relations of a round don't depend on each
        # other: read them at the same time.
        down = [i for i, todo in layer.items() if CHILDREN in todo]
        ahead = {i for i, todo in layer.items() if SUCCESSORS in todo}
        room = MAX_WORK_PACKAGES - len(work_packages)
        (kids, all_read), relations = await asyncio.gather(
            _children_known(client, down, max(room, 1), known)
            if down
            else _nothing_down(),
            _relations_known(client, ahead, known) if ahead else _no_relations(),
        )

        if not all_read:
            watch.complete = False
        for kid in kids:
            if isinstance(kid.get("id"), int):
                work_packages.setdefault(kid["id"], kid)
                found.setdefault(kid["id"], set()).update({CHILDREN, SUCCESSORS})

        for rel in relations:
            follower = relation_queries.successor(rel)
            if follower is not None and relation_queries.predecessor(rel) in ahead:
                found.setdefault(follower, set()).update(ALL_DIRECTIONS)

        pending = {}
        for wp_id, directions in found.items():
            todo = directions - expanded.get(wp_id, set())
            if todo:
                pending[wp_id] = todo

    watch.before = {i: ScheduleState.of(wp) for i, wp in work_packages.items()}


async def _nothing_down() -> tuple[list[Mapping[str, Any]], bool]:
    return [], True


async def _no_relations() -> list[Mapping[str, Any]]:
    return []


async def watch(
    client: Any,
    around: Iterable[int],
    new_parents: Iterable[int] = (),
    known: Known | None = None,
) -> Watch:
    """Snapshot the schedule of the work packages a write to ``around`` can move.

    ``new_parents`` are work packages that only gain a child (the new parent
    in an update): their ancestors and successors are watched, not their
    other children. ``known`` is what the tool has already read, so it isn't
    read again. Never raises: a failed read is kept in ``Watch.error``, so
    the write itself goes ahead as before.
    """
    start: dict[int, frozenset[str]] = {}
    for wp_id in new_parents:
        start[wp_id] = frozenset({PARENT, SUCCESSORS})
    for wp_id in around:
        start[wp_id] = ALL_DIRECTIONS
    result = Watch()
    try:
        await _search(client, start, result, known or Known())
    except Exception as exc:  # reported in the answer, never fails the write
        logger.warning("could not read the schedule before writing: %s", exc)
        result.error = str(exc) or type(exc).__name__
    return result


async def watch_update(
    client: Any,
    work_package_id: int,
    data: Mapping[str, Any],
    current: Mapping[str, Any] | None = None,
) -> Watch | None:
    """``watch`` for an update_work_package call, or None if its changes
    can't move other work packages. ``current`` is the work package as the
    tool has just read it."""
    if not SCHEDULING_UPDATE_KEYS & set(data):
        return None
    parent = data.get("parent_id")
    known = Known(work_packages={work_package_id: current} if current else {})
    return await watch(
        client,
        [work_package_id],
        [parent] if isinstance(parent, int) else [],
        known,
    )


async def watch_create(client: Any, parent_id: int | None) -> Watch | None:
    """``watch`` for create_work_package: a new child can make OpenProject
    reschedule its parent, the parent's ancestors and their successors (a
    parent scheduled automatically takes its dates from its children, and
    newer versions can switch a manual parent to automatic). None without a
    parent: a new work package has no relations yet, so nothing else moves,
    and nothing is read."""
    return None if parent_id is None else await watch(client, [], [parent_id])


async def watch_relation(
    client: Any, kind: str, from_id: int, to_id: int
) -> Watch | None:
    """``watch`` for creating a relation "from_id <kind> to_id": its successor
    can move. None for the types that don't schedule (all but follows and
    precedes)."""
    follower = {"follows": from_id, "precedes": to_id}.get(kind)
    return None if follower is None else await watch(client, [follower])


async def watch_existing_relation(client: Any, relation_id: int) -> Watch | None:
    """``watch`` for deleting or changing the lag of a stored relation."""
    try:
        relation = await client.get_work_package_relation(relation_id)
        follower = (
            relation_queries.successor(relation)
            if isinstance(relation, Mapping)
            else None
        )
    except Exception as exc:
        logger.warning("could not read relation %s: %s", relation_id, exc)
        return Watch(error=str(exc) or type(exc).__name__)
    return None if follower is None else await watch(client, [follower])


async def changes(
    client: Any, watched: Watch, exclude: Iterable[int] = ()
) -> list[Change]:
    """The watched work packages whose schedule differs now, by ID.

    Work packages that no longer exist (deleted with the write) are skipped.
    """
    skip = set(exclude)
    ids = [i for i in watched.before if i not in skip]
    now = await fetch(client, ids)
    found = []
    for wp_id in sorted(now):
        after = ScheduleState.of(now[wp_id])
        before = watched.before[wp_id]
        if describe(before, after):
            found.append(Change(wp_id, before, after))
    return found


def _value(value: str | None) -> str:
    return "none" if value is None else value


def _mode(manual: bool | None) -> str:
    if manual is None:
        return "unknown"
    return "manual" if manual else "automatic"


def describe(before: ScheduleState, after: ScheduleState) -> str:
    """What changed, e.g. "startDate 2027-01-11 → 2027-02-08, scheduling
    manual → automatic"; "" when nothing did."""
    parts = []
    for label, old, new in (
        ("startDate", before.start_date, after.start_date),
        ("dueDate", before.due_date, after.due_date),
        ("date", before.date, after.date),
    ):
        if old != new:
            parts.append(f"{label} {_value(old)} → {_value(new)}")
    if before.manual != after.manual:
        parts.append(f"scheduling {_mode(before.manual)} → {_mode(after.manual)}")
    return ", ".join(parts)


INCOMPLETE = (
    "The check stopped at its limit of {limit} work packages or {rounds} "
    "steps along the dependencies, so work packages further along may have "
    "changed too: check them with get_work_package."
)


def format_report(found: Sequence[Change], checked: int, complete: bool) -> str:
    """The answer's section on the other work packages whose schedule
    (dates or scheduling mode) OpenProject changed."""
    note = (
        ""
        if complete
        else "  " + INCOMPLETE.format(limit=MAX_WORK_PACKAGES, rounds=MAX_ROUNDS) + "\n"
    )
    if not found:
        if checked == 0:
            return (
                "\nNo other work package's schedule changed: none depend on "
                "it through follows/precedes relations or the hierarchy.\n"
            )
        noun = "work package" if checked == 1 else "work packages"
        text = (
            "\nNo other work package's schedule changed "
            f"({checked} related {noun} checked).\n"
        )
        return text + note
    noun = "work package" if len(found) == 1 else "work packages"
    text = f"\n🔁 OpenProject also changed the schedule of {len(found)} {noun}:\n"
    for change in found:
        # The subject on one line, so a line break in it can't start a line
        # that reads as another work package (#423).
        text += (
            f"  - #{change.work_package_id} {one_line(change.after.subject)}: "
            f"{describe(change.before, change.after)}\n"
        )
    return text + note


async def _compare(
    client: Any, watched: Watch, skip: set[int]
) -> tuple[list[Change], str | None]:
    """The watched work packages whose schedule changed, and why they
    couldn't be compared (None when they were). Never raises."""
    if watched.error is not None:
        return [], watched.error
    try:
        return await changes(client, watched, skip), None
    except Exception as exc:
        logger.warning("could not read the schedule after writing: %s", exc)
        return [], str(exc) or type(exc).__name__


async def report(
    client: Any, watched: Watch | None, exclude: Iterable[int] = ()
) -> str:
    """Compare after the write and describe the result; "" without a watch.

    Never raises: the write has already happened, so a failed check is
    reported as a warning, not as a failure of the tool. The text the writes
    wrote before they returned result models (#277), which the byte-identity
    tests compare presentation/rescheduling.py with; the writes publish
    ``outcome``.
    """
    if watched is None:
        return ""
    skip = set(exclude)
    found, error = await _compare(client, watched, skip)
    if error is not None:
        return (
            "\n⚠️ Could not check whether OpenProject changed the schedule of "
            f"other work packages ({error}).\n"
        )
    checked = len([i for i in watched.before if i not in skip])
    return format_report(found, checked, watched.complete)


def _day(value: str | None) -> date | None:
    """A date as OpenProject sends it ("2027-01-11"); None for none."""
    return None if value is None else date.fromisoformat(value)


def schedule_changes(
    before: ScheduleState, after: ScheduleState
) -> list[ScheduleChange]:
    """What ``describe`` says changed, as values: the dates, then the
    scheduling mode (``schedule_manually``: true for manual)."""
    found = [
        ScheduleChange(field=name, before=_day(old), after=_day(new))
        for name, old, new in (
            ("start_date", before.start_date, after.start_date),
            ("due_date", before.due_date, after.due_date),
            ("date", before.date, after.date),
        )
        if old != new
    ]
    if before.manual != after.manual:
        found.append(
            ScheduleChange(
                field="schedule_manually", before=before.manual, after=after.manual
            )
        )
    return found


def _rescheduled(change: Change) -> RescheduledWorkPackage:
    return RescheduledWorkPackage(
        work_package=Ref(id=change.work_package_id, name=change.after.subject or None),
        changes=schedule_changes(change.before, change.after),
    )


def _unchecked(error: str) -> Rescheduling:
    return Rescheduling(work_packages=[], checked=None, complete=False, error=error)


async def outcome(
    client: Any, watched: Watch | None, exclude: Iterable[int] = ()
) -> Rescheduling | None:
    """``report``'s facts as the result a write publishes (ADR 0002, part
    2): the work packages OpenProject rescheduled, how many were checked,
    whether the check reached its end, or why it failed. None without a
    watch: the write can't move other work packages, and nothing was
    checked.

    Never raises, as ``report``: a date that doesn't read as one (OpenProject
    15-18 send ISO dates only) is reported as a failed check.
    """
    if watched is None:
        return None
    skip = set(exclude)
    found, error = await _compare(client, watched, skip)
    if error is not None:
        return _unchecked(error)
    try:
        moved = [_rescheduled(change) for change in found]
    except ValueError as exc:
        logger.warning("could not read a rescheduled date: %s", exc)
        return _unchecked(str(exc) or type(exc).__name__)
    return Rescheduling(
        work_packages=moved,
        checked=len([i for i in watched.before if i not in skip]),
        complete=watched.complete,
        error=None,
    )
