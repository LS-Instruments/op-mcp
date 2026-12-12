"""Whether a listed work package's status is closed (#569).

A single work package embeds its status, with ``isClosed``, but no list of
work packages embeds one on OpenProject 15-18 (every recorded collection,
the sprint and backlog ones included): a list links the status with its
name alone. A status's name doesn't say whether it is closed ("Rejected", a
translated name), so the lists read it from GET /statuses, which sends every
status with ``isClosed`` and doesn't page.

Statuses are reference data that rarely change (ENGINEERING.md, Engineering
practices 8): the answer is kept per client, as the compat cache is, so what
one API key read never answers another's. A status the kept answer lacks,
one an administrator added since, reads the list again, once per call. A
failed read is not kept, so a later call can still succeed, and it doesn't
fail the call: the work packages it labels were already read, so their
closed-ness is unknown (null) instead.
"""

import contextlib
from collections.abc import Iterable, Mapping
from typing import Any

from openproject_mcp.api.errors import OpenProjectError
from openproject_mcp.services.links import id_of_href

_CACHE_ATTR = "_closed_statuses"


def _kept(client: Any) -> dict[int, bool] | None:
    kept = getattr(client, _CACHE_ATTR, None)
    return kept if isinstance(kept, dict) else None


def _keep(client: Any, closed: dict[int, bool]) -> None:
    with contextlib.suppress(AttributeError):  # objects without __dict__
        setattr(client, _CACHE_ATTR, closed)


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
    or when the kept answer has them all. A status that isn't in the answer
    has no entry, and neither has any when the read fails: the mapper then
    publishes null.
    """
    wanted = {
        status
        for status in map(_unembedded_status, work_packages)
        if status is not None
    }
    if not wanted:
        return {}
    kept = _kept(client)
    if kept is None or not wanted <= kept.keys():
        try:
            statuses = await client.get_statuses()
        except OpenProjectError:
            statuses = None
        if statuses is not None:
            kept = {
                item["id"]: item["isClosed"]
                for item in (statuses.get("_embedded") or {}).get("elements") or []
                if isinstance(item.get("id"), int)
                and isinstance(item.get("isClosed"), bool)
            }
            _keep(client, kept)
    if kept is None:
        return {}
    return {status: kept[status] for status in wanted if status in kept}


async def closed_statuses_in(
    client: Any, collection: Mapping[str, Any]
) -> dict[int, bool]:
    """``closed_statuses`` of the work packages of a collection (a page)."""
    elements = (collection.get("_embedded") or {}).get("elements") or []
    return await closed_statuses(client, elements)
