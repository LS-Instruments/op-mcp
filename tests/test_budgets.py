"""list_budgets (#63): a project's budgets and what was spent on each.
Network-free.

OpenProject 15-18 give a budget's ID and subject only. What was spent is the
sums of the work packages filed under it (showSums=true), which count costs
the API key may not see as zero; a work package leaves those out, so the
first one tells hidden costs from none.
"""

import json
from urllib.parse import parse_qs, urlsplit

import pytest
from aioresponses import aioresponses
from fastmcp.exceptions import ToolError
from result_cases import EMPTY_COLLECTION, VERSIONS, load

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.client import OpenProjectClient

COSTS = ("laborCosts", "materialCosts", "overallCosts")


def _sums(labor="150.00 €", material="40.00 €", overall="190.00 €", *, total=2, shows):
    """A budget's work packages: their sums, and one that shows ``shows``."""
    amounts = dict(zip(COSTS, (labor, material, overall), strict=True))
    first = {"id": 5} | {name: amounts[name] for name in shows}
    return {
        "total": total,
        "totalSums": amounts,
        "_embedded": {"elements": [first] if total else []},
    }


class _Budgets:
    """A fake client: budgets 1 to ``count``, and the sums of each."""

    def __init__(self, count=1, sums=None, refused=None):
        self.count, self.refused = count, refused
        self.sums = sums or _sums(shows=COSTS)
        self.asked = []

    async def get_api_spec(self):
        return {"paths": {}}

    async def get_budgets(self, project_id):
        if self.refused:
            raise self.refused
        return {
            "total": self.count,
            "_embedded": {
                "elements": [
                    {"id": n, "subject": f"Budget {n}"}
                    for n in range(1, self.count + 1)
                ]
            },
        }

    async def get_cost_sums(self, project_id, filters, scope="projects"):
        self.asked.append(json.loads(filters))
        if isinstance(self.sums, Exception):
            raise self.sums
        return self.sums


async def test_what_was_spent_on_a_budget(call_tool):
    fake = _Budgets()
    result = await call_tool("list_budgets", {"project_id": 7}, fake)
    assert result.structured_content["items"] == [
        {
            "id": 1,
            "subject": "Budget 1",
            "work_package_count": 2,
            "labor_costs": "150.00 €",
            "material_costs": "40.00 €",
            "overall_costs": "190.00 €",
        }
    ]
    assert result.structured_content["notices"] == []
    assert fake.asked == [
        [
            {"status": {"operator": "*", "values": []}},
            {"budget": {"operator": "=", "values": ["1"]}},
        ]
    ]
    text = result.content[0].text
    assert "- **Budget 1** (ID: 1)\n  Spent on 2 work packages: 190.00 €\n" in text


async def test_hidden_labor_costs_are_not_a_zero(call_tool):
    """The sums say 0.00 € for them, and leave them out of the overall."""
    fake = _Budgets(
        sums=_sums("0.00 €", "40.00 €", "40.00 €", shows=("materialCosts",))
    )
    result = await call_tool("list_budgets", {"project_id": 7}, fake)
    (item,) = result.structured_content["items"]
    assert item["labor_costs"] is None and item["overall_costs"] is None
    assert item["material_costs"] == "40.00 €"
    (notice,) = result.structured_content["notices"]
    assert notice["code"] == "labor_costs_hidden"
    text = result.content[0].text
    assert "0.00 €" not in text.replace("40.00 €", "")
    assert "View all hourly rates" in text


async def test_without_cost_types_labor_is_the_overall(call_tool):
    """OpenProject 17+ without a cost type sends no unit costs."""
    fake = _Budgets(sums=_sums("150.00 €", "0.00 €", "150.00 €", shows=("laborCosts",)))
    result = await call_tool("list_budgets", {"project_id": 7}, fake)
    (item,) = result.structured_content["items"]
    assert (item["material_costs"], item["overall_costs"]) == (None, "150.00 €")
    assert result.structured_content["notices"] == []


async def test_hidden_unit_costs_are_not_left_out_silently(call_tool):
    """A key that may see labor costs but no unit costs: the work packages
    show overall costs without unit costs, and the sums count those as
    zero."""
    fake = _Budgets(
        sums=_sums(
            "150.00 €", "0.00 €", "150.00 €", shows=("laborCosts", "overallCosts")
        )
    )
    result = await call_tool("list_budgets", {"project_id": 7}, fake)
    (item,) = result.structured_content["items"]
    assert (item["labor_costs"], item["material_costs"], item["overall_costs"]) == (
        "150.00 €",
        None,
        None,
    )
    (notice,) = result.structured_content["notices"]
    assert notice["code"] == "unit_costs_hidden"


