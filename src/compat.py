"""Differences between the supported OpenProject versions (ROADMAP §4a).

Supported: the last four major versions (14-17 as of 2026-12). Differences are
handled here, by feature detection with fallback rather than version-number
checks: try the current API form first and fall back when the server rejects
it. Which variant a server accepts is remembered per client, so the fallback
costs one extra request once, not on every call.

Version-gated features (FEATURES) fail early with FeatureUnavailable and a
clear message when the server is known to be too old (#30).

Confirmed on the CI matrix (.github/workflows/integration.yml, #31):
- Time entries per work package: 16+ filter through the polymorphic
  ``entity_type``/``entity_id`` filters; 14 and 15 only know ``work_package``
  (they answer 422 "Entity filter does not exist").
"""

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from src.client import OpenProjectAPIError

# Supported range (ROADMAP §4a): the last four majors, rolling. Keep in step
# with the matrix in .github/workflows/integration.yml (a unit test checks).
OLDEST_SUPPORTED_MAJOR = 14
NEWEST_TESTED_MAJOR = 17

# Features newer than the oldest supported version: feature -> (minimum, label).
FEATURES: Dict[str, Tuple[Tuple[int, int], str]] = {
    "sprints": ((17, 3), "Sprints and backlogs"),
}

Version = Tuple[int, ...]


class FeatureUnavailable(Exception):
    """The connected OpenProject is too old for a feature."""


def parse_version(text: Optional[str]) -> Optional[Version]:
    """"17.9.8" -> (17, 9, 8); None for missing or unparseable values."""
    numbers = re.findall(r"\d+", text or "")
    return tuple(int(n) for n in numbers[:3]) if numbers else None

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


async def server_version(client) -> Optional[str]:
    """The server's OpenProject version (``coreVersion`` of the API root), once per client.

    Returns None when the server doesn't report it to this API key. A failed
    request is not cached, so a later call can still succeed.
    """
    cache = _cache(client)
    if "core_version" not in cache:
        root = await client.test_connection()
        cache["core_version"] = root.get("coreVersion") or None
    return cache["core_version"]


def remember_version(client, version: Optional[str]) -> None:
    """Store a version already read from the API root (e.g. by test_connection)."""
    _cache(client)["core_version"] = version or None


def support_warning(version: Optional[str]) -> Optional[str]:
    """A warning when the version is outside the supported range, else None."""
    parsed = parse_version(version)
    if parsed is None:
        return None
    supported = f"{OLDEST_SUPPORTED_MAJOR}–{NEWEST_TESTED_MAJOR}"
    if parsed[0] < OLDEST_SUPPORTED_MAJOR:
        return (
            f"OpenProject {version} is older than the supported versions ({supported}); "
            "some tools may fail."
        )
    if parsed[0] > NEWEST_TESTED_MAJOR:
        return (
            f"OpenProject {version} is newer than the tested versions ({supported}); "
            "most tools should work, but this version hasn't been tested yet."
        )
    return None


async def require(client, feature: str) -> None:
    """Raise FeatureUnavailable if the server is known to be too old for ``feature``.

    When the version is unknown (not reported, or the lookup failed) the call
    goes ahead, and the server's own answer decides.
    """
    minimum, label = FEATURES[feature]
    try:
        version = await server_version(client)
    except Exception:
        return
    parsed = parse_version(version)
    if parsed is not None and parsed[:2] < minimum:
        raise FeatureUnavailable(
            f"{label} need OpenProject {'.'.join(map(str, minimum))} or later; "
            f"this server runs {version}."
        )


async def explain_unavailable(client, feature: str, exc: Exception) -> Optional[str]:
    """A clear message for a 404 that likely means ``feature`` is missing, else None.

    Fallback for when the version is unknown: OpenProject hides ``coreVersion``
    from non-admin API keys (checked on 14-17, #30), so ``require`` can't
    decide early for most users. A 404 from a feature endpoint is then
    explained instead of surfacing raw.
    """
    if not (isinstance(exc, OpenProjectAPIError) and exc.status == 404):
        return None
    minimum, label = FEATURES[feature]
    needed = ".".join(map(str, minimum))
    try:
        version = await server_version(client)
    except Exception:
        version = None
    if version and parse_version(version)[:2] >= minimum:
        return None  # new enough: the 404 is about the specific resource
    return (
        f"{label} are not available here: they need OpenProject {needed} or later "
        "(with the Backlogs module enabled), and this server didn't provide them. "
        "Its version isn't reported to this API key, so it couldn't be checked first."
    )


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
