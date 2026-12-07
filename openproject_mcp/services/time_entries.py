"""Time entry queries (issue #43).

The work package filter differs by OpenProject version and is chosen in
openproject_mcp/compat.py (get_time_entries_for_work_package); these are the others.
"""

from openproject_mcp.arguments import InvalidArgument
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


def require_activity_context(
    work_package_id: int | None = None, project_id: int | None = None
) -> None:
    """``InvalidArgument`` unless a work package or a project was named: what
    list_time_entry_activities checks when OpenProject listed no activities,
    since it lists them per project."""
    if not (work_package_id or project_id):
        raise InvalidArgument(
            "OpenProject lists time entry activities per project. Pass the "
            "work_package_id (or project_id) the time will be logged on."
        )
