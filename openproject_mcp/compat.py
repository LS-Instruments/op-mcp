"""Differences between the supported OpenProject versions (docs/versioning.md).

Supported: the last four major versions (15-18 as of 2026-12). Differences are
handled here, by feature detection with fallback rather than version-number
checks: try the current API form first and fall back when the server rejects
it. Which variant a server accepts is remembered per client, so the fallback
costs one extra request once, not on every call.

Version-gated features (FEATURES) fail early with FeatureUnavailable and a
clear message when the server is known not to offer them: from the version
(admin keys only, #30) or from the endpoints listed in /api/v3/spec.json
(any key, #75).

Confirmed on the CI matrix (.github/workflows/integration.yml, #31):
- Time entries per work package: 16+ filter through the polymorphic
  ``entity_type``/``entity_id`` filters; 15 only knows ``work_package``
  (it answers 422 "Entity filter does not exist").
- Project-scoped endpoints: 17+ offer them under ``/workspaces/{id}/...``
  and deprecate the ``/projects/{id}/...`` ones (#270); 15-16 have only the
  latter (project_scope).

- Meetings (#661): 15+ list and read them, 17.4+ with their state,
  participants, series and agenda, 17.6+ with the outcomes; the time filter
  changed its form in 17.6 (get_meetings, sends_agenda, sends_outcomes).

Work package IDs like "PROJ-42" (#283) and internal comments (#349) are
features of an argument, not of an endpoint: ``require_semantic_ids`` and
``explain_semantic_id_rejection``, ``require_internal_comments``.
"""

import contextlib
import json
import re
from dataclasses import dataclass
from typing import Any, cast

from openproject_mcp.api.types import (
    Collection,
    Meeting,
    MeetingAgendaItem,
    MeetingSection,
    ProjectScope,
    TimeEntry,
)
from openproject_mcp.client import (
    FeatureUnavailable as FeatureUnavailable,
)  # re-exported
from openproject_mcp.client import (
    NotFound,
    OpenProjectAPIError,
    UnreadableAnswer,
    ValidationError,
)

# Supported range (docs/versioning.md): the last four majors, rolling. Keep in step
# with the matrix in .github/workflows/integration.yml (a unit test checks).
OLDEST_SUPPORTED_MAJOR = 15
NEWEST_TESTED_MAJOR = 18

# Features newer than the oldest supported version:
# feature -> (minimum version, label, endpoint that proves the server offers it).
FEATURES: dict[str, tuple[tuple[int, int], str, str]] = {
    "sprints": ((17, 3), "Sprints and backlogs", "/api/v3/sprints"),
    # Meetings are written from the version on that gives their agenda (#661).
    "meeting_writes": (
        (17, 4),
        "Creating and changing meetings",
        "/api/v3/meetings/{id}/agenda_items",
    ),
    "meeting_outcomes": ((17, 6), "Meeting outcomes", "/api/v3/meeting_outcomes"),
}

# The project module without which the server answers 404 to a feature it has,
# for explain_unavailable. The meeting tools explain that 404 themselves.
_MODULES = {"sprints": "Backlogs"}

# Work package IDs like "PROJ-42" (#283): from OpenProject 17.4 on,
# /work_packages/{id} and the endpoints under it resolve them (numeric IDs,
# project-based ones and the aliases a project's old identifiers leave), and
# work packages carry ``displayId``. An administrator can switch an instance
# to project-based IDs from 17.5 on (17.4 still needed a feature flag);
# finding a work package by one doesn't depend on that setting. Before 17.4
# the path's ID is an integer, and a string gets 400 Bad Request. A work
# package's parent link carries the parent's ``displayId`` from 17.5 on, not
# on 17.4 (work_package_representer.rb in v17.4.0 and v17.5.0; #569): the
# mapping reads it where it is sent.
SEMANTIC_IDS = (17, 4)
SEMANTIC_IDS_LABEL = "Work package IDs like 'PROJ-42'"

