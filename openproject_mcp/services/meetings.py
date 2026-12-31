"""Meeting queries (#661)."""

from collections.abc import Iterable
from datetime import datetime
from typing import Any, Literal

from openproject_mcp.arguments import InvalidArgument
from openproject_mcp.services.filters import Filter, compact, order_by, where

# Which meetings list_meetings lists, by their time.
Timing = Literal["upcoming", "past", "all"]

# The states a meeting is given. "cancelled" isn't one: OpenProject would take
# it, and the meeting couldn't be found any more; delete_meeting cancels.
State = Literal["draft", "open", "in_progress", "closed"]


def list_filters(project_id: int | None = None) -> list[Filter]:
    """Meetings of one project, or of every project the API key can see.

    The time filter is added by ``compat.get_meetings``: its form depends on
    the OpenProject version. The state filter exists only from OpenProject 18
    on, and ``dates_interval`` answers 500 with an open side (checked on
    18.0.2), so neither is used.
    """
    return compact(where("project_id", "=", [project_id]) if project_id else None)


def order(timing: Timing) -> str:
    """The next meeting first for the upcoming ones, else the latest first.
    The ID breaks ties, so that pages don't overlap."""
    way = "asc" if timing == "upcoming" else "desc"
    return order_by(("start_time", way), ("id", way))


def start(starts_at: datetime) -> str:
    """A start as OpenProject takes it. It must say its offset from UTC: a time
    without one would be read as UTC, and the meeting be hours off."""
    if starts_at.utcoffset() is None:
        raise InvalidArgument(
            f"starts_at '{starts_at.isoformat()}' has no offset from UTC: give the "
            "user's, such as 2027-03-04T14:00:00+01:00, or Z for UTC"
        )
    return starts_at.isoformat()


def minutes(duration_hours: float) -> int:
    """A duration as whole minutes, what OpenProject keeps."""
    exact = duration_hours * 60
    if abs(exact - round(exact)) > 1e-6:
        raise InvalidArgument(
            f"duration_hours {duration_hours} is not a whole number of minutes "
            "(0.25 is 15 minutes)"
        )
    return round(exact)


def duration(duration_hours: float) -> str:
    """A meeting's length as OpenProject takes it: "PT90M"."""
    return f"PT{minutes(duration_hours)}M"


def users(user_ids: Iterable[int]) -> list[dict[str, Any]]:
    """The links of these users, each once."""
    return [user(user_id) for user_id in dict.fromkeys(user_ids)]


def user(user_id: int) -> dict[str, Any]:
    return {"href": f"/api/v3/users/{user_id}"}
