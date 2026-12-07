"""OpenProject durations.

OpenProject returns a time entry's ``hours`` as an ISO-8601 duration string
(e.g. "PT4H", "PT1H30M"), not a number. The parser is the mappers'
(``mapping.hours_of``), where it stays when utils goes (ADR 0002, part 2).
"""

from typing import Any

from openproject_mcp.mapping import hours_of


def hours_to_float(value: Any) -> float:
    """Convert an OpenProject duration to a number of hours.

    Time-entry ``hours`` come back as an ISO-8601 duration string such as
    ``"PT4H"`` or ``"PT1H30M"``. Returns ``0.0`` for missing/empty or
    unparseable values so one malformed entry can't break the whole
    listing; numbers, and strings holding a plain number, pass through.
    """
    hours = hours_of(value)
    return 0.0 if hours is None else hours
