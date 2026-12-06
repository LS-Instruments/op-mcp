"""Internal comments against a real OpenProject (#349).

OpenProject 15.x and 16.0.x ignore ``internal`` when a comment is posted and
store it for everyone to see, so add_work_package_comment(internal=True)
refuses there with "Unavailable" and posts nothing. From 16.1 on OpenProject
reads the parameter and refuses a comment it can't store as internal itself:
without the Enterprise plan that includes them (CI's containers have no
Enterprise token), without the permission to add them in the project, and
from 17.1 on where the project has them switched off. Either way, a comment meant to be internal is never stored
publicly. Each test reads the activities back from the server instead of
trusting the tool's answer.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_internal_comments.py -m integration -v
"""

import contextlib
import re

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp import compat

pytestmark = pytest.mark.integration


@pytest.fixture
async def work_package(openproject_target, op_tool):
    """A work package of its own in the scratch project, deleted after."""
    text = await op_tool(
        "create_work_package",
        project_id=openproject_target.project_id,
        subject="[internal-comments] target",
        type_id=openproject_target.type_id,
    )
    match = re.search(r"#(\d+)", text)
    assert match, text
    wp_id = int(match.group(1))
    yield wp_id
    with contextlib.suppress(Exception):
        await op_tool("delete_work_package", work_package_id=wp_id)


async def _comments(client, wp_id: int) -> list[dict]:
    """The work package's activities that carry a comment, as stored."""
    activities = await client.get_work_package_activities(wp_id)
    return [
        a
        for a in activities.get("_embedded", {}).get("elements", [])
        if (a.get("comment") or {}).get("raw")
    ]


async def test_the_spec_takes_internal_exactly_from_16_1(openproject_target):
    """The signal a non-admin key relies on: ``internal`` in the request model
    for a new comment, ActivityCommentWriteModel (16.0.1's ActivityModel
    already lists it, but its POST ignores it)."""
    version = compat.parse_version(openproject_target.core_version)
    if version is None:
        pytest.skip("server version unknown")
    listed = await compat.lists_activity_internal(openproject_target.client)
    assert listed is (version[:2] >= compat.INTERNAL_COMMENTS), (
        openproject_target.core_version,
        listed,
    )


async def test_an_internal_comment_is_never_stored_publicly(
    openproject_target, op_tool, work_package
):
    version = compat.parse_version(openproject_target.core_version)
    if version is None:
        pytest.skip("server version unknown")
    client = openproject_target.client
    before = await _comments(client, work_package)
    try:
        text = await op_tool(
            "add_work_package_comment",
            work_package_id=work_package,
            comment="[internal-comments] meant to be internal",
            internal=True,
        )
    except ToolError as error:
        message = str(error)
        if version[:2] < compat.INTERNAL_COMMENTS:
            # 15.x, 16.0.x: op-mcp refuses before posting.
            assert message.startswith("Unavailable: "), message
            assert f"this server runs {openproject_target.core_version}" in message
        else:
            # 16.1+ without an Enterprise token: OpenProject's own refusal.
            assert message.startswith("Invalid input: "), message
            assert "Internal Journal" in message, message
        assert await _comments(client, work_package) == before
        return
    # Only an instance whose plan and project allow internal comments gets
    # here (not CI): the comment must then be stored as internal.
    assert version[:2] >= compat.INTERNAL_COMMENTS, text
    assert "**Internal**: Yes" in text, text
    added = [c for c in await _comments(client, work_package) if c not in before]
    assert [c.get("internal") for c in added] == [True], added


async def test_a_public_comment_is_posted_on_every_version(
    openproject_target, op_tool, work_package
):
    text = await op_tool(
        "add_work_package_comment",
        work_package_id=work_package,
        comment="[internal-comments] public",
    )
    assert "**Internal**: No" in text, text
    assert "posted publicly" not in text, text
    stored = await _comments(openproject_target.client, work_package)
    assert [c["comment"]["raw"] for c in stored] == ["[internal-comments] public"]
    assert not stored[0].get("internal"), stored