# Internal comments (#349): POST /work_packages/{id}/activities reads
# ``internal`` from OpenProject 16.1.0 on, and the spec's request model for it,
# ActivityCommentWriteModel, lists it from then on. 16.0.x's write model has
# only ``comment``, and 15.x has none. ActivityModel, the answer, already
# lists ``internal`` in 16.0.1, whose POST still ignores it, so the write
# model decides (activities_by_work_package_api.rb, activity_model.yml and
# activity_comment_write_model.yml in v15.5.1, v16.0.0, v16.0.1 and v16.1.0).
# 15.x and 16.0.x store the comment for everyone to see (recorded on 15.5.1),
# so op-mcp refuses it there before posting, where it can tell. From 16.1 on
# OpenProject refuses one it can't store itself (422, on ``internal``):
# without the Enterprise plan that includes them (recorded on 16.6.10, 17.9.10
# and 18.0.1), without the add_internal_comments permission in the project,
# and from 17.1 on where the project has them switched off (recorded on
# 17.9.10 and 18.0.1; create_note_contract.rb in v16.1.0, v17.0.0 and
# v17.1.0).
INTERNAL_COMMENTS = (16, 1)
INTERNAL_COMMENTS_LABEL = "Internal comments"

Version = tuple[int, ...]

# OpenProject sends "MAJOR.MINOR.PATCH" (OpenProject::VERSION.to_semver); on
# 15 and 16 a distribution may append a suffix ("16.0.0RC1", "15.5.1debian-2").
# A value that doesn't start with MAJOR.MINOR ("dev", "18.x", a git hash) is
# unknown, not a version: digits found further in would name a wrong one (#359).
_VERSION = re.compile(r"\s*[vV]?([0-9]+)\.([0-9]+)(?:\.([0-9]+))?")


def parse_version(text: str | None) -> Version | None:
    """ "17.9.8" -> (17, 9, 8); None for missing or unparseable values."""
    match = _VERSION.match(text) if isinstance(text, str) else None
    if match is None:
        return None
    try:
        return tuple(int(n) for n in match.groups() if n is not None)
    except ValueError:  # a part longer than int() reads (4300 digits): unknown
        return None


_CACHE_ATTR = "_compat_cache"


def _cache(client: Any) -> dict[str, Any]:
    cache = getattr(client, _CACHE_ATTR, None)
    if cache is None:
        cache = {}
        with contextlib.suppress(
            AttributeError
        ):  # objects without __dict__ (some fakes)
            setattr(client, _CACHE_ATTR, cache)
    return cache


async def server_version(client: Any) -> str | None:
    """The server's OpenProject version (``coreVersion`` of the API root), once per client.

    Returns None when the server doesn't report it to this API key, or when
    the address answers with something that isn't OpenProject's JSON, or with
    nothing (#203): the address doesn't change while the client lives, so
    that is remembered.
    Any other failed request is not cached, so a later call can still succeed.
    """
    cache = _cache(client)
    if "core_version" not in cache:
        try:
            root = await client.test_connection()
        except UnreadableAnswer:
            cache["core_version"] = None
            return None
        cache["core_version"] = root.get("coreVersion") or None
    version: str | None = cache["core_version"]
    return version


async def api_paths(client: Any) -> frozenset[str] | None:
    """The endpoint paths the server's OpenAPI spec lists, once per client.

    Works for non-admin keys, unlike the version. Returns None when the spec
    can't be read: a denial (4xx) or an answer that isn't JSON (a page in its
    place, or an empty answer, #203) is remembered, a transient failure (5xx,
    network) is not, so a later call can retry.
    """
    cache = _cache(client)
    if "api_paths" in cache:
        cached: frozenset[str] | None = cache["api_paths"]
        return cached
    try:
        spec = await client.get_api_spec()
    except OpenProjectAPIError as exc:
        if 400 <= exc.status < 500:
            _remember_no_spec(cache)
        return None
    except UnreadableAnswer:
        # A wrong address, or a proxy or sign-on page in front of spec.json:
        # it won't change on a retry, so it is remembered like a denial (as
        # before #203, when such a page read as {}).
        _remember_no_spec(cache)
        return None
    except Exception:
        return None
    paths = spec.get("paths") if isinstance(spec, dict) else None
    result = frozenset(paths) if isinstance(paths, dict) else None
    cache["api_paths"] = result
    # The other facts read from the spec, from the same request.
    cache["work_package_display_id"] = _lists_display_id(spec)
    cache["activity_internal"] = _lists_activity_internal(spec)
    return result


