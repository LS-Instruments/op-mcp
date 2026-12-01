"""User queries (issue #43)."""

from openproject_mcp.services.filters import Filter, compact, where


def list_filters(name: str | None = None, status: str | None = None) -> list[Filter]:
    """Users whose name contains a text, with a given status (e.g. "active")."""
    return compact(
        where("name", "~", [name]) if name else None,
        where("status", "=", [status]) if status else None,
    )
