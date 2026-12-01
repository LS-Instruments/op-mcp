"""User queries (issue #43)."""

from typing import List, Optional

from src.services.filters import Filter, compact, where


def list_filters(
    name: Optional[str] = None, status: Optional[str] = None
) -> List[Filter]:
    """Users whose name contains a text, with a given status (e.g. "active")."""
    return compact(
        where("name", "~", [name]) if name else None,
        where("status", "=", [status]) if status else None,
    )
