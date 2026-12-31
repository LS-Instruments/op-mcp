"""The watcher tools against a real OpenProject (#53).

OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_watchers.py -m integration -v
"""

import asyncio
import secrets

import openproject_container as oc
import pytest

from openproject_mcp.client import OpenProjectClient

pytestmark = pytest.mark.integration

MISSING = 99_999_999


async def test_watchers(openproject_instance, call_tool):
    """Candidates, add, list and remove, each change twice; a watcher whose
    account is locked; and who is refused: someone outside the project, and a
    member without the watcher permissions, who can still add and remove
    themself."""
    if openproject_instance is None or not openproject_instance.container:
        pytest.skip("needs the container: the API can't create roles")
    project = await asyncio.to_thread(
        openproject_instance.create_scratch_project, "mcp-watchers"
    )
    pid = project["id"]
    type_id = await asyncio.to_thread(openproject_instance.type_id, pid)
    work = await asyncio.to_thread(
        openproject_instance.request,
        "POST",
        "/work_packages",
        {
            "subject": "Watched",
            "_links": {
                "project": {"href": f"/api/v3/projects/{pid}"},
                "type": {"href": f"/api/v3/types/{type_id}"},
            },
        },
    )
    adder, reader, outsider = [
        await asyncio.to_thread(openproject_instance.create_user_with_token)
        for _ in range(3)
    ]
    ruby = f"""
project = Project.find({int(pid)})
all = %i[view_work_packages view_work_package_watchers add_work_package_watchers delete_work_package_watchers]
{{{int(adder["id"])} => all, {int(reader["id"])} => %i[view_work_packages]}}.each do |user, permissions|
  role = ProjectRole.create!(name: "MCP {secrets.token_hex(4)} #{{user}}", permissions: permissions)
  Member.create!(project: project, principal: User.find(user), roles: [role])
end
puts 'JOINED'
"""
    made = await asyncio.to_thread(
        oc.rails_runner, openproject_instance.container, ruby
    )
    assert "JOINED" in made.stdout, made.stderr[-500:]
    wp = {"work_package_id": work["id"]}

    async with (
        OpenProjectClient(openproject_instance.url, adder["api_key"]) as key,
        OpenProjectClient(openproject_instance.url, reader["api_key"]) as reading,
    ):

        async def call(tool, client=key, **arguments):
            return await call_tool(tool, {**wp, **arguments}, client)

        async def ids(tool, **arguments):
            answer = await call(tool, **arguments)
            assert not answer.is_error, answer.content[0].text
            return {item["id"] for item in answer.structured_content["items"]}

        async def refused(tool, client=key, **arguments):
            answer = await call(tool, client, **arguments)
            assert answer.is_error, answer.content[0].text
            return answer.content[0].text

        assert {adder["id"], reader["id"]} <= await ids("list_available_watchers")
        first = await call("list_available_watchers", page_size=1)
        assert first.structured_content["page"]["next_offset"] == 1

        for _ in range(2):
            added = await call("add_work_package_watcher", user_id=reader["id"])
            assert not added.is_error, added.content[0].text
            assert added.structured_content["user"]["id"] == reader["id"]
        assert reader["id"] in await ids("list_work_package_watchers")
        assert reader["id"] not in await ids("list_available_watchers")

        for _ in range(2):
            gone = await call("remove_work_package_watcher", user_id=reader["id"])
            assert not gone.is_error, gone.content[0].text
        assert reader["id"] not in await ids("list_work_package_watchers")

        # The key can't see the outsider: from 17 on, OpenProject doesn't find
        # them; before, it says that they can't see the work package.
        text = await refused("add_work_package_watcher", user_id=outsider["id"])
        candidates = f"list_available_watchers (work_package_id={work['id']})"
        assert candidates in text, text
        if int(openproject_instance.core_version.split(".")[0]) >= 17:
            assert text.startswith("Not found: "), text
            assert f"user #{outsider['id']} doesn't exist, or this API key" in text
        else:
            assert text.startswith("Invalid input: "), text
            assert "not allowed to view" in text

        for tool, next_step in (
            ("add_work_package_watcher", candidates),
            (
                "remove_work_package_watcher",
                f"list_work_package_watchers (work_package_id={work['id']})",
            ),
        ):
            text = await refused(tool, user_id=MISSING)
            assert text.startswith("Not found: "), text
            assert f"user #{MISSING} doesn't exist, or this API key" in text
            assert next_step in text, text
            text = await refused(tool, user_id=reader["id"], work_package_id=MISSING)
            assert text.startswith("Not found: "), text
            assert f"work package #{MISSING} doesn't exist" in text

        for tool, permission in (
            ("list_work_package_watchers", "View watchers list"),
            ("list_available_watchers", "Add watchers"),
        ):
            text = await refused(tool, reading)
            assert text.startswith("Access denied: ") and permission in text
        for tool, permission in (
            ("add_work_package_watcher", "Add watchers"),
            ("remove_work_package_watcher", "Delete watchers"),
        ):
            text = await refused(tool, reading, user_id=adder["id"])
            assert text.startswith("Access denied: ") and permission in text
            own = await call(tool, reading, user_id=reader["id"])
            assert not own.is_error, own.content[0].text

        # A locked account keeps watching but isn't listed, and can't be added.
        added = await call("add_work_package_watcher", user_id=reader["id"])
        assert not added.is_error, added.content[0].text
        status, body = await asyncio.to_thread(
            openproject_instance.call, "POST", f"/users/{reader['id']}/lock"
        )
        assert status == 200, body
        assert reader["id"] not in await ids("list_work_package_watchers")
        gone = await call("remove_work_package_watcher", user_id=reader["id"])
        assert not gone.is_error, gone.content[0].text
        assert reader["id"] not in await ids("list_available_watchers")
        text = await refused("add_work_package_watcher", user_id=reader["id"])
        assert text.startswith("Invalid input: ") and "locked" in text, text