def _remember_no_spec(cache: dict[str, Any]) -> None:
    """Remember that the spec, and every fact read from it, is unknown."""
    cache["api_paths"] = None
    cache["work_package_display_id"] = None
    cache["activity_internal"] = None


def _model_lists(spec: Any, model_name: str, anchor: str, name: str) -> bool | None:
    """Whether the spec's model ``model_name`` has the property ``name``;
    None when the model isn't there in a shape this knows (it lacks
    ``anchor``, a property every supported version has).

    The model's properties are its own or those of an ``allOf`` part (17.9.8
    has the work package model's in the second part, after a $ref to the
    custom fields).
    """
    components = spec.get("components") if isinstance(spec, dict) else None
    schemas = components.get("schemas") if isinstance(components, dict) else None
    model = schemas.get(model_name) if isinstance(schemas, dict) else None
    if not isinstance(model, dict):
        return None
    parts = [model, *(model.get("allOf") or [])]
    properties: set[str] = set()
    for part in parts:
        if isinstance(part, dict) and isinstance(part.get("properties"), dict):
            properties.update(part["properties"])
    if anchor not in properties:
        return None
    return name in properties


def _lists_display_id(spec: Any) -> bool | None:
    """Whether the spec's work package model has ``displayId`` (17.4+, #283);
    None when the model isn't there in a shape this knows."""
    return _model_lists(spec, "WorkPackageModel", "subject", "displayId")


def _lists_activity_internal(spec: Any) -> bool | None:
    """Whether the spec says POST /work_packages/{id}/activities takes
    ``internal`` (16.1+, #349); None when it can't tell.

    The request model ActivityCommentWriteModel lists it from 16.1.0 on; in
    16.0.x it has only ``comment``, although 16.0.1's ActivityModel already
    lists ``internal``. 15.x has no write model, and its ActivityModel has no
    ``internal``.
    """
    written = _model_lists(spec, "ActivityCommentWriteModel", "comment", "internal")
    if written is not None:
        return written
    if _model_lists(spec, "ActivityModel", "comment", "internal") is False:
        return False
    return None


async def lists_display_id(client: Any) -> bool | None:
    """Whether the server's work packages have ``displayId``, from its API
    spec (any key, read once per client with ``api_paths``); None if unknown."""
    cache = _cache(client)
    if "work_package_display_id" not in cache:
        await api_paths(client)
    offered: bool | None = cache.get("work_package_display_id")
    return offered


async def lists_activity_internal(client: Any) -> bool | None:
    """Whether the server takes ``internal`` on a new comment, from its API
    spec (any key, read once per client with ``api_paths``); None if unknown."""
    cache = _cache(client)
    if "activity_internal" not in cache:
        await api_paths(client)
    offered: bool | None = cache.get("activity_internal")
    return offered


async def has_endpoint(client: Any, path: str) -> bool | None:
    """Whether the server offers ``path`` (e.g. "/api/v3/sprints"); None if unknown."""
    paths = await api_paths(client)
    return None if paths is None else path in paths


# The spec path that shows the server has the workspace endpoints. OpenProject
# 17.0 added /workspaces/{id}/work_packages, .../work_packages/form, .../types
# and .../versions together, so this one stands for all of them.
WORKSPACES_ENDPOINT = "/api/v3/workspaces/{id}/work_packages"


async def project_scope(client: Any) -> ProjectScope:
    """The path prefix for project-scoped endpoints, once per client (#270).

    "workspaces" when the server's spec lists the workspace endpoints
    (OpenProject 17+, where the "/projects/{id}/..." ones are deprecated),
    else "projects": on 15-16, and when the spec can't be read, since 17 and
    18 still answer under "/projects" too.
    """
    cache = _cache(client)
    if "project_scope" not in cache:
        offered = await has_endpoint(client, WORKSPACES_ENDPOINT)
        if offered is None:  # unknown: don't remember, a later call may read it
            return "projects"
        cache["project_scope"] = "workspaces" if offered else "projects"
    scope: ProjectScope = cache["project_scope"]
    return scope


def remember_version(client: Any, version: str | None) -> None:
    """Store a version already read from the API root (e.g. by test_connection)."""
    _cache(client)["core_version"] = version or None


# Why a version isn't called supported: the codes of test_connection's
# notices (#277, Q12).
VERSION_UNSUPPORTED = "version_unsupported"
VERSION_UNTESTED = "version_untested"
VERSION_UNREADABLE = "version_unreadable"


