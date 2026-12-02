"""What OpenProject deletes along with a work package (#177).

Deleting a work package also deletes its whole subtree (children,
grandchildren, ...), every relation of those work packages, and the time
logged on them (checked on OpenProject 17.9). The API answer to the delete
is empty, so ``collect`` reads all of that before deleting, and
``format_deleted`` lists it in the answer afterwards, with the work packages
outside the subtree that lose a predecessor or a successor.

Uses the same version-independent queries as services/rescheduling.py, and
compat for the time entry filter (it differs between 14-15 and 16+).
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from openproject_mcp import compat
from openproject_mcp.services import relations as relation_queries
from openproject_mcp.services import rescheduling
from openproject_mcp.utils.durations import hours_to_float

logger = logging.getLogger(__name__)

MAX_DESCENDANTS = 200
# Lines listed per section; the rest is counted.
MAX_LISTED = 25


@dataclass
class Subtree:
    """A work package and what goes with it, read before deleting it."""

    root: int
    # (ID, subject) of every descendant, level by level.
    descendants: list[tuple[int, str]] = field(default_factory=list)
    complete: bool = True
    # Relations between a work package of the subtree and one outside it.
    outside_relations: list[dict[str, Any]] = field(default_factory=list)
    inside_relations: int = 0
    time_entries: int = 0
    hours: float = 0.0
    error: str | None = None

    @property
    def ids(self) -> set[int]:
        return {self.root, *(wp_id for wp_id, _ in self.descendants)}


async def _descendants(client: Any, root: int, found: Subtree) -> None:
    level = [root]
    while level:
        room = MAX_DESCENDANTS - len(found.descendants)
        kids, all_read = await rescheduling.children(client, level, max(room, 1))
        kids = [k for k in kids if isinstance(k.get("id"), int)]
        if not all_read or len(kids) > room:
            found.complete = False
            kids = kids[: max(room, 0)]
        found.descendants.extend((k["id"], str(k.get("subject") or "")) for k in kids)
        if not found.complete:
            return
        level = [k["id"] for k in kids]


async def _time(client: Any, ids: Sequence[int], found: Subtree) -> None:
    for chunk in rescheduling.chunks(sorted(ids)):
        result = await compat.get_time_entries_for_work_packages(client, chunk, [])
        entries = (result.get("_embedded") or {}).get("elements") or []
        found.time_entries += int(result.get("total") or len(entries))
        found.hours += sum(hours_to_float(e.get("hours")) for e in entries)


async def collect(client: Any, work_package_id: int) -> Subtree:
    """Read the subtree of a work package, its relations and logged time.

    Never raises: a failed read is kept in ``Subtree.error``, and the delete
    goes ahead as before.
    """
    found = Subtree(work_package_id)
    try:
        await _descendants(client, work_package_id, found)
        inside = found.ids
        for rel in await rescheduling.relations_of(client, sorted(inside)):
            ends = {
                relation_queries.end(rel, "from")[0],
                relation_queries.end(rel, "to")[0],
            }
            if ends <= inside:
                found.inside_relations += 1
            else:
                found.outside_relations.append(rel)
        found.outside_relations.sort(key=lambda rel: str(rel.get("id")).zfill(12))
        await _time(client, sorted(inside), found)
    except Exception as exc:  # reported in the answer, never stops the delete
        logger.warning("could not read what goes with #%s: %s", work_package_id, exc)
        found.error = str(exc) or type(exc).__name__
    return found


def _label(relation: Mapping[str, Any], side: relation_queries.Side) -> str:
    wp_id, subject = relation_queries.end(relation, side)
    return f"#{wp_id} {subject}" if subject else f"#{wp_id}"


def _label_of(relation: Mapping[str, Any], wp_id: int) -> str:
    side: relation_queries.Side = (
        "from" if relation_queries.end(relation, "from")[0] == wp_id else "to"
    )
    return _label(relation, side)


def _listed(lines: list[str], indent: str) -> str:
    text = "".join(f"{indent}- {line}\n" for line in lines[:MAX_LISTED])
    if len(lines) > MAX_LISTED:
        text += f"{indent}- … and {len(lines) - MAX_LISTED} more\n"
    return text


def _hours(hours: float) -> str:
    return f"{round(hours, 2):g} h"


def format_deleted(found: Subtree) -> str:
    """The answer's section on what was deleted along with the work package."""
    if found.error is not None:
        return (
            "\n⚠️ Could not list what was deleted with it (child work packages, "
            f"relations, logged time): {found.error}\n"
        )
    # Without descendants there are no relations inside the subtree either.
    if not (found.descendants or found.outside_relations or found.time_entries):
        return (
            "\nNothing else was deleted with it: it had no child work packages, "
            "no relations and no logged time.\n"
        )

    text = "\nDeleted with it:\n"
    if found.descendants:
        count = len(found.descendants)
        noun = "work package" if count == 1 else "work packages"
        prefix = "" if found.complete else "at least "
        text += f"  - {prefix}{count} descendant {noun} (its whole subtree):\n"
        text += _listed([f"#{i} {subject}" for i, subject in found.descendants], "    ")
        if not found.complete:
            text += (
                f"    (listing stopped at {MAX_DESCENDANTS}; the relations and "
                "time below are those of the work packages listed)\n"
            )
    if found.outside_relations:
        count = len(found.outside_relations)
        noun = "relation" if count == 1 else "relations"
        text += f"  - {count} {noun} to work packages outside it:\n"
        text += _listed(
            [
                f"#{rel.get('id')}: {_label(rel, 'from')} {rel.get('type')} "
                f"{_label(rel, 'to')}"
                for rel in found.outside_relations
            ],
            "    ",
        )
    if found.inside_relations:
        noun = "relation" if found.inside_relations == 1 else "relations"
        text += (
            f"  - {found.inside_relations} {noun} between the deleted work packages\n"
        )
    if found.time_entries:
        noun = "entry" if found.time_entries == 1 else "entries"
        text += (
            f"  - logged time: {found.time_entries} time {noun}, "
            f"{_hours(found.hours)} in total\n"
        )

    lost = []
    inside = found.ids
    for rel in found.outside_relations:
        after = relation_queries.successor(rel)
        before = relation_queries.predecessor(rel)
        if after is None or before is None:
            continue
        if after in inside:  # the work package outside waited for nothing
            outside, deleted, role = before, after, "a successor"
        else:
            outside, deleted, role = after, before, "a predecessor"
        lost.append(
            f"{_label_of(rel, outside)} lost {role}: {_label_of(rel, deleted)} "
            f"(relation #{rel.get('id')})"
        )
    if lost:
        text += "Work packages outside it that lost a predecessor or successor:\n"
        text += _listed(lost, "  ")
    return text
