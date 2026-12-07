"""The mappers every area shares: references from HAL links, timestamps, and
the ``Page`` of each way op-mcp pages a list (utils/paging.py)."""

import re
import reprlib
from collections.abc import Mapping, Sequence, Sized
from datetime import date, datetime
from fractions import Fraction
from typing import Any, Protocol

from openproject_mcp.api.types import Collection
from openproject_mcp.results import Page, Ref, SentLink

# The href OpenProject sends for a linked resource the API key can't see, such
# as a parent project (checked on 15-17).
UNDISCLOSED = "urn:openproject-org:api:v3:undisclosed"


def id_of_href(href: str | None) -> int | None:
    """The ID at the end of an API href ("/api/v3/projects/42" -> 42); None
    for no href, the undisclosed URN, or an href that doesn't end in one.

    Only the ASCII digits 0-9 make an ID: ``str.isdigit()`` alone is true
    for "²", which ``int()`` refuses, and for "١٢", which it reads as 12
    (#358). The services have their own copy of this rule
    (``services.links``): a mapper may not import a service.
    """
    tail = (href or "").rstrip("/").rsplit("/", 1)[-1]
    if not (tail.isascii() and tail.isdigit()):
        return None
    try:
        return int(tail)
    except ValueError:  # over sys.int_max_str_digits: int() raises
        return None


# The kind of principal (a membership's member, for example) each resource
# segment names: OpenProject links a principal as .../api/v3/<segment>/<id>,
# the segment being the plural of its PrincipalType (checked on 15-18).
_PRINCIPAL_KINDS = {
    "users": "user",
    "groups": "group",
    "placeholder_users": "placeholder_user",
}


def principal_kind_of_href(href: str | None) -> str:
    """What the principal an href points to is: "user", "group" or
    "placeholder_user", from the path segment before the ID
    ("/api/v3/groups/7" -> "group").

    Only that segment counts, so an instance served under a path such as
    "/groups/op/" changes nothing. The href is read as ``id_of_href`` reads
    it, ignoring only a trailing "/". Anything else (no href, the undisclosed
    URN, an unknown segment) is "user", as the member list showed before;
    OpenProject itself never sends those for a principal link (it links even
    a missing principal under /users/).
    """
    segments = (href or "").rstrip("/").split("/")
    segment = segments[-2] if len(segments) > 1 else ""
    return _PRINCIPAL_KINDS.get(segment, "user")


def ref_of_link(link: Mapping[str, Any] | None) -> Ref | None:
    """The resource a HAL link points to.

    - None for no link or a link whose href is null: there is none
      (OpenProject marks "unassigned" or "top-level" that way). A linked
      resource the API key can't see also comes with a null href on some
      links (a work package's parent, checked on 17.9.8), and can't be told
      apart.
    - ``Ref(id=None, name=None)`` for the undisclosed URN: there is one, but
      the API key can't see it. The link's title then explains that; it is
      not the resource's name.
    - Otherwise the ID from the href (None if it doesn't end in one) and the
      link's title as the name (None without one).
    """
    if not link or not link.get("href"):
        return None
    href = str(link["href"])
    if href == UNDISCLOSED:
        return Ref(id=None, name=None)
    return Ref(id=id_of_href(href), name=link.get("title") or None)


def sent_link(links: Mapping[str, Any], name: str) -> SentLink | None:
    """Link ``name`` of ``_links`` as OpenProject sent it, for a hidden field
    whose Markdown prints its title or href (ADR 0004); None without it."""
    link = links.get(name)
    if link is None:
        return None
    return SentLink(href=link.get("href"), title=link.get("title"))


def timestamp_of(value: str | None) -> datetime | None:
    """A timestamp as OpenProject sends it ("2025-12-11T10:30:45.123Z"); None
    for none or "".

    OpenProject 15-18 write every timestamp in UTC with milliseconds
    (``utc.iso8601(3)``); ``presentation.sent_time`` writes it back in that
    form. Any ISO 8601 string is read, with its offset when it has one; one
    without an offset gives a naive ``datetime``.
    """
    return datetime.fromisoformat(value) if value else None


def date_of(value: str | None) -> date | None:
    """A date as OpenProject sends it ("2026-12-31"); None for none or ""."""
    return date.fromisoformat(value) if value else None


# An ISO 8601 duration as OpenProject writes one ("PT1H30M", "P1DT2H"). A
# "T" needs a part after it: ISO 8601 leaves the "T" out when there is none.
_ISO8601_DURATION = re.compile(
    r"^P(?:([\d.]+)D)?(?:T(?=[\d.])(?:([\d.]+)H)?(?:([\d.]+)M)?(?:([\d.]+)S)?)?$"
)


