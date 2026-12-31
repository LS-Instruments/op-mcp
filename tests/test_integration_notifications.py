"""The notification tools against a real OpenProject (#55).

OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_notifications.py -m integration -v
"""

import asyncio

import pytest

from openproject_mcp.client import OpenProjectClient
from openproject_mcp.services import notifications as queries
from openproject_mcp.services import users as user_queries
from openproject_mcp.services.filters import encode

pytestmark = pytest.mark.integration


async def test_notifications(openproject_instance, call_tool):
    """Two people get a work package each; one reads theirs, marks one and
    all read and unread, and can't touch the other's."""
    instance = openproject_instance
    if instance is None or not instance.container:
        pytest.skip("needs the container: the API can't mint another user's key")

    async def request(method, path, body=None):
        return await asyncio.to_thread(instance.request, method, path, body)

    project = await asyncio.to_thread(
        instance.create_scratch_project, "mcp-notifications"
    )
    pid = project["id"]
    type_id = await asyncio.to_thread(instance.type_id, pid)
    ada, bo = [
        await asyncio.to_thread(instance.create_user_with_token) for _ in range(2)
    ]
    async with OpenProjectClient(instance.url, instance.api_key) as admin:
        roles = await admin.get_roles(encode(user_queries.project_role_filters()))
    role = next(r for r in roles["_embedded"]["elements"] if r["name"] == "Member")
    for user in (ada, bo):
        await request(
            "POST",
            "/memberships",
            {
                "_links": {
                    "principal": {"href": f"/api/v3/users/{user['id']}"},
                    "project": {"href": f"/api/v3/projects/{pid}"},
                    "roles": [{"href": f"/api/v3/roles/{role['id']}"}],
                }
            },
        )
    work = [
        await request(
            "POST",
            "/work_packages",
            {
                "subject": subject,
                "_links": {
                    "project": {"href": f"/api/v3/projects/{pid}"},
                    "type": {"href": f"/api/v3/types/{type_id}"},
                    "assignee": {"href": f"/api/v3/users/{user['id']}"},
                },
            },
        )
        for subject, user in (("First", ada), ("Second", ada), ("Other", bo))
    ]

    async with (
        OpenProjectClient(instance.url, ada["api_key"]) as key,
        OpenProjectClient(instance.url, bo["api_key"]) as other,
    ):

        async def call(tool, client=key, **arguments):
            answer = await call_tool(tool, arguments, client)
            assert not answer.is_error, answer.content[0].text
            return answer.structured_content

        async def ids(client=key, **arguments):
            listed = await call("list_notifications", client, **arguments)
            return [item["id"] for item in listed["items"]]

        async def refused(**arguments):
            answer = await call_tool("mark_notifications_read", arguments, key)
            assert answer.is_error, answer.content[0].text
            return answer.content[0].text

        # OpenProject writes them in background jobs, before 17.0 two for each
        # new work package. When those run at once, each writes a notification
        # of its own for the same activity, so this expects one or more. A
        # late job would add one, or make one unread again: wait until nothing
        # has changed for a while.
        expected = {work[0]["id"], work[1]["id"]}
        listed, before, quiet = {"items": []}, None, 0
        for _ in range(90):
            listed = await call("list_notifications")
            now = (listed["items"], await ids(other))
            quiet = quiet + 1 if now == before else 0
            before = now
            found = {item["work_package"]["id"] for item in listed["items"]}
            if quiet >= 5 and found == expected and now[1]:
                break
            await asyncio.sleep(1)
        shown = "\n".join(
            f"notification {item['id']}: work package {item['work_package']['id']},"
            f" activity {item['activity_id']}, {item['reason']}, {item['created_at']}"
            for item in listed["items"]
        )
        mine = [item["id"] for item in listed["items"]]
        assert {i["work_package"]["id"] for i in listed["items"]} == expected, shown
        assert {item["reason"] for item in listed["items"]} == {"assigned"}, shown
        # Newest first, and each of them once.
        assert mine == sorted(set(mine), reverse=True), shown
        # One activity for each work package, however many notifications.
        assert len({item["activity_id"] for item in listed["items"]}) == 2, shown

        newest, *rest = mine
        assert await ids(reasons=["assigned"], project_id=pid) == mine
        others = [reason for reason in queries.REASONS if reason != "dateAlert"]
        assert await ids(reasons=others) == mine
        assert await ids(reasons=["mentioned"]) == []
        # As the description says: a project that doesn't exist has none.
        assert await ids(project_id=99_999_999) == []

        for _ in range(2):  # the second time changes nothing
            marked = await call("mark_notifications_read", notification_ids=[newest])
            assert marked["notification_ids"] == [newest]
            assert marked["unread_count"] == len(rest)
        assert await ids() == rest
        assert await ids(show="read") == [newest]
        assert await ids(show="all") == mine

        foreign = await ids(other)
        text = await refused(notification_ids=[rest[0], foreign[0]])
        assert text.startswith("Not found: ") and "Nothing was changed" in text
        assert await ids() == rest
        assert (await refused()).startswith("Invalid input: ")
        assert await ids() == rest

        everything = await call("mark_notifications_read", mark_all=True)
        assert everything["unread_count"] == 0
        assert await ids(other) == foreign
        back = await call("mark_notifications_read", mark_all=True, read=False)
        assert back["unread_count"] == len(mine)
        assert back["notification_ids"] is None
