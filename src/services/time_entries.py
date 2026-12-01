"""Time entry queries (issue #43).

The work package filter differs by OpenProject version and is chosen in
src/compat.py (get_time_entries_for_work_package); these are the others.
"""

from typing import List, Optional

from src.services.filters import Filter, between, compact, where


def list_filters(
    user_id: Optional[int] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
) -> List[Filter]:
    """Time entries of one user, spent between two dates (either side may be open)."""
    return compact(
        where("user_id", "=", [user_id]) if user_id else None,
        between("spent_on", from_date, to_date) if from_date or to_date else None,
    )
