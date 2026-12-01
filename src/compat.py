"""Differences between the supported OpenProject versions (ROADMAP §4a).

Supported: the last four major versions (14-17 as of 2026-12). Differences are
handled here, by feature detection with fallback rather than version-number
checks: try the current API form first and fall back when the server rejects
it. Which variant a server accepts is remembered per client, so the fallback
costs one extra request once, not on every call.

Confirmed on the CI matrix (.github/workflows/integration.yml, #31):
- Time entries per work package: 16+ filter through the polymorphic
  ``entity_type``/``entity_id`` filters; 14 and 15 only know ``work_package``
  (they answer 422 "Entity filter does not exist").
"""

import json
from typing import Any, Dict, List

from src.client import OpenProjectAPIError

_CACHE_ATTR = "_compat_cache"


def _cache(client) -> Dict[str, Any]:
    cache = getattr(client, _CACHE_ATTR, None)
    if cache is None:
        cache = {}
        try:
            setattr(client, _CACHE_ATTR, cache)
        except AttributeError:  # objects without __dict__ (e.g. some fakes)
            pass
    return cache


def _is_rejected_query(exc: Exception) -> bool:
    """A validation-type rejection (400/422), as opposed to auth, 404 or server errors."""
    return isinstance(exc, OpenProjectAPIError) and exc.status in (400, 422)


def _time_entry_wp_filters(variant: str, work_package_id: int) -> List[Dict]:
    if variant == "entity":  # OpenProject 16+
        return [
            {"entity_type": {"operator": "=", "values": ["WorkPackage"]}},
            {"entity_id": {"operator": "=", "values": [str(work_package_id)]}},
        ]
    return [{"work_package": {"operator": "=", "values": [str(work_package_id)]}}]  # 14-15


async def get_time_entries_for_work_package(
    client, work_package_id: int, other_filters: List[Dict]
) -> Dict:
    """Time entries of one work package, using whichever filter the server supports.

    Args:
        client: OpenProjectClient
        work_package_id: The work package
        other_filters: Further filters (user, dates) in API v3 format

    Returns:
        The time entries collection

    Raises:
        OpenProjectAPIError: the first error if no variant is accepted, or any
            non-validation error (auth, network, server) immediately.
    """
    cache = _cache(client)
    preferred = cache.get("time_entry_wp_filter")
    variants = [preferred] if preferred else ["entity", "work_package"]
    if preferred:
        variants += [v for v in ("entity", "work_package") if v != preferred]

    first_error = None
    for variant in variants:
        filters = _time_entry_wp_filters(variant, work_package_id) + other_filters
        try:
            result = await client.get_time_entries(json.dumps(filters))
        except Exception as exc:
            if not _is_rejected_query(exc):
                raise
            first_error = first_error or exc
            continue
        cache["time_entry_wp_filter"] = variant
        return result
    raise first_error
