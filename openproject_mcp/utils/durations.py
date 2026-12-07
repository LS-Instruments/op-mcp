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
    ``"PT4H"`` or ``"PT1H30M"``. Returns ``0.0`` for missing/empty,
    unparseable or non-finite values so one malformed entry can't break the
    whole listing; numbers, and strings holding a plain number, pass
    through. Lenient, as 1.x read hours, for the text's formatters and the
    deletion report; the mappers' ``hours_of`` raises instead.
    """
    try:
        hours = hours_of(value)
    except ValueError:  # the mappers' read is strict; this one stays lenient
        return 0.0
    return 0.0 if hours is None else hours
