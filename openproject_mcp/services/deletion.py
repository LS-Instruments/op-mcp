"""What OpenProject deletes along with a work package (#177).

Deleting a work package also deletes its descendants (children,
grandchildren, ...), every relation of those work packages, and the time
logged on them. Not always all of them, and it differs between versions:

- up to 17.6, every descendant is deleted, also those the API key can't see;
- from 17.7 on, only the descendants the key can see and may delete (it needs
  "delete work packages" in their project). OpenProject keeps the others,
  removes their parent, and keeps their own descendants under them
  (WorkPackages::DeleteService and Shared::DeletionPlanning, 17.7-17.9).

The API answer to the delete is empty, so ``collect`` reads the descendants
the key can see, their relations and their logged time before deleting;
``settle`` then reads again, after the delete, the descendants that may have
been kept (those in another project than the deleted work package, and those
below them), and ``outcome`` publishes what was deleted and what was kept,
which the tool's text gives with the work packages outside that lost a
predecessor or a successor (presentation/work_packages.py).

Uses the same version-independent queries as services/rescheduling.py, and
compat for the time entry filter (it differs between 15 and 16+).
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from openproject_mcp import compat
from openproject_mcp.results import Ref
from openproject_mcp.results.work_packages import (
    Deletion,
    KeptWorkPackage,
    RemovedRelation,
)
from openproject_mcp.services import relations as relation_queries
from openproject_mcp.services import rescheduling
from openproject_mcp.services.links import id_of_href
from openproject_mcp.utils.durations import hours_to_float

logger = logging.getLogger(__name__)

MAX_DESCENDANTS = 200


@dataclass
class Subtree:
    """A work package and what goes with it, read before deleting it."""

    root: int
    # (ID, subject) of every descendant, level by level.
    descendants: list[tuple[int, str]] = field(default_factory=list)
    complete: bool = True
    # The root and the descendants listed, as read before the delete.
    work_packages: dict[int, dict[str, Any]] = field(default_factory=dict)
    # Every relation of the root and the descendants listed.
    relations: list[dict[str, Any]] = field(default_factory=list)
    # (work package ID or None, hours) of each time entry read.
    entries: list[tuple[int | None, float]] = field(default_factory=list)
    # Time entries counted but not read (beyond the client's limit).
    unread_entries: int = 0
    # Descendants still there after the delete (read by ``settle``).
    kept: dict[int, dict[str, Any]] = field(default_factory=dict)
    # Descendants ``settle`` should have checked, and why it couldn't.
    unchecked: list[int] = field(default_factory=list)
    settle_error: str | None = None
    error: str | None = None

    @property
    def ids(self) -> set[int]:
        return {self.root, *(wp_id for wp_id, _ in self.descendants)}

    @property
    def deleted_ids(self) -> set[int]:
        """The work packages deleted, as far as known."""
        return self.ids - set(self.kept)

    @property
    def deleted(self) -> list[tuple[int, str]]:
        return [d for d in self.descendants if d[0] not in self.kept]

    def _ends(self, rel: Mapping[str, Any]) -> set[int | None]:
        return {
            relation_queries.end(rel, "from")[0],
            relation_queries.end(rel, "to")[0],
        }

    @property
    def outside_relations(self) -> list[dict[str, Any]]:
        """Deleted relations between a deleted work package and another one."""
        gone = self.deleted_ids
        return [
            rel
            for rel in self.relations
            if self._ends(rel) & gone and not self._ends(rel) <= gone
        ]

    @property
    def inside_relations(self) -> int:
        gone = self.deleted_ids
        return sum(1 for rel in self.relations if self._ends(rel) <= gone)

    @property
    def time_entries(self) -> int:
        kept = set(self.kept)
        return self.unread_entries + sum(
            1 for wp_id, _ in self.entries if wp_id not in kept
        )

    @property
    def hours(self) -> float:
        kept = set(self.kept)
        return sum(hours for wp_id, hours in self.entries if wp_id not in kept)


def _parent_of(wp: Mapping[str, Any]) -> int | None:
    return id_of_href(((wp.get("_links") or {}).get("parent") or {}).get("href"))


def _project(wp: Mapping[str, Any]) -> str | None:
    href = ((wp.get("_links") or {}).get("project") or {}).get("href")
    return str(href) if href else None


def _entry_work_package(entry: Mapping[str, Any]) -> int | None:
    links = entry.get("_links") or {}
    for name in ("workPackage", "entity"):  # 15-17, entity on 16+; 18 not checked
        href = (links.get(name) or {}).get("href")
        if "/work_packages/" in str(href or ""):
            return id_of_href(href)
    return None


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
        found.work_packages.update((k["id"], k) for k in kids)
        if not found.complete:
            return
        level = [k["id"] for k in kids]


async def _time(client: Any, ids: Sequence[int], found: Subtree) -> None:
    for chunk in rescheduling.chunks(sorted(ids)):
        result = await compat.get_time_entries_for_work_packages(client, chunk, [])
        entries = (result.get("_embedded") or {}).get("elements") or []
        found.entries += [
            (_entry_work_package(e), hours_to_float(e.get("hours"))) for e in entries
        ]
        found.unread_entries += max(int(result.get("total") or 0) - len(entries), 0)


async def collect(
    client: Any, work_package_id: int, work_package: Mapping[str, Any] | None = None
) -> Subtree:
    """Read the work package, its descendants, their relations and logged time.

    ``work_package`` is the work package when the caller has just read it
    (e.g. to resolve a project-based ID, #283): it isn't read again.

    Never raises: a failed read is kept in ``Subtree.error``, and the delete
    goes ahead as before.
    """
    found = Subtree(work_package_id)
    try:
        found.work_packages[work_package_id] = (
            dict(work_package)
            if work_package is not None
            else await client.get_work_package(work_package_id)
        )
        await _descendants(client, work_package_id, found)
        found.relations = await rescheduling.relations_of(client, sorted(found.ids))
        found.relations.sort(key=lambda rel: str(rel.get("id")).zfill(12))
        await _time(client, sorted(found.ids), found)
    except Exception as exc:  # reported in the answer, never stops the delete
        logger.warning("could not read what goes with #%s: %s", work_package_id, exc)
        found.error = str(exc) or type(exc).__name__
    return found


def known(found: Subtree) -> rescheduling.Known | None:
    """What ``collect`` read, for rescheduling.watch not to read it again."""
    if found.error is not None:
        return None
    children: dict[int, list[dict[str, Any]]] = {}
    if found.complete:  # every listed work package's children were read
        children = {wp_id: [] for wp_id in found.ids}
        for wp_id, _ in found.descendants:
            wp = found.work_packages[wp_id]
            parent = _parent_of(wp)
            if parent in children:
                children[parent].append(wp)
    return rescheduling.Known(
        work_packages=found.work_packages,
        children=children,
        relations=found.relations,
        relations_of=frozenset(found.ids),
    )


def may_be_kept(found: Subtree) -> list[int]:
    """The listed descendants OpenProject may keep (17.7+).

    The key may delete the root, so it may delete work packages in the root's
    project ("delete work packages" is a project permission). Only one in
    another project can be kept, and with it everything below it.
    """
    home = _project(found.work_packages.get(found.root) or {})
    maybe: set[int] = set()
    for wp_id, _ in found.descendants:  # level by level: parents first
        wp = found.work_packages.get(wp_id) or {}
        project = _project(wp)
        if project is None or project != home or _parent_of(wp) in maybe:
            maybe.add(wp_id)
    return [wp_id for wp_id, _ in found.descendants if wp_id in maybe]


async def settle(client: Any, found: Subtree) -> None:
    """After the delete: read again the descendants that may have been kept.

    Never raises: a failed read is kept in ``Subtree.settle_error``.
    """
    if found.error is not None:
        return
    maybe = may_be_kept(found)
    if not maybe:
        return
    try:
        found.kept = await rescheduling.fetch(client, maybe)
    except Exception as exc:  # reported in the answer; the delete is done
        logger.warning("could not check what was kept of #%s: %s", found.root, exc)
        found.unchecked = maybe
        found.settle_error = str(exc) or type(exc).__name__


def _work_package(wp_id: int, subject: str | None) -> Ref:
    return Ref(id=wp_id, name=subject or None)


def _removed(relation: Mapping[str, Any]) -> RemovedRelation:
    ends = [relation_queries.end(relation, side) for side in ("from", "to")]
    return RemovedRelation(
        id=relation["id"],
        type=relation["type"],
        from_work_package=Ref(id=ends[0][0], name=ends[0][1] or None),
        to_work_package=Ref(id=ends[1][0], name=ends[1][1] or None),
    )


def outcome(found: Subtree) -> Deletion:
    """What was deleted and kept, as the result delete_work_package
    publishes (ADR 0002, part 2): the descendants deleted and kept, the
    relations and the logged time deleted with them, or why op-mcp couldn't
    list them. The relations deleted are those to work packages outside
    what was deleted; those between deleted work packages are counted.

    Raises when OpenProject sent a relation without its ID or type, which
    OpenProject 15-18 always send: the tool reports it after the write
    (``after_write``)."""
    if found.error is not None:
        return Deletion(
            descendants=[],
            descendants_complete=False,
            relations=[],
            relations_within=0,
            time_entries=0,
            logged_hours=0.0,
            kept=[],
            kept_unchecked=[],
            kept_error=None,
            error=found.error,
        )
    unchecked = set(found.unchecked)
    return Deletion(
        descendants=[_work_package(i, subject) for i, subject in found.deleted],
        descendants_complete=found.complete,
        relations=[_removed(rel) for rel in found.outside_relations],
        relations_within=found.inside_relations,
        time_entries=found.time_entries,
        logged_hours=found.hours,
        kept=[
            KeptWorkPackage(
                work_package=_work_package(i, subject),
                parent_removed=_parent_of(found.kept[i]) is None,
            )
            for i, subject in found.descendants
            if i in found.kept
        ],
        kept_unchecked=[
            _work_package(i, subject)
            for i, subject in found.descendants
            if i in unchecked
        ],
        kept_error=found.settle_error,
        error=None,
    )
