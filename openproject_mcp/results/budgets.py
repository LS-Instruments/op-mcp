"""The results of the budget tools (tools/budgets.py).

OpenProject 15-18 give a budget's ID and subject; the planned amounts aren't
in the API. What was spent comes from the work packages filed under it: the
sums of their list. The amounts are text, formatted by OpenProject in the
instance's currency and the user's number format ("1,250.00 €"), and are
published as sent: reading a number back out of them would be a guess.

A sum counts only what the API key may see, as zero otherwise, without a
word. Each work package shows its own costs only when they may be seen, so
the first one tells the two apart: costs it doesn't show are null here, not
"0.00 €" (#63).
"""

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, ResultModel


class BudgetItem(ResultModel):
    """A project's budget and what was spent on it, as list_budgets shows it."""

    id: int = Field(description="Budget ID.")
    subject: str = Field(description="Its subject: the budget's name.")
    work_package_count: int = Field(
        description="How many work packages are filed under it, closed ones "
        "included, of those the API key can see."
    )
    labor_costs: str | None = Field(
        description="What the time logged on these work packages cost, as "
        "OpenProject formats it, with its currency. Only the time and the "
        "hourly rates the API key may see count: with permissions for its own "
        "alone, only its own. null when it may see none."
    )
    material_costs: str | None = Field(
        description="What the units booked on them cost (OpenProject's unit "
        "costs), formatted alike. Only the units the API key may see count, "
        "as for the labor costs. null when it may see none, or OpenProject "
        "has no cost types."
    )
    overall_costs: str | None = Field(
        description="Labor and unit costs together, formatted alike. null when "
        "the API key may not see one of the two, since the sum would leave it "
        "out."
    )


class BudgetList(ResultModel):
    """The budgets of a project that list_budgets found."""

    items: list[BudgetItem] = Field(description="The budgets.")
    page: Page = Field(description="Where these budgets sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")
