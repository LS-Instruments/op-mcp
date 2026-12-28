"""Budgets and what was spent on them, as the budget tools' results (#63).

The sums of a work package list always carry all three amounts, and count
costs the API key may not see as zero. A work package carries ``laborCosts``
only when the key may see labor costs, and ``materialCosts`` only when it may
see unit costs and, from 17 on, OpenProject has a cost type. It carries
``overallCosts`` when the key may see either (from 17 on, with a cost type
too): there without ``materialCosts``, it means that unit costs exist but
are hidden (costs_api_user_permission_check.rb, 15-18). Permissions are the
project's, so the first work package answers for all. Without one there is nothing to
hide, and the sums stand.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from openproject_mcp.api.types import Budget, SummedWorkPackages
from openproject_mcp.mapping.base import page_of_window
from openproject_mcp.results import Notice
from openproject_mcp.results.budgets import BudgetItem, BudgetList

_LABOR_HIDDEN = Notice(
    code="labor_costs_hidden",
    field="labor_costs",
    message="The API key's user may not see this project's labor costs, so "
    "they and the overall costs are left out. Seeing them takes the "
    'permissions "View spent time" and "View all hourly rates" in the project, '
    'and its "Time and costs" module on.',
)
_UNIT_HIDDEN = Notice(
    code="unit_costs_hidden",
    field="material_costs",
    message="The API key's user may not see this project's unit costs, so "
    "they and the overall costs are left out. Seeing them takes the "
    'permissions "View booked costs" and "View cost rates" in the project.',
)


def _unit_costs_hidden(first: Mapping[str, Any]) -> bool:
    """Whether unit costs exist that the API key may not see."""
    return "overallCosts" in first and "materialCosts" not in first


def budget(item: Budget, filed: SummedWorkPackages) -> BudgetItem:
    """A budget, with the sums of the work packages filed under it."""
    sums = filed["totalSums"]
    first = next(iter(filed["_embedded"]["elements"]), None)
    labor = first is None or "laborCosts" in first
    material = first is None or "materialCosts" in first
    whole = first is None or (labor and not _unit_costs_hidden(first))
    return BudgetItem(
        id=item["id"],
        subject=item["subject"],
        work_package_count=filed["total"],
        labor_costs=sums["laborCosts"] if labor else None,
        material_costs=sums["materialCosts"] if material else None,
        overall_costs=sums["overallCosts"] if whole else None,
    )


def budget_list(
    listed: Sequence[tuple[Budget, SummedWorkPackages]], *, offset: int, total: int
) -> BudgetList:
    """The budgets from ``offset`` on, of the project's ``total``."""
    items = [budget(item, filed) for item, filed in listed]
    page = page_of_window(
        {"total": total, "_embedded": {"elements": [item for item, _ in listed]}},
        offset,
    )
    firsts = [w for _, filed in listed for w in filed["_embedded"]["elements"][:1]]
    notices = []
    if any("laborCosts" not in first for first in firsts):
        notices.append(_LABOR_HIDDEN)
    if any(_unit_costs_hidden(first) for first in firsts):
        notices.append(_UNIT_HIDDEN)
    return BudgetList(items=items, page=page, notices=notices)
