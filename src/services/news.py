"""News queries (issue #43)."""

import json
from typing import List, Optional

from src.services.filters import Filter, compact, where

NEWEST_FIRST = json.dumps([["created_at", "desc"]])


def list_filters(project_id: Optional[int] = None) -> List[Filter]:
    """News of one project, or of all projects."""
    return compact(where("project_id", "=", [project_id]) if project_id else None)
