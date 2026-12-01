"""OpenProject durations.

OpenProject returns a time entry's ``hours`` as an ISO-8601 duration string
(e.g. "PT4H", "PT1H30M"), not a number.
"""

import math
import re
from typing import Any

_ISO8601_DURATION = re.compile(
    r"^P(?:([\d.]+)D)?(?:T(?:([\d.]+)H)?(?:([\d.]+)M)?(?:([\d.]+)S)?)?$"
)


def hours_to_float(value: Any) -> float:
    """Convert an OpenProject duration to a number of hours.

    Time-entry ``hours`` come back as an ISO-8601 duration string such as
    ``"PT4H"`` or ``"PT1H30M"``. Returns ``0.0`` for missing/empty or
    unparseable values so one malformed entry can't break the whole
    listing; numbers, and strings holding a plain number, pass through.
    """
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    match = _ISO8601_DURATION.match(text)
    if not match:
        try:
            number = float(text)
        except ValueError:
            return 0.0
        return number if math.isfinite(number) else 0.0
    days, hours, minutes, seconds = (float(g) if g else 0.0 for g in match.groups())
    return days * 24 + hours + minutes / 60 + seconds / 3600