@dataclass(frozen=True)
class VersionSupport:
    """Whether op-mcp supports a server's version, and why not.

    ``supported`` is None when the version isn't reported or can't be read;
    ``code`` and ``warning`` say why it isn't True, except for a version
    that isn't reported, which needs no warning.
    """

    supported: bool | None
    code: str | None = None
    warning: str | None = None


def version_support(version: str | None) -> VersionSupport:
    """Whether ``version`` is one of the supported ones (the last four
    majors), and, when it isn't or can't be read, why.

    A version that can't be read is unknown, not supported (#359): the
    version-gated features treat it as a hidden one.
    """
    if not version:
        return VersionSupport(None)
    parsed = parse_version(version)
    supported = f"{OLDEST_SUPPORTED_MAJOR}–{NEWEST_TESTED_MAJOR}"
    if parsed is None:
        return VersionSupport(
            None,
            VERSION_UNREADABLE,
            f"OpenProject's version '{version}' couldn't be read, so whether it "
            f"is one of the supported versions ({supported}) is unknown; "
            "version-specific checks are skipped.",
        )
    if parsed[0] < OLDEST_SUPPORTED_MAJOR:
        return VersionSupport(
            False,
            VERSION_UNSUPPORTED,
            f"OpenProject {version} is older than the supported versions ({supported}); "
            "some tools may fail.",
        )
    if parsed[0] > NEWEST_TESTED_MAJOR:
        return VersionSupport(
            False,
            VERSION_UNTESTED,
            f"OpenProject {version} is newer than the supported versions "
            f"({supported}): it isn't supported until a release of op-mcp is "
            "tested on it, though most tools should work.",
        )
    return VersionSupport(True)


def support_warning(version: str | None) -> str | None:
    """A warning when the version is outside the supported range or can't be
    read; None when it is in the range or not reported (None or empty)."""
    return version_support(version).warning


async def require(client: Any, feature: str) -> None:
    """Raise FeatureUnavailable if the server is known not to offer ``feature``.

    1. Version (admin keys only): precise message naming the server version.
    2. API spec (any key): the feature's endpoint is not in /api/v3/spec.json.
    If neither is available, the call goes ahead and the server's answer
    decides (see explain_unavailable).
    """
    minimum, label, endpoint = FEATURES[feature]
    needed = ".".join(map(str, minimum))
    try:
        version = await server_version(client)
    except Exception:
        version = None
    parsed = parse_version(version)
    if parsed is not None and parsed[:2] < minimum:
        raise FeatureUnavailable(
            f"{label} need OpenProject {needed} or later; this server runs {version}."
        )
    if await has_endpoint(client, endpoint) is False:
        raise FeatureUnavailable(
            f"{label} are not available on this server: its API doesn't offer them "
            f"(they need OpenProject {needed} or later)."
        )


async def explain_unavailable(client: Any, feature: str, exc: Exception) -> str | None:
    """A clear message for a 404 that likely means ``feature`` is missing, else None.

    Fallback for when the version is unknown: OpenProject hides ``coreVersion``
    from non-admin API keys (checked on 15-18, #30), so ``require`` can't
    decide early for most users. A 404 from a feature endpoint is then
    explained instead of surfacing raw.
    """
    if not isinstance(exc, NotFound):
        return None
    minimum, label, endpoint = FEATURES[feature]
    needed = ".".join(map(str, minimum))
    module = _MODULES.get(feature)
    if module is None and await has_endpoint(client, endpoint):
        return None  # the server has it: the 404 is about the specific resource
    try:
        version = await server_version(client)
    except Exception:
        version = None
    parsed = parse_version(version)
    if parsed is not None and parsed[:2] >= minimum:
        return None  # new enough: the 404 is about the specific resource
    why = (
        f"Its version '{version}' couldn't be read"
        if version and parsed is None
        else "Its version isn't reported to this API key"
    )
    enabled = f" (with the {module} module enabled)" if module else ""
    return (
        f"{label} are not available here: they need OpenProject {needed} or later"
        f"{enabled}, and this server didn't provide them. "
        f"{why}, so it couldn't be checked first."
    )


async def _known_version(client: Any) -> tuple[str | None, Version | None]:
    try:
        version = await server_version(client)
    except Exception:
        version = None
    return version, parse_version(version)


