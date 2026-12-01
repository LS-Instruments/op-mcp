"""Relation queries (issue #43)."""

from typing import List

from src.services.filters import Filter, where


def involving(work_package_id: int) -> List[Filter]:
    """Relations from or to one work package."""
    return [where("involved", "=", [work_package_id])]
