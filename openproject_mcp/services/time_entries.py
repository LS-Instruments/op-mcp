"""Time entry queries (issue #43).

The work package filter differs by OpenProject version and is chosen in
openproject_mcp/compat.py (get_time_entries_for_work_package); these are the others.
"""

from openproject_mcp.services.filters import Filter, between, compact, where


def list_filters(
    user_id: int | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
) -> list[Filter]:
    """Time entries of one user, spent between two dates (either side may be open)."""
    return compact(
        where("user_id", "=", [user_id]) if user_id else None,
        between("spent_on", from_date, to_date) if from_date or to_date else None,
    )
