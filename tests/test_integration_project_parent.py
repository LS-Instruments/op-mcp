"""get_project shows the parent project, or says it is top-level (#178).

Against a real OpenProject: a subproject of the scratch project names it as
its parent; the scratch project itself is top-level. The test reads the parent
link back from the server, and deletes the subproject it created.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_project_parent.py -m integration -v
"""

import contextlib
import re
import secrets

import pytest

pytestmark = pytest.mark.integration


async def test_get_project_shows_parent_or_top_level(
    openproject_instance, openproject_target, op_tool
):
    client = openproject_target.client
    parent = await client.get_project(openproject_target.project_id)
    # The scratch project is created at the top level.
    assert not (parent["_links"].get("parent") or {}).get("href"), parent["_links"]

    identifier = f"mcp-sub-{secrets.token_hex(4)}"
    text = await op_tool(
        "create_project",
        name=identifier,
        identifier=identifier,
        parent_id=openproject_target.project_id,
    )
    match = re.search(r"\*\*ID\*\*: #(\d+)", text)
    assert match, text
    sub_id = int(match.group(1))
    try:
        sub = await client.get_project(sub_id)
        parent_href = (sub["_links"].get("parent") or {}).get("href") or ""
        assert parent_href.rstrip("/").endswith(f"/{openproject_target.project_id}")

        shown = await op_tool("get_project", project_id=sub_id)
        assert (
            f"**Parent**: {parent['name']} (ID: {openproject_target.project_id}, "
            "kind: project)\n" in shown
        ), shown

        top = await op_tool("get_project", project_id=openproject_target.project_id)
        assert "**Parent**: none (top-level project)\n" in top, top
    finally:
        with contextlib.suppress(Exception):
            await op_tool("delete_project", project_id=sub_id)
        if openproject_instance is not None:
            # Gone before the next test: deletions that overlap can archive
            # projects nobody deleted (#334).
            openproject_instance.wait_until_deleted(sub_id)
