"""OpenProject API v3 filters (issue #43).

A filter list is ``[{"<field>": {"operator": "<op>", "values": [...]}}, ...]``,
sent JSON-encoded as the ``filters`` query parameter. The helpers here build
the common ones; the services compose them, so tools never assemble filter
JSON themselves.

Operators used: ``=`` (any of the values), ``o`` / ``*`` (open / any status),
``!*`` (none set), ``**`` (search), ``<>d`` (between two dates, both included;
an empty value leaves that side open), ``<t-`` / ``<t`` (more / less than N
days ago), ``>=`` / ``<=`` (numbers).
"""

import json
from typing import Any, Dict, List, Optional, Sequence, Union

Filter = Dict[str, Dict[str, Any]]
FilterValue = Union[str, int]


def where(field: str, operator: str, values: Sequence[FilterValue] = ()) -> Filter:
    """One filter; values are sent as strings, as the API expects."""
    return {field: {"operator": operator, "values": [str(v) for v in values]}}


def any_of(field: str, ids: Optional[str]) -> Optional[Filter]:
    """``field`` equal to any ID in a comma-separated list ("3, 4"), or None.

    Blank entries are ignored, so "" or " , " gives no filter at all.
    """
    values = [part.strip() for part in (ids or "").split(",") if part.strip()]
    return where(field, "=", values) if values else None


def between(field: str, after: Optional[str], before: Optional[str]) -> Filter:
    """``field`` between two ISO dates, both included; None leaves that side open."""
    return where(field, "<>d", [after or "", before or ""])


def status(active_only: bool) -> Filter:
    """Open work only, or every status (open and closed)."""
    return where("status", "o" if active_only else "*")


OPEN = status(True)

# Overdue = due one or more days before today. "<t-" ("days ago") is relative
# to the server's today, so the client's clock and time zone don't matter, and
# it has no lower bound (#95).
OVERDUE = where("dueDate", "<t-", ["1"])


def compact(*filters: Optional[Filter]) -> List[Filter]:
    """The given filters in order, without the Nones."""
    return [f for f in filters if f is not None]


def encode(filters: Sequence[Filter]) -> Optional[str]:
    """The ``filters`` query value: JSON, or None for no filters."""
    return json.dumps(list(filters)) if filters else None
