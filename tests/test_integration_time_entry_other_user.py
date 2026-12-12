"""Logging time for a user who isn't a member of the project, against a real
OpenProject (#512).

OpenProject answers it differently by version. 16.6 accepts it from an
admin's key. 18.0 refuses it with a 422 ("The selected user doesn't have access to this work package", on the
user attribute), and the manual tests of 2.0.0rc2 saw 17.9.8 answer 403
MissingPermission, whose generic hint blamed the API key's user (an admin
there). create_time_entry words that 403 with both likely causes; the 422
already says what is wrong. Only a version that answers 403 runs the new
wording end to end; the unit tests cover it everywhere.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_time_entry_other_user.py -m integration -v
"""

import asyncio
import contextlib
import re

import pytest
from fastmcp.exceptions import ToolError

pytestmark = pytest.mark.integration


def _id(text: str, pattern: str = r"#(\d+)") -> int:
    match = re.search(pattern, text)
    assert match, f"could not parse an id from: {text!r}"
    return int(match.group(1))


async def test_time_for_a_non_member_is_refused_with_its_cause_or_logged(
    openproject_target, openproject_instance, op_tool
):
    if openproject_target.source != "docker":
        pytest.skip("needs the container: it creates a user")
    user = await asyncio.to_thread(
        openproject_instance.create_user_with_token, token=False
    )
    wp_id = _id(
        await op_tool(
            "create_work_package",
            project_id=openproject_target.project_id,
            subject="[time-other-user] wp",
            type_id=openproject_target.type_id,
        )
    )
    logged = None
    try:
        activities = await op_tool("list_time_entry_activities", work_package_id=wp_id)
        try:
            logged = await op_tool(
                "create_time_entry",
                work_package_id=wp_id,
                hours=1,
                spent_on="2026-12-01",
                activity_id=_id(activities, r"ID: (\d+)"),
                user_id=user["id"],
            )
        except ToolError as e:
            text = str(e)
    finally:
        with contextlib.suppress(Exception):
            if logged is not None:
                await op_tool("delete_time_entry", time_entry_id=_id(logged))
            await op_tool("delete_work_package", work_package_id=wp_id)

    if logged is not None:  # accepted, as 16.6 does from an admin's key
        assert f"(ID: {user['id']})" in logged, logged
    elif text.startswith("Access denied: "):
        assert f"user #{user['id']} isn't a member" in text, text
        assert "'Log time for other users'" in text, text
    else:
        assert text.startswith("Invalid input: "), text
        assert "API Error 422" in text, text
        assert "attribute: user" in text, text  # the cause: the user
