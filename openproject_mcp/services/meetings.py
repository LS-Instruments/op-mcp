"""Meeting queries (#661)."""

from typing import Literal

from openproject_mcp.services.filters import Filter, compact, order_by, where

# Which meetings list_meetings lists, by their time.
Timing = Literal["upcoming", "past", "all"]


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
