"""Time entry queries (issue #43).

The work package filter differs by OpenProject version and is chosen in
openproject_mcp/compat.py (get_time_entries_for_work_package); these are the others.
"""

from openproject_mcp.services.filters import Filter, between, compact, where


def list_filters(
    user_id: int | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    project_id: int | None = None,
) -> list[Filter]:
    """Time entries of one project and one user, spent between two dates
    (either side may be open). OpenProject 15-18 take the project filter
    as "project" (and as "project_id"), and it leaves out the subprojects'
    time (recorded on each, #258)."""
    return compact(
        where("project", "=", [project_id]) if project_id else None,
        where("user_id", "=", [user_id]) if user_id else None,
        between("spent_on", from_date, to_date) if from_date or to_date else None,
    )