def _semantic_ids_needed() -> str:
    return ".".join(map(str, SEMANTIC_IDS))


async def require_semantic_ids(client: Any) -> None:
    """Raise FeatureUnavailable if the server is known not to resolve work
    package IDs like "PROJ-42" (#283).

    1. Version (admin keys only): a precise message naming it.
    2. API spec (any key): its work package model has no ``displayId``,
       which came with them in 17.4.
    Otherwise the request goes ahead: explain_semantic_id_rejection explains
    the 400 an older server answers.
    """
    needed = _semantic_ids_needed()
    version, parsed = await _known_version(client)
    if parsed is not None and parsed[:2] < SEMANTIC_IDS:
        raise FeatureUnavailable(
            f"{SEMANTIC_IDS_LABEL} need OpenProject {needed} or later; this "
            f"server runs {version}. Use the numeric work package ID."
        )
    if await lists_display_id(client) is False:
        raise FeatureUnavailable(
            f"{SEMANTIC_IDS_LABEL} are not available on this server: its API "
            f"doesn't offer them (they need OpenProject {needed} or later). Use "
            "the numeric work package ID."
        )


async def explain_semantic_id_rejection(
    client: Any, ref: str, exc: Exception
) -> str | None:
    """A clear message when the server refused the work package ID ``ref``
    because it is older than 17.4, else None.

    Before 17.4, /work_packages/{id} takes integers only, and answers 400
    Bad Request for a string; from 17.4 on it never does (it answers 404 for
    an ID it can't find). So a 400 for a string means an older server, unless
    its version says otherwise.
    """
    if not isinstance(exc, ValidationError) or exc.status != 400:
        return None
    _, parsed = await _known_version(client)
    if parsed is not None and parsed[:2] >= SEMANTIC_IDS:
        return None  # new enough: the 400 is about something else
    return (
        f"{SEMANTIC_IDS_LABEL} are not available on this server: it refused "
        f"'{ref}' ({exc}), as OpenProject before {_semantic_ids_needed()} does. "
        "Use the numeric work package ID."
    )


async def require_internal_comments(client: Any) -> None:
    """Raise FeatureUnavailable if the server is known to store an internal
    comment publicly: it is older than 16.1, which ignore ``internal`` (#349).

    1. Version (admin keys only): a precise message naming it.
    2. API spec (any key): its request model for a new comment has no
       ``internal``, which came with the parameter in 16.1.0 (16.0.1's
       answer model already lists it).
    When neither can be read, the comment is posted, and the tool reports
    what the answer says was stored.
    """
    needed = ".".join(map(str, INTERNAL_COMMENTS))
    version, parsed = await _known_version(client)
    if parsed is not None and parsed[:2] < INTERNAL_COMMENTS:
        raise FeatureUnavailable(
            f"{INTERNAL_COMMENTS_LABEL} need OpenProject {needed} or later; this "
            f"server runs {version}, which would post the comment for everyone "
            "to see. Nothing was posted."
        )
    if await lists_activity_internal(client) is False:
        raise FeatureUnavailable(
            f"{INTERNAL_COMMENTS_LABEL} are not available on this server: its API "
            f"doesn't offer them (they need OpenProject {needed} or later), and it "
            "would post the comment for everyone to see. Nothing was posted."
        )


def _is_rejected_query(exc: Exception) -> bool:
    """A validation-type rejection (400/422), as opposed to auth, 404 or server errors."""
    return isinstance(exc, ValidationError)


def _time_entry_wp_filters(
    variant: str, work_package_ids: list[int]
) -> list[dict[str, Any]]:
    values = [str(i) for i in work_package_ids]
    if variant == "entity":  # OpenProject 16+
        return [
            {"entity_type": {"operator": "=", "values": ["WorkPackage"]}},
            {"entity_id": {"operator": "=", "values": values}},
        ]
    return [{"work_package": {"operator": "=", "values": values}}]  # 15


async def get_time_entries_for_work_package(
    client: Any, work_package_id: int, other_filters: list[dict[str, Any]]
) -> Collection[TimeEntry]:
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
    return await get_time_entries_for_work_packages(
        client, [work_package_id], other_filters
    )


