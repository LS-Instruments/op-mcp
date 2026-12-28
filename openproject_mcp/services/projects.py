"""Project queries: tool parameters -> OpenProject filters (issue #43)."""

from openproject_mcp.services.filters import Filter, compact, where


def list_filters(
    active_only: bool = True,
    name_contains: str | None = None,
    parent_id: int | None = None,
) -> list[Filter]:
    """Active projects only (if asked), whose name or identifier contains a
    text, the direct subprojects of a project (if asked)."""
    text = (name_contains or "").strip()
    return compact(
        where("active", "=", ["t"]) if active_only else None,
        where("name_and_identifier", "~", [text]) if text else None,
        where("parent_id", "=", [str(parent_id)]) if parent_id else None,
    )


def storage_filters(project_id: int) -> list[Filter]:
    """The file storages of one project (#540)."""
    return [where("projectId", "=", [str(project_id)])]
