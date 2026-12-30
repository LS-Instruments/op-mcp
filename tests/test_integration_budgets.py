"""list_budgets against a real OpenProject (#63): what was spent on a budget,
by time logged at an hourly rate and by booked units, as an administrator, as
a member who may not see labor costs, and in a project without the module.

The API can't create budgets, rates or unit costs, so the test makes them in
the container. The amounts' currency format differs by version, so only the
numbers are compared.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_budgets.py -m integration -v
"""

import asyncio
import secrets

import openproject_container as oc
import pytest

from openproject_mcp.client import OpenProjectClient

pytestmark = pytest.mark.integration


async def test_what_was_spent_on_a_budget(openproject_instance, call_tool):
    if openproject_instance is None or not openproject_instance.container:
        pytest.skip("needs the container: the API can't create budgets")
    project = await asyncio.to_thread(
        openproject_instance.create_scratch_project, "mcp-budgets"
    )
    pid = project["id"]
    type_id = await asyncio.to_thread(openproject_instance.type_id, pid)
    work = [
        await asyncio.to_thread(
            openproject_instance.request,
            "POST",
            "/work_packages",
            {
                "subject": subject,
                "_links": {
                    "project": {"href": f"/api/v3/projects/{pid}"},
                    "type": {"href": f"/api/v3/types/{type_id}"},
                },
            },
        )
        for subject in ("Open work", "Closed work")
    ]
    member = await asyncio.to_thread(openproject_instance.create_user_with_token)
    foreman = await asyncio.to_thread(openproject_instance.create_user_with_token)
    ruby = f"""
project = Project.find({int(pid)}); admin = User.find_by(login: 'admin'); User.current = admin
project.enabled_module_names = (project.enabled_module_names + ['budgets', 'costs']).uniq
project.save!
user = User.find({int(member["id"])})
role = ProjectRole.create!(name: 'MCP {secrets.token_hex(4)}', permissions: %i[view_work_packages view_budgets log_own_time view_cost_entries view_cost_rates])
Member.create!(project: project, principal: user, roles: [role])
labor = ProjectRole.create!(name: 'MCP {secrets.token_hex(4)}', permissions: %i[view_work_packages view_budgets view_time_entries view_hourly_rates])
Member.create!(project: project, principal: User.find({int(foreman["id"])}), roles: [labor])
open, closed = WorkPackage.find({int(work[0]["id"])}), WorkPackage.find({int(work[1]["id"])})
used = Budget.create!(project: project, author: admin, subject: 'MCP prototype', description: 'x', fixed_date: Date.today)
Budget.create!(project: project, author: admin, subject: 'MCP tooling', description: 'x', fixed_date: Date.today)
[open, closed].each {{ |wp| wp.update_columns(budget_id: used.id) }}
closed.update_columns(status_id: Status.all.detect {{ |s| s.respond_to?(:is_closed) ? s.is_closed : s.closed? }}.id)
who = HourlyRate.new.respond_to?(:principal=) ? :principal : :user
HourlyRate.create!(project: project, who => user, valid_from: Date.today - 30, rate: 50)
on = ->(entry, wp) {{ entry.respond_to?(:entity=) ? entry.entity = wp : entry.work_package = wp; entry.save! }}
[open, closed].each do |wp|
  on.(TimeEntry.new(project: project, user: user, logged_by: admin, activity: TimeEntryActivity.first, hours: 3, spent_on: Date.today), wp)
end
type = CostType.create!(name: 'MCP unit {secrets.token_hex(4)}', unit: 'piece', unit_plural: 'pieces')
CostRate.create!(cost_type: type, valid_from: Date.today - 30, rate: 20)
on.(CostEntry.new(project: project, user: user, logged_by: admin, cost_type: type, units: 2, spent_on: Date.today, comments: ''), open)
puts 'SPENT'
"""
    made = await asyncio.to_thread(
        oc.rails_runner, openproject_instance.container, ruby
    )
    assert "SPENT" in made.stdout, made.stderr[-500:]

    async def listed(api_key, project_id=pid):
        async with OpenProjectClient(openproject_instance.url, api_key) as client:
            return await call_tool("list_budgets", {"project_id": project_id}, client)

    def costs(result):
        assert not result.is_error, result.content[0].text
        return {
            item["subject"]: [item["work_package_count"]]
            + [
                amount and float(amount.split()[0])
                for amount in (
                    item["labor_costs"],
                    item["material_costs"],
                    item["overall_costs"],
                )
            ]
            for item in result.structured_content["items"]
        }

    # The closed work counts: 2 x 3 h at 50, and 2 pieces at 20.
    everything = costs(await listed(openproject_instance.api_key))
    assert everything == {
        "MCP prototype": [2, 300, 40, 340],
        "MCP tooling": [0, 0, 0, 0],
    }
    result = await listed(member["api_key"])
    assert costs(result)["MCP prototype"] == [2, None, 40, None]
    (notice,) = result.structured_content["notices"]
    assert notice["code"] == "labor_costs_hidden"
    result = await listed(foreman["api_key"])
    assert costs(result)["MCP prototype"] == [2, 300, None, None]
    (notice,) = result.structured_content["notices"]
    assert notice["code"] == "unit_costs_hidden"

    other = await asyncio.to_thread(openproject_instance.create_scratch_project)
    refused = await listed(openproject_instance.api_key, other["id"])
    assert refused.is_error and "Budgets module" in refused.content[0].text
