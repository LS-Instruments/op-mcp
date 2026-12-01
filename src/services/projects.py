"""Project queries: tool parameters -> OpenProject filters (issue #43)."""

from typing import List, Optional

from src.services.filters import Filter, compact, where


def list_filters(
    active_only: bool = True, name_contains: Optional[str] = None
) -> List[Filter]:
    """Active projects only (if asked), whose name or identifier contains a text."""
    text = (name_contains or "").strip()
    return compact(
        where("active", "=", ["t"]) if active_only else None,
        where("name_and_identifier", "~", [text]) if text else None,
    )