async def test_a_budget_without_work_has_spent_nothing(call_tool):
    fake = _Budgets(sums=_sums(*["0.00 €"] * 3, total=0, shows=()))
    result = await call_tool("list_budgets", {"project_id": 7}, fake)
    (item,) = result.structured_content["items"]
    assert item["work_package_count"] == 0
    assert {item[f"{kind}_costs"] for kind in ("labor", "material", "overall")} == {
        "0.00 €"
    }


async def test_only_the_page_asked_for_is_summed(call_tool):
    fake = _Budgets(count=7)
    result = await call_tool(
        "list_budgets", {"project_id": 7, "offset": 2, "page_size": 3}, fake
    )
    data = result.structured_content
    assert [item["id"] for item in data["items"]] == [3, 4, 5]
    assert (data["page"]["total"], data["page"]["next_offset"]) == (7, 5)
    assert len(fake.asked) == 3


async def test_no_budgets(call_tool):
    fake = _Budgets(count=0)
    result = await call_tool("list_budgets", {"project_id": 7}, fake)
    assert result.content[0].text == "No budgets found."
    assert fake.asked == []


async def test_a_refusal_names_the_module_and_the_permission(tool_text):
    fake = _Budgets(refused=OpenProjectAPIError(403, "You are not authorized."))
    with pytest.raises(ToolError) as raised:
        await tool_text("list_budgets", fake, project_id=7)
    text = str(raised.value)
    assert text.startswith("Access denied: Failed to list budgets of project #7: ")
    assert "Budgets module" in text and "View budgets" in text


async def test_an_invalid_key_is_reported_as_such(tool_text):
    fake = _Budgets(refused=OpenProjectAPIError(401, "Wrong key."))
    with pytest.raises(ToolError) as raised:
        await tool_text("list_budgets", fake, project_id=7)
    assert "Budgets module" not in str(raised.value)


async def test_failing_sums_fail_the_call(tool_text):
    fake = _Budgets(count=3, sums=OpenProjectAPIError(500, "down"))
    with pytest.raises(ToolError, match="Failed to list budgets of project #7: .*down"):
        await tool_text("list_budgets", fake, project_id=7)


@pytest.mark.parametrize("size", [0, 51])
async def test_the_page_size_is_limited(tool_text, size):
    with pytest.raises(ToolError, match="page_size"):
        await tool_text("list_budgets", _Budgets(), project_id=7, page_size=size)


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize(
    ("fixture", "count", "amounts"),
    [
        ("budget_work_packages", 1, ("150.00", "40.00", "190.00")),
        ("budget_work_packages_as_member", 1, (None, "40.00", None)),
        ("budget_work_packages_none", 0, ("0.00", "0.00", "0.00")),
    ],
)
async def test_the_recorded_budgets(version, fixture, count, amounts, call_tool):
    class _Recorded(_Budgets):
        async def get_budgets(self, project_id):
            return load(version, "budgets_collection")

    fake = _Recorded(sums=load(version, fixture))
    result = await call_tool("list_budgets", {"project_id": 7}, fake)
    items = result.structured_content["items"]
    assert [item["subject"] for item in items] == [
        "Contract prototype budget",
        "Contract tooling budget",
    ]
    currency = "EUR" if version in ("15", "16") else "€"
    for item in items:
        assert item["work_package_count"] == count
        assert (item["labor_costs"], item["material_costs"], item["overall_costs"]) == (
            tuple(amount and f"{amount} {currency}" for amount in amounts)
        )


@pytest.mark.parametrize("scope", ["projects", "workspaces"])
async def test_the_requests(scope):
    base = "https://op.example.test/api/v3"
    query = "pageSize=1&showSums=true&filters=%5B%5D"
    async with OpenProjectClient("https://op.example.test", "key") as client:
        with aioresponses() as http:
            http.get(f"{base}/projects/7/budgets", payload=EMPTY_COLLECTION)
            http.get(
                f"{base}/{scope}/7/work_packages?{query}", payload=EMPTY_COLLECTION
            )
            assert (await client.get_budgets(7))["total"] == 0
            await client.get_cost_sums(7, "[]", scope=scope)
            _, (_, url) = http.requests
    assert parse_qs(urlsplit(str(url)).query) == {
        "pageSize": ["1"],
        "showSums": ["true"],
        "filters": ["[]"],
    }