def hours_of(value: Any) -> float | None:
    """A duration as OpenProject sends it, in decimal hours ("PT1H30M" ->
    1.5; "P1DT2H" -> 26.0, a day being 24 hours, as OpenProject writes
    hours); None for none (a time entry whose timer is running).

    The float nearest the duration's exact hours (``exact_hours_of``), so
    "PT19M48S", the 0.33 hours a user logged, is 0.33, not the
    0.32999999999999996 that adding up its parts in floats gives.

    A number, or a string holding one, passes through. The read is strict
    (#277, Q6 (a); decided on the issue): a value that is neither none, a
    number nor an ISO 8601 duration with at least one part ("PT", "P1DT",
    a bool), or one that isn't finite or doesn't fit a float, raises
    ``ValueError``, so the answer is "Internal error" rather than hours
    op-mcp made up. OpenProject 15-18 never send one.
    ``utils.durations.hours_to_float`` keeps 1.x's lenient read (0.0) for
    the text and the deletion report.
    """
    hours = exact_hours_of(value)
    return None if hours is None else float(hours)


def exact_hours_of(value: Any) -> Fraction | None:
    """``hours_of``'s duration as an exact fraction of hours ("PT20M" ->
    1/3), refused as ``hours_of`` refuses it. Hours added up this way and
    turned into a float once carry no float noise: "PT6M" and "PT12M" make
    0.3, not 0.30000000000000004 (list_time_entries' ``total_hours``).
    OpenProject 15-18 send whole seconds (ADR 0005, Context), so every
    duration they send is exact here."""
    if value is None:
        return None
    hours = _hours(value)
    try:
        if hours is not None:
            float(hours)  # too large for a float: OverflowError
            return hours
    except OverflowError:
        pass
    # reprlib: a long value is cut, so the error stays one short line.
    raise ValueError(f"unreadable duration: {reprlib.repr(value)}")


def _hours(value: Any) -> Fraction | None:
    """``value`` in hours, exactly, if it reads as a finite duration, else
    None; not checked for fitting a float."""
    if isinstance(value, bool):  # a JSON true or false is not a number
        return None
    try:
        if isinstance(value, int | float):
            return Fraction(value)  # not finite: ValueError, OverflowError
        text = str(value).strip()
        match = _ISO8601_DURATION.match(text)
        if not match:
            float(text)  # what float doesn't read ("1/3") is no number
            return Fraction(text)  # "inf", "nan": ValueError
        if not any(match.groups()):  # "P": no part at all
            return None
        days, hours, minutes, seconds = (
            Fraction(g) if g else Fraction(0) for g in match.groups()
        )
    except ValueError, OverflowError:  # "garbage", "P1DT", a part "1.2.3"
        return None
    return days * 24 + hours + minutes / 60 + seconds / 3600


def ref_of_resource(resource: Mapping[str, Any] | None) -> Ref | None:
    """An embedded resource (``_embedded.status``, ``.assignee``...) as a
    reference: its ``id`` and ``name``. None when it isn't embedded."""
    if not resource:
        return None
    return Ref(id=resource.get("id"), name=resource.get("name") or None)


def _next_offset(offset: int, count: int, total: int | None) -> int | None:
    """Where the next page starts, if there is one to page to."""
    if count == 0 or total is None or offset + count >= total:
        return None
    return offset + count


def _elements(result: Mapping[str, Any]) -> Sequence[Any]:
    return (result.get("_embedded") or {}).get("elements") or []


def page_of_window(result: Collection[Any], offset: int) -> Page:
    """A window fetched with ``fetch_window``: the items from ``offset`` on,
    of a collection whose ``total`` OpenProject reports exactly."""
    count = len(_elements(result))
    total = result.get("total", count)
    return Page(
        offset=offset,
        count=count,
        total=total,
        total_exact=True,
        next_offset=_next_offset(offset, count, total),
        truncated=False,
    )


class MatchingWindowLike(Protocol):
    """What ``page_of_matching_window`` reads of a
    ``utils.paging.MatchingWindow``."""

    @property
    def elements(self) -> Sequence[Any]: ...

    @property
    def total(self) -> int: ...

    @property
    def complete(self) -> bool: ...

    @property
    def capped(self) -> bool: ...


def page_of_matching_window(window: MatchingWindowLike, offset: int) -> Page:
    """A window fetched with ``fetch_matching_window``: the items that passed
    a test op-mcp applies. Its total is a lower bound unless every item of
    the query was checked, and the scan may have stopped at its safety limit
    (``capped``): then there are more items that paging can't reach."""
    count = len(window.elements)
    return Page(
        offset=offset,
        count=count,
        total=window.total,
        total_exact=window.complete,
        next_offset=_next_offset(offset, count, window.total),
        truncated=window.capped,
    )


def page_of_fetch_all(result: Collection[Any]) -> Page:
    """A whole collection read by a client method that follows every page up
    to a safety limit: ``count`` items read of the ``total`` OpenProject
    reports. When the limit cut the list, ``truncated`` is set; there is no
    next page, because the tool takes no offset."""
    count = result.get("count", len(_elements(result)))
    total = result.get("total", count)
    return Page(
        offset=0,
        count=count,
        total=total,
        total_exact=True,
        next_offset=None,
        truncated=total > count,
    )


def page_of_list(items: Sized) -> Page:
    """A list returned whole, with no paging (statuses, types, roles...)."""
    return Page(
        offset=0,
        count=len(items),
        total=len(items),
        total_exact=True,
        next_offset=None,
        truncated=False,
    )
