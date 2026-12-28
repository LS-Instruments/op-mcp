"""The Markdown of the budget results (tools/budgets.py, #63).

A budget's subject is printed on one line and quoted when it could read as
list syntax (``list_value``). Costs the API key may not see read "not shown",
never as a zero.
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    list_value,
    notices_block,
    pagination_footer,
    truncation_warning,
)
from openproject_mcp.results.budgets import BudgetItem, BudgetList

NOUN, SINGULAR = "budgets", "budget"


def _budget(item: BudgetItem) -> str:
    count = item.work_package_count
    filed = f"{count} work package{'' if count == 1 else 's'}"
    labor = item.labor_costs or "not shown (the API key may not see them)"
    material = item.material_costs or (
        "not shown (no cost types, or the API key may not see them)"
    )
    overall = item.overall_costs or "not shown (they would leave costs out)"
    return (
        f"- **{list_value(item.subject)}** (ID: {item.id})\n"
        f"  Spent on {filed}: {overall}\n"
        f"  Labor costs: {labor}\n"
        f"  Unit costs: {material}\n"
    )


@render.register
def _(result: BudgetList) -> str:
    footer = pagination_footer(result.page, NOUN, singular=SINGULAR)
    if not result.items:
        head = f"✅ No {NOUN} on this page.\n" if footer else f"No {NOUN} found."
        return head + footer + notices_block(result.notices)
    text = "✅ **Budgets of the project, with what was spent:**\n\n"
    text += truncation_warning(result.page, NOUN)
    text += "".join(_budget(item) for item in result.items)
    return text + footer + notices_block(result.notices)
