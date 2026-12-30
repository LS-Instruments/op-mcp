"""list_project_storages against a real OpenProject (#540): a storage in each
folder mode, a project without one, a project that is unknown or archived,
and what hides the storages without an error: a missing permission, and the
Work packages module being off, for an administrator too.

The API can't link a storage to a project, so the test makes the links in the
container. The storages lead nowhere: reading the links needs no connection.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_project_storages.py -m integration -v
"""

import asyncio
import secrets

import openproject_container as oc
import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.client import OpenProjectClient

pytestmark = pytest.mark.integration


@pytest.fixture
def linked(openproject_instance):
    """A project with three storages; they are removed at the end, since they
    belong to the whole instance."""
    if openproject_instance is None or not openproject_instance.container:
        pytest.skip("needs the container: the API can't link a storage")
    project = openproject_instance.create_scratch_project("mcp-storages")
    tag = secrets.token_hex(4)
    ruby = f"""
project = Project.find({int(project["id"])}); admin = User.find_by(login: 'admin'); User.current = admin
[['manual', 'folder-4711'], ['inactive', nil], ['automatic', nil]].each do |mode, folder|
  storage = Storages::NextcloudStorage.create!(name: "MCP #{{mode}} {tag}", host: "https://#{{mode}}-{tag}.example.test/", creator: admin)
  Storages::ProjectStorage.new(project: project, storage: storage, creator: admin, project_folder_mode: mode, project_folder_id: folder).save!(validate: false)
end
puts 'LINKED'
"""
    made = oc.rails_runner(openproject_instance.container, ruby)
    assert "LINKED" in made.stdout, made.stderr[-500:]
    yield project["id"], tag
    oc.rails_runner(
        openproject_instance.container,
        f"made = Storages::Storage.where(\"name LIKE 'MCP % {tag}'\"); "
        "Storages::ProjectStorage.where(storage_id: made.pluck(:id)).delete_all; "
        "made.delete_all",
    )


async def test_the_storages_of_a_project(linked, openproject_instance, op_tool):
    project_id, tag = linked
    text = await op_tool("list_project_storages", project_id=project_id)
    for mode in ("manual", "inactive", "automatic"):
        assert f"- **MCP {mode} {tag}** (storage ID: " in text, text
        assert f"  Folder mode: {mode} (" in text, text
    assert "  Project folder: ID folder-4711\n" in text, text
    assert text.count("  Project folder: not set\n") == 2, text
    assert "of 3 file storages total" in text, text

    other = await asyncio.to_thread(openproject_instance.create_scratch_project)
    empty = await op_tool("list_project_storages", project_id=other["id"])
    assert "No file storages found." in empty and "View file links" in empty, empty

    with pytest.raises(ToolError, match="^Not found: "):
        await op_tool("list_project_storages", project_id=999_999_999)

    await asyncio.to_thread(
        openproject_instance.request,
        "PATCH",
        f"/projects/{other['id']}",
        {"active": False},
    )
    with pytest.raises(ToolError, match="^Invalid input: .* is archived"):
        await op_tool("list_project_storages", project_id=other["id"])


async def test_what_hides_the_storages(linked, openproject_instance, call_tool):
    """Both answer with an empty list, not an error, on every major."""
    project_id, _ = linked

    async def listed(api_key):
        async with OpenProjectClient(openproject_instance.url, api_key) as client:
            result = await call_tool(
                "list_project_storages", {"project_id": project_id}, client
            )
        assert not result.is_error, result.content[0].text
        data = result.structured_content
        return len(data["items"]), [notice["code"] for notice in data["notices"]]

    def ruby(code: str) -> None:
        done = oc.rails_runner(
            openproject_instance.container,
            f"project = Project.find({int(project_id)}); {code}; puts 'DONE'",
        )
        assert "DONE" in done.stdout, done.stderr[-500:]

    user = await asyncio.to_thread(openproject_instance.create_user_with_token)
    permissions = [("view_work_packages",), ("view_work_packages", "view_file_links")]
    for allowed, found in zip(
        permissions, [(0, ["storages_may_be_hidden"]), (3, [])], strict=True
    ):
        names = ", ".join(f":{name}" for name in allowed)
        await asyncio.to_thread(
            ruby,
            f"user = User.find({int(user['id'])}); Member.where(project: project, principal: user).destroy_all; "
            f"role = ProjectRole.create!(name: 'MCP {secrets.token_hex(4)}', permissions: [{names}]); "
            "Member.create!(project: project, principal: user, roles: [role])",
        )
        assert await listed(user["api_key"]) == found, allowed

    await asyncio.to_thread(
        ruby, "project.enabled_module_names -= ['work_package_tracking']; project.save!"
    )
    assert await listed(openproject_instance.api_key) == (0, ["storages_may_be_hidden"])
