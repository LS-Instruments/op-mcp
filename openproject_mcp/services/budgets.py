"""Budget queries: tool parameters -> OpenProject filters (#63)."""

from openproject_mcp.services.filters import Filter, status, where


def filed_filters(budget_id: int) -> list[Filter]:
    """Every work package filed under a budget, closed ones too: what they
    cost was spent."""
    return [status(active_only=False), where("budget", "=", [str(budget_id)])]
