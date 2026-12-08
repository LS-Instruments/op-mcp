"""From OpenProject's HAL responses to result models (ADR 0002, part 2; D9).

Pure functions from the TypedDicts in ``api/types.py`` (and the windows the
tools page with) to the models in ``openproject_mcp.results``. What differs
between OpenProject versions goes through ``compat``, as everywhere else.
The mappers import only ``results``, ``api.types`` and ``compat``
(``tests/test_layers.py``), so a mapping fix never looks like a contract
change: the contract is ``results/``.
"""

from openproject_mcp.mapping.base import (
    UNDISCLOSED,
    date_of,
    hours_of,
    id_of_href,
    page_of_fetch_all,
    page_of_list,
    page_of_matching_window,
    page_of_window,
    principal_kind_of_href,
    ref_of_link,
    ref_of_resource,
    sent_link,
    timestamp_of,
)

__all__ = [
    "UNDISCLOSED",
    "date_of",
    "hours_of",
    "id_of_href",
    "page_of_fetch_all",
    "page_of_list",
    "page_of_matching_window",
    "page_of_window",
    "principal_kind_of_href",
    "ref_of_link",
    "ref_of_resource",
    "sent_link",
    "timestamp_of",
]