async def get_time_entries_for_work_packages(
    client: Any, work_package_ids: list[int], other_filters: list[dict[str, Any]]
) -> Collection[TimeEntry]:
    """Time entries of any of several work packages; see
    get_time_entries_for_work_package (the same filters, with several values)."""
    cache = _cache(client)
    preferred = cache.get("time_entry_wp_filter")
    variants = [preferred] if preferred else ["entity", "work_package"]
    if preferred:
        variants += [v for v in ("entity", "work_package") if v != preferred]

    first_error: Exception | None = None
    for variant in variants:
        filters = _time_entry_wp_filters(variant, work_package_ids) + other_filters
        try:
            result: Collection[TimeEntry] = await client.get_time_entries(
                json.dumps(filters)
            )
        except Exception as exc:
            if not _is_rejected_query(exc):
                raise
            first_error = first_error or exc
            continue
        cache["time_entry_wp_filter"] = variant
        return result
    # variants is never empty, so every way here passed through the except
    raise first_error or RuntimeError("no time entry filter variant was tried")


# Meetings (#661). OpenProject 17.4 added the agenda to the API, together with
# a meeting's state, participants and series, and 17.6 the outcomes and the
# backlog (meeting_representer.rb and meeting_agenda_item_representer.rb in
# v15.5.1, v16.6.10, v17.3.0, v17.4.0, v17.5.0, v17.6.0, v17.9.12 and v18.0.2).
MEETING_AGENDAS = (17, 4)
MEETING_OUTCOMES = (17, 6)


def sends_agenda(meeting: Meeting) -> bool:
    """Whether the server gives this meeting's agenda, state, participants and
    series (17.4+): the meeting links its agenda, for every API key that can
    read it, whether or not there is anything on it."""
    return "agendaItems" in (meeting.get("_links") or {})


def sends_outcomes(item: MeetingAgendaItem) -> bool:
    """Whether the server gives this agenda item's outcomes (17.6+): the item
    has the list of them, empty when nothing was recorded."""
    return "outcomes" in (item.get("_links") or {})


def is_series_date(meeting: Meeting) -> bool:
    """Whether the meeting is a date of a series, not the series' template."""
    series = (meeting.get("_links") or {}).get("recurringMeeting")
    return bool(series) and not meeting.get("template")


def says_backlog(section: MeetingSection) -> bool:
    """Whether the server says if this section is the backlog, and lists the
    backlog with the others (17.6+), a series' one with each of its dates
    (sections_by_meeting_api.rb)."""
    return "backlog" in section


def require_meeting_writes(meeting: Meeting) -> None:
    """Raise FeatureUnavailable for a meeting read from a version that can't
    write one: the meeting itself tells (``sends_agenda``), also when the
    server hides its version from the API key."""
    if not sends_agenda(meeting):
        minimum, label, _ = FEATURES["meeting_writes"]
        raise FeatureUnavailable(
            f"{label} need OpenProject {'.'.join(map(str, minimum))} or later; this "
            "server runs an older version."
        )


# From 17.6 on a PATCH of a meeting's participants replaces the list; 17.4 and
# 17.5 only add to it, a second time those already on it
# (meetings/set_attributes_service.rb in v17.4.0, v17.5.0, v17.7.0, v17.9.12
# and v18.0.2).
async def replaces_participants(client: Any) -> bool | None:
    """Whether the server replaces a meeting's participants with those sent,
    rather than adding them. The endpoint 17.6 added tells, which every API key
    can read; without the API's description, the version, if known. None when
    neither tells: guessing would drop people, or add them twice."""
    offered = await has_endpoint(client, FEATURES["meeting_outcomes"][2])
    if offered is not None:
        return offered
    _, version = await _known_version(client)
    return None if version is None else version[:2] >= MEETING_OUTCOMES


# Before 17.8 OpenProject e-mails the participants of a meeting changed through
# its API about a new title, time or place and a cancellation only: no
# invitation when it is opened or someone is added (meetings/update_service.rb
# in v17.4.0, v17.5.0, v17.7.0, v17.8.0 and v18.0.2).
MEETING_INVITATIONS = (17, 8)


async def sends_invitations(client: Any) -> bool | None:
    """Whether the server sends the invitations of a meeting changed through
    its API; None when its version isn't known."""
    _, version = await _known_version(client)
    return None if version is None else version[:2] >= MEETING_INVITATIONS


