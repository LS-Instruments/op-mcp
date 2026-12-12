"""Version queries, and the work packages a narrower sharing takes the
version from (#58).

When a version's sharing becomes less broad, OpenProject removes the version
from every work package in a project the new sharing no longer reaches
(``Versions::UpdateService#after_perform`` calls
``WorkPackage.update_versions_from_sharing_change``; v18.0.1). The PATCH
answer doesn't say so. It only touches work packages of other projects
than the version's own (``having_version_from_other_project``). So
update_version reads the version's work packages before a narrowing change
(``watch_sharing``), keeps those of other projects, and after it reads
which of them no longer have it (``unlinked``).

Only filters that exist on every supported version (15-18) are used:
``version``, ``id`` and ``status``. Not ``project`` with ``!``: it follows
the query's subprojects setting, so it left out the own project's
subprojects too (16.6), where a narrowing to none takes the version from
work packages. Its own project's work packages are left out here, by their
project link.
"""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from openproject_mcp.api.errors import ValidationError
from openproject_mcp.api.types import WorkPackage
from openproject_mcp.services.filters import Filter, encode, status, where
from openproject_mcp.services.links import id_of_href

# OpenProject's sharing values, from the narrowest to the broadest
# (Version::VERSION_SHARINGS): a change to an earlier one narrows.
SHARINGS = ("none", "descendants", "hierarchy", "tree", "system")
# The most work packages of a version, in all projects (its own included),
# op-mcp reads before a narrowing change; past it, it doesn't check
# (presentation/versions.py and the unlinked_checked description name the
# number).
MAX_CHECKED = 1000
# IDs per request in an ``id`` filter, which travels in the URL.
CHUNK = 50


def narrows(before: object, after: str) -> bool:
    """Whether changing the sharing from ``before`` to ``after`` makes it
    less broad. A value op-mcp doesn't know counts as narrowing, so that the
    work packages are checked rather than not."""
    if before not in SHARINGS or after not in SHARINGS:
        return before != after
    return SHARINGS.index(after) < SHARINGS.index(str(before))


def in_version(version_id: int) -> list[Filter]:
    """The version's work packages, in any status (open or closed)."""
    return [where("version", "=", [version_id]), status(False)]


def in_version_among(version_id: int, ids: Sequence[int]) -> list[Filter]:
    """Which of these work packages are in the version, in any status."""
    return [where("id", "=", ids), *in_version(version_id)]


@dataclass(frozen=True)
class SharingWatch:
    """The version's work packages in other projects before a narrowing
    change of its sharing; ``checked`` is false when the version had more
    than MAX_CHECKED work packages in all (its own project's included),
    which op-mcp doesn't compare."""

    version_id: int
    work_packages: Mapping[int, WorkPackage]
    checked: bool


def _elements(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    return list((result.get("_embedded") or {}).get("elements") or [])


def _project_id(work_package: Mapping[str, Any]) -> int | None:
    links = work_package.get("_links") or {}
    return id_of_href((links.get("project") or {}).get("href"))


def _chunks(ids: Sequence[int]) -> Iterator[list[int]]:
    for start in range(0, len(ids), CHUNK):
        yield list(ids[start : start + CHUNK])


async def watch_sharing(
    client: Any, version_id: int, sharing: str | None
) -> SharingWatch | None:
    """Before update_version writes: the version's work packages in other
    projects than its own, when the call changes its sharing to a narrower
    one; None otherwise. Those of its own project never lose it."""
    if sharing is None:
        return None
    current = await client.get_version(version_id)
    if not narrows(current.get("sharing"), sharing):
        return None
    links = current.get("_links") or {}
    own = id_of_href((links.get("definingProject") or {}).get("href"))
    result = await client.get_all_work_packages(
        encode(in_version(version_id)), MAX_CHECKED
    )
    elements = _elements(result)
    total = result.get("total")
    checked = not (isinstance(total, int) and total > len(elements))
    work_packages = {
        wp["id"]: cast(WorkPackage, wp)
        for wp in elements
        if isinstance(wp.get("id"), int) and (own is None or _project_id(wp) != own)
    }
    return SharingWatch(version_id, work_packages if checked else {}, checked)


async def unlinked(client: Any, watch: SharingWatch | None) -> list[WorkPackage]:
    """After update_version wrote: the watched work packages that no longer
    have the version, as they were before. One request per CHUNK work
    packages; a chunk OpenProject refuses (an ``id`` filter naming a work
    package deleted in the meantime: 400 on 15-18) is read one by one, and a
    work package that is gone isn't listed."""
    if watch is None or not watch.work_packages:
        return []
    ids = sorted(watch.work_packages)
    still: set[int] = set()
    for chunk in _chunks(ids):
        try:
            still.update(await _in_version(client, watch.version_id, chunk))
        except ValidationError:
            for wp_id in chunk:
                try:
                    still.update(await _in_version(client, watch.version_id, [wp_id]))
                except ValidationError:
                    still.add(wp_id)  # gone: not one the change unlinked
    return [watch.work_packages[wp_id] for wp_id in ids if wp_id not in still]


async def _in_version(client: Any, version_id: int, ids: list[int]) -> set[int]:
    result = await client.get_work_packages(
        filters=encode(in_version_among(version_id, ids)), page_size=CHUNK
    )
    return {wp["id"] for wp in _elements(result) if isinstance(wp.get("id"), int)}
