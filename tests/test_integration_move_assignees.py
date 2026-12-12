"""A move's allowed assignees are the proposed project's, against a real
OpenProject (#511).

OpenProject's edit form, even when it proposes another project, links the
assignee's and the responsible's allowed values to the work package's own
available_assignees, which answers for the project it is in now.
get_work_package_allowed_values reads the proposed project's instead, and a
project it can't read (one that doesn't exist) allows no one, beside the
form's validation error. (On OpenProject 15.5 and 16.6 the form itself
fails on such a project, with a 500.)

The test makes its own two projects, so the session's scratch project keeps
its members.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_move_assignees.py -m integration -v
"""

import asyncio
import contextlib
import re

import pytest
from fastmcp.exceptions import ToolError

pytestmark = pytest.mark.integration


def _id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse an id from: {text!r}"
    return int(match.group(1))


async def test_a_move_lists_the_proposed_projects_assignees(
    openproject_target, openproject_instance, op_tool
):
    if openproject_target.source != "docker":
        pytest.skip("needs the container: it creates projects and users")
    admin = openproject_target.client
    here, other = [
        (await asyncio.to_thread(openproject_instance.create_scratch_project))["id"]
        for _ in range(2)
    ]
    roles = (await admin._request("GET", "/roles"))["_embedded"]["elements"]
    role = next((r["id"] for r in roles if r.get("name") == "Member"), None)
    assert role, f"no 'Member' role: {[r.get('name') for r in roles]}"
    members = {}
    for project in (here, other):
        user = await asyncio.to_thread(
            openproject_instance.create_user_with_token, token=False
        )
        await admin.create_membership(
            {"project_id": project, "user_id": user["id"], "role_ids": [role]}
        )
        members[project] = f"{user['name']} (ID: {user['id']})"

    wp_id = _id(
        await op_tool(
            "create_work_package",
            project_id=here,
            subject="[move-assignees] wp",
            type_id=await asyncio.to_thread(openproject_instance.type_id, here),
        )
    )
    try:
        fields = ["assignee", "responsible"]
        staying = await op_tool(
            "get_work_package_allowed_values", work_package_id=wp_id, fields=fields
        )
        moving = await op_tool(
            "get_work_package_allowed_values",
            work_package_id=wp_id,
            project_id=other,
            fields=fields,
        )
        try:
            nowhere: str | None = await op_tool(
                "get_work_package_allowed_values",
                work_package_id=wp_id,
                project_id=999999999,
                fields="assignee",
            )
        except ToolError as e:
            # On OpenProject 15.5 and 16.6 the form itself fails for a project
            # that doesn't exist (500, "undefined method 'identifier' for
            # nil"), before op-mcp reads any assignees: their own error, as
            # before #511.
            assert str(e).startswith("OpenProject server error: "), e
            assert "undefined method 'identifier' for nil" in str(e), e
            nowhere = None
    finally:
        with contextlib.suppress(Exception):
            await op_tool("delete_work_package", work_package_id=wp_id)

    # Each field lists the members of the project the work package would be in.
    assert staying.count(members[here]) == 2, staying
    assert members[other] not in staying, staying
    assert moving.count(members[other]) == 2, moving
    assert members[here] not in moving, moving
    if nowhere is not None:
        assert "Allowed: none" in nowhere, nowhere
        assert "Validation errors" in nowhere, nowhere
