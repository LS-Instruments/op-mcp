"""Activities name the user who made each change, against a real OpenProject (#355).

OpenProject links an activity's user by its href alone; list_work_package_activities
and add_work_package_comment read each distinct user's name with GET /users/{id}.

- The API user's own changes carry its name (on the container, its token
  belongs to the admin login, #249). OpenProject may merge
  the API user's comment into its creation journal (same user, within the
  aggregation window), so the test doesn't count on two activities.
- On the container, a second, real user comments too: the admin key sees that
  user's name. The second user sees its own name, and the admin's as
  OpenProject shows it to a key that can't see every user: its name before
  16.6.2 (GET /users/{id} answered for any user); from 16.6.2 on its name
  only if the member's key may see the admin, else "Unknown" (404). Which
  it is depends on the instance, so the test asks OpenProject. Each user is
  given with their ID ("Ada Lovelace (ID: 3)", "Unknown (ID: 3)"; #277
  area 7).

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_activity_users.py -m integration -v
"""

import asyncio
import contextlib
import re

import pytest

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.client import OpenProjectClient

pytestmark = pytest.mark.integration


def _id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse an id from: {text!r}"
    return int(match.group(1))


def _version(version: str | None) -> tuple[int, ...] | None:
    return tuple(int(p) for p in re.findall(r"\d+", version or "")[:3]) or None


def _by_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("  By: ")]


@pytest.fixture
async def work_package(openproject_target, op_tool):
    """A work package the API user created; deleted afterwards."""
    wp_id = _id(
        await op_tool(
            "create_work_package",
            project_id=openproject_target.project_id,
            subject="[activity-users] wp",
            type_id=openproject_target.type_id,
        )
    )
    try:
        yield wp_id
    finally:
        with contextlib.suppress(Exception):
            await op_tool("delete_work_package", work_package_id=wp_id)


async def test_the_api_users_changes_carry_its_name(
    work_package, openproject_target, op_tool
):
    me = await openproject_target.client._request("GET", "/users/me")
    answer = await op_tool(
        "add_work_package_comment",
        work_package_id=work_package,
        comment="[activity-users] by me",
    )
    assert f"**Posted by**: {me['name']} (ID: {me['id']})\n" in answer, answer

    text = await op_tool("list_work_package_activities", work_package_id=work_package)
    lines = _by_lines(text)
    # OpenProject merges a comment made by the same user within its aggregation
    # window into the creation journal, so there may be only one activity.
    assert lines, text
    assert set(lines) == {f"  By: {me['name']} (ID: {me['id']})"}, text
    commented = [
        block
        for block in text.split("**Activity #")
        if "[activity-users] by me" in block
    ]
    assert len(commented) == 1, text
    assert f"  By: {me['name']} (ID: {me['id']})\n" in commented[0], text


async def test_each_user_is_named_as_the_key_may_see_them(
    work_package, openproject_target, openproject_instance, op_tool
):
    if openproject_target.source != "docker":
        pytest.skip("needs the container: it creates a user and mints its token")
    import openproject_container as oc

    admin = openproject_target.client
    me = await admin._request("GET", "/users/me")
    # The container's token is the admin's (tests/openproject_container.py,
    # #249), who is not a member of the scratch project.
    assert me.get("login") == oc.ADMIN_LOGIN, me.get("login")
    user = await asyncio.to_thread(openproject_instance.create_user_with_token)
    membership = None
    user_client = OpenProjectClient(openproject_instance.url, user["api_key"])
    try:
        roles = (await admin._request("GET", "/roles"))["_embedded"]["elements"]
        role = next((r["id"] for r in roles if r.get("name") == "Member"), None)
        assert role, f"no 'Member' role: {[r.get('name') for r in roles]}"
        membership = await admin.create_membership(
            {
                "project_id": openproject_target.project_id,
                "user_id": user["id"],
                "role_ids": [role],
            }
        )
        await user_client.add_work_package_comment(
            work_package_id=work_package, comment="[activity-users] by a member"
        )

        # The admin key sees every user.
        text = await op_tool(
            "list_work_package_activities", work_package_id=work_package
        )
        assert f"  By: {user['name']} (ID: {user['id']})" in _by_lines(text), text
        assert f"  By: {me['name']} (ID: {me['id']})" in _by_lines(text), text

        # The member sees its own name, and the admin's exactly when its key may
        # see the admin: always before 16.6.2; from 16.6.2 only if the admin is
        # a member of a project the member can see, which depends on the
        # instance (a kept container has other sessions' projects).
        text = await op_tool(
            "list_work_package_activities", user_client, work_package_id=work_package
        )
        version = _version(openproject_target.core_version)
        assert version is not None, openproject_target.core_version
        try:
            await user_client._request("GET", f"/users/{me['id']}")
            hidden = me["name"]
        except OpenProjectAPIError as error:
            assert error.status in (403, 404), error
            hidden = "Unknown"
        if version < (16, 6, 2):
            assert hidden == me["name"], "every user is visible before 16.6.2"
        assert _by_lines(text)[-1] == f"  By: {user['name']} (ID: {user['id']})", text
        assert set(_by_lines(text)[:-1]) == {f"  By: {hidden} (ID: {me['id']})"}, text
    finally:
        await user_client.aclose()
        if membership is not None:
            with contextlib.suppress(Exception):
                await admin._request("DELETE", f"/memberships/{membership['id']}")
        with contextlib.suppress(Exception):
            await asyncio.to_thread(
                openproject_instance.request, "DELETE", f"/users/{user['id']}"
            )