# Where an agenda's sections and items are written: under the meeting on 17.4
# and 17.5, under a path of their own from 17.6 on, where the other answers 404
# (agenda_items_by_meeting_api.rb and meeting_agenda_items_api.rb in v17.4.0,
# v17.6.0 and v18.0.2). Asking the wrong one changes nothing.


async def create_meeting_section(
    client: Any, meeting_id: int, payload: dict[str, Any]
) -> MeetingSection:
    return cast(
        MeetingSection,
        await _created_in_meeting(client.create_meeting_section, meeting_id, payload),
    )


async def create_meeting_agenda_item(
    client: Any, meeting_id: int, payload: dict[str, Any]
) -> MeetingAgendaItem:
    return cast(
        MeetingAgendaItem,
        await _created_in_meeting(
            client.create_meeting_agenda_item, meeting_id, payload
        ),
    )


async def _created_in_meeting(create: Any, meeting_id: int, payload: Any) -> Any:
    try:
        return await create(payload)
    except NotFound as newer:
        try:
            return await create(payload, meeting_id)
        except NotFound:
            raise newer from None


def _written_under(
    meeting_id: int, part: MeetingSection | MeetingAgendaItem
) -> int | None:
    """The meeting to write ``part`` under, or None: its own link says."""
    href = ((part.get("_links") or {}).get("self") or {}).get("href") or ""
    return meeting_id if "/meetings/" in href else None


async def delete_meeting_section(
    client: Any, meeting_id: int, section: MeetingSection
) -> None:
    await client.delete_meeting_section(
        section["id"], _written_under(meeting_id, section)
    )


async def update_meeting_agenda_item(
    client: Any, meeting_id: int, item: MeetingAgendaItem, payload: dict[str, Any]
) -> MeetingAgendaItem:
    return cast(
        MeetingAgendaItem,
        await client.update_meeting_agenda_item(
            item, payload, _written_under(meeting_id, item)
        ),
    )


async def delete_meeting_agenda_item(
    client: Any, meeting_id: int, item: MeetingAgendaItem
) -> None:
    await client.delete_meeting_agenda_item(
        item["id"], _written_under(meeting_id, item)
    )


async def server_name(client: Any) -> str:
    """The server for a sentence about what it doesn't offer: "OpenProject
    16.6.10", or "this OpenProject" when its version is hidden from the API
    key or can't be read."""
    version, _ = await _known_version(client)
    return f"OpenProject {version}" if version else "this OpenProject"


def _meeting_time_filter(variant: str, timing: str) -> dict[str, Any]:
    if variant == "operator":  # OpenProject 17.6+
        return {"time": {"operator": timing, "values": []}}
    value = "future" if timing == "upcoming" else "past"  # 15 to 17.5
    return {"time": {"operator": "=", "values": [value]}}


async def get_meetings(
    client: Any,
    timing: str,
    other_filters: list[dict[str, Any]],
    sort_by: str,
    offset: int,
    page_size: int,
) -> Collection[Meeting]:
    """One page of the ``timing`` meetings ("upcoming", "past" or "all"), with
    whichever form of the time filter the server supports; which one is
    remembered per client.

    "upcoming" are the meetings that haven't ended, "past" those that have
    started, on every version (time_filter.rb): a meeting going on now is
    both.

    Raises:
        OpenProjectAPIError: the first error if no form is accepted, or any
            non-validation error immediately.
    """
    if timing == "all":
        filters = json.dumps(other_filters) if other_filters else None
        everything: Collection[Meeting] = await client.get_meetings(
            filters, sort_by, offset, page_size
        )
        return everything
    cache = _cache(client)
    variants = sorted(
        ("operator", "value"), key=lambda v: v != cache.get("meeting_time_filter")
    )
    first_error: Exception | None = None
    for variant in variants:
        filters = json.dumps([*other_filters, _meeting_time_filter(variant, timing)])
        try:
            result: Collection[Meeting] = await client.get_meetings(
                filters, sort_by, offset, page_size
            )
        except Exception as exc:
            if not _is_rejected_query(exc):
                raise
            first_error = first_error or exc
            continue
        cache["meeting_time_filter"] = variant
        return result
    # variants is never empty, so every way here passed through the except
    raise first_error or RuntimeError("no meeting time filter form was tried")
