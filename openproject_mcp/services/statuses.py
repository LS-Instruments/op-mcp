"""Whether a listed work package's status is closed (#569).

A single work package embeds its status, with ``isClosed``, but no list of
work packages embeds one on OpenProject 15-18 (every recorded collection,
the sprint and backlog ones included): a list links the status with its
name alone. A status's name doesn't say whether it is closed ("Rejected", a
translated name), so the lists read it from GET /statuses, which sends every
status with ``isClosed`` and doesn't page.

Statuses are reference data that rarely change (ENGINEERING.md, Engineering
practices 8): the answer is kept per client, as the compat cache is, so what
one API key read never answers another's, for ``KEPT_SECONDS`` (5 minutes,
on a monotonic clock). An older answer, or one that lacks a status (one an
administrator added since), reads the list again, once per call: a change
to a status's closed setting shows within 5 minutes.

A failed read doesn't fail the call: the work packages it labels were
already read. It is not kept, so the next call tries again. Without a kept
answer their closed-ness is unknown (null); with one, older or lacking a
status, the kept answer still answers for the statuses it has, and the
others are unknown. Only OpenProject's errors (``OpenProjectError``) are
taken so; any other exception is a fault and propagates.
"""

import contextlib
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from openproject_mcp.api.errors import OpenProjectError
from openproject_mcp.services.links import id_of_href

_CACHE_ATTR = "_closed_statuses"
# How long a read answer is kept, in seconds.
KEPT_SECONDS = 300.0
# The clock the age of a kept answer is measured on (tests replace it).
_clock = time.monotonic


@dataclass(frozen=True)
class _Kept:
    """A read of GET /statuses: whether each status is closed, by ID, and
    when it was read (``_clock``)."""

    closed: dict[int, bool]
    read_at: float


def _kept(client: Any) -> _Kept | None:
    kept = getattr(client, _CACHE_ATTR, None)
    return kept if isinstance(kept, _Kept) else None


def _keep(client: Any, kept: _Kept) -> None:
    with contextlib.suppress(AttributeError):  # objects without __dict__
        setattr(client, _CACHE_ATTR, kept)


def _unembedded_status(wp: Mapping[str, Any]) -> int | None:
    """The ID of a work package's status when it doesn't embed whether it is
    closed, as a list's work packages don't; None when it does, or when it
    links no status by ID."""
    embedded = (wp.get("_embedded") or {}).get("status")
    if isinstance(embedded, Mapping) and isinstance(embedded.get("isClosed"), bool):
        return None
    link = (wp.get("_links") or {}).get("status")
    return id_of_href(link.get("href")) if isinstance(link, Mapping) else None


async def closed_statuses(
    client: Any, work_packages: Iterable[Mapping[str, Any]]
) -> dict[int, bool]:
    """Whether each status these work packages link is closed, by status ID,
    for the work packages that don't embed it.

    No request when none needs it (an empty list, or every status embedded)
    or when a kept answer younger than ``KEPT_SECONDS`` has them all. A
    status that isn't in the answer has no entry, and neither has any the
    answer can't give when the read fails (module docstring): the mapper
    then publishes null.
    """
    wanted = {
        status
        for status in map(_unembedded_status, work_packages)
        if status is not None
    }
    if not wanted:
        return {}
    kept = _kept(client)
    if (
        kept is None
        or _clock() - kept.read_at >= KEPT_SECONDS
        or not wanted <= kept.closed.keys()
    ):
        try:
            statuses = await client.get_statuses()
        except OpenProjectError:
            statuses = None
        if statuses is not None:
            elements = (statuses.get("_embedded") or {}).get("elements") or []
            kept = _Kept(
                closed={
                    item["id"]: item["isClosed"]
                    for item in elements
                    if isinstance(item.get("id"), int)
                    and isinstance(item.get("isClosed"), bool)
                },
                read_at=_clock(),
            )
            _keep(client, kept)
    if kept is None:
        return {}
    return {status: kept.closed[status] for status in wanted if status in kept.closed}


async def closed_statuses_in(
    client: Any, collection: Mapping[str, Any]
) -> dict[int, bool]:
    """``closed_statuses`` of the work packages of a collection (a page)."""
    elements = (collection.get("_embedded") or {}).get("elements") or []
    return await closed_statuses(client, elements)
