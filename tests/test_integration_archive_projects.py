"""archive_project and unarchive_project against a real OpenProject (#541).

OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_archive_projects.py -m integration -v
"""

import asyncio
import secrets

import openproject_container as oc
import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.client import OpenProjectClient

pytestmark = pytest.mark.integration


async def test_archive_and_restore(openproject_instance, op_tool, call_tool):
    """Two levels of subprojects go with the project and stay archived when
    it is back; a subproject can't come back before its parent."""
    if openproject_instance is None:
        pytest.skip("needs a scratch instance")
    top = await asyncio.to_thread(openproject_instance.create_scratch_project)
    chain = [top["id"]]
    for level in ("child", "grandchild"):
        made = await asyncio.to_thread(
            openproject_instance.request,
            "POST",
            "/projects",
            {
                "name": f"{level} of {top['identifier']}",
                "identifier": f"{top['identifier']}-{level}",
                "_links": {"parent": {"href": f"/api/v3/projects/{chain[-1]}"}},
            },
        )
        chain.append(made["id"])
    project, child, grandchild = chain

    # Who may archive the project but not its subprojects is refused.
    if openproject_instance.container:
        user = await asyncio.to_thread(openproject_instance.create_user_with_token)
        ruby = f"""
role = ProjectRole.create!(name: 'MCP {secrets.token_hex(4)}', permissions: %i[view_project archive_project])
Member.create!(project: Project.find({project}), principal: User.find({user["id"]}), roles: [role])
puts 'JOINED'
"""
        made = await asyncio.to_thread(
            oc.rails_runner, openproject_instance.container, ruby
        )
        assert "JOINED" in made.stdout, made.stderr[-500:]
        async with OpenProjectClient(openproject_instance.url, user["api_key"]) as key:
            refused = await call_tool("archive_project", {"project_id": project}, key)
        assert refused.is_error and "sub-projects" in refused.content[0].text

    text = await op_tool("archive_project", project_id=project)
    assert text.startswith(f"✅ Project #{project} archived"), text
    assert "**Active**: No\n" in text, text
    assert text.index(f"(ID: {child})") < text.index(f"(ID: {grandchild})"), text
    for pid in chain:
        assert "**Active**: No" in await op_tool("get_project", project_id=pid)

    with pytest.raises(ToolError, match="archived ancestor"):
        await op_tool("unarchive_project", project_id=child)

    text = await op_tool("unarchive_project", project_id=project)
    assert text.startswith(f"✅ Project #{project} restored"), text
    assert "**Active**: Yes\n" in text, text
    assert f"(ID: {child})" in text and f"(ID: {grandchild})" in text, text
    text = await op_tool("unarchive_project", project_id=child)
    assert f"(ID: {grandchild})" in text, text
    text = await op_tool("unarchive_project", project_id=grandchild)
    assert "**Subprojects still archived**: none" in text, text
