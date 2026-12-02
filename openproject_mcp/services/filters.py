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
from collections.abc import Sequence
from typing import Any

from openproject_mcp.params import as_list

Filter = dict[str, dict[str, Any]]
FilterValue = str | int


def where(field: str, operator: str, values: Sequence[FilterValue] = ()) -> Filter:
    """One filter; values are sent as strings, as the API expects."""
    return {field: {"operator": operator, "values": [str(v) for v in values]}}


def any_of(field: str, ids: Sequence[int | str] | str | None) -> Filter | None:
    """``field`` equal to any of ``ids``, or None for no IDs (None, [] or "").

    A comma-separated string ("3,4") is accepted too (params.as_list).
    """
    values = [str(i).strip() for i in (as_list(ids) or []) if str(i).strip()]
    return where(field, "=", values) if values else None


def between(field: str, after: str | None, before: str | None) -> Filter:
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


def compact(*filters: Filter | None) -> list[Filter]:
    """The given filters in order, without the Nones."""
    return [f for f in filters if f is not None]


def order_by(*criteria: tuple[str, str]) -> str:
    """The ``sortBy`` query value, e.g. order_by(("dueDate", "asc")).

    The server sorts before paging, so the first page holds the first items
    of the whole result, not of an arbitrary page.
    """
    return json.dumps([list(c) for c in criteria])


def encode(filters: Sequence[Filter]) -> str | None:
    """The ``filters`` query value: JSON, or None for no filters."""
    return json.dumps(list(filters)) if filters else None
