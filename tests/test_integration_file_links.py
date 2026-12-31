"""list_work_package_file_links against a real OpenProject (#707), with
made-up storages inside the container (tests/fake_storage.py): what a file's
state says for each way a storage can answer, a slow one included; where the
files' addresses come from; and what a user without the permission gets.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_file_links.py -m integration -v
"""

import asyncio
import secrets

import openproject_container as oc
import pytest
from fake_storage import FakeStorage

from openproject_mcp.client import OpenProjectClient

pytestmark = pytest.mark.integration

TOOL = "list_work_package_file_links"


@pytest.fixture
def linked(openproject_instance):
    """A project with a work package per question and the made-up storages."""
    instance = openproject_instance
    if instance is None or not instance.container:
        pytest.skip("needs the container: the API can't make a storage that answers")
    if not FakeStorage.allowed(instance.container):
        pytest.skip("the container was started before OpenProject could call itself")
    project = instance.create_scratch_project("mcp-files")
    type_id = instance.type_id(project["id"])

    def work_package(subject: str) -> int:
        links = {
            "project": {"href": f"/api/v3/projects/{project['id']}"},
            "type": {"href": f"/api/v3/types/{type_id}"},
        }
        body = {"subject": subject, "_links": links}
        return instance.request("POST", "/work_packages", body)["id"]

    names = ("up", "new", "expired", "broken", "onedrive", "slow", "none")
    work = {name: work_package(f"Files {name}") for name in names}
    storage = FakeStorage(instance.container)
    try:
        storage.link(project["id"], {k: v for k, v in work.items() if k != "none"})
        yield project["id"], work, storage
    finally:
        storage.close()


async def test_linked_files(linked, openproject_instance, call_tool):
    project_id, work, storage = linked

    async with OpenProjectClient(
        openproject_instance.url, openproject_instance.api_key
    ) as client:

        async def listed(key, **arguments):
            result = await call_tool(
                TOOL, {"work_package_id": work[key], **arguments}, client
            )
            assert not result.is_error, result.content[0].text
            return result.structured_content, result.content[0].text

        data, text = await listed("up")
        address = f"http://127.0.0.1:{storage.port}/up-{storage.tag}/index.php/f/"
        found = {
            item["name"]: (item["access"], item["storage_url"])
            for item in data["items"]
        }
        assert found == {
            "Contract plan.pdf": ("allowed", f"{address}7101?openfile=1"),
            "Contract drawings": ("allowed", f"{address}7102?openfile=1"),
            "Contract salaries.xlsx": ("not_allowed", None),
            "Contract draft.docx": ("not_found", None),
        }, text
        assert data["notices"] == []
        assert "Storage Editor" in text and "(a folder)" in text

        data, _ = await listed("up", offset=3, page_size=2)
        assert [item["name"] for item in data["items"]] == ["Contract draft.docx"]
        assert data["page"]["total"] == 4

        for key, code, has_address in (
            ("new", "storage_sign_in_needed", True),
            ("expired", "storage_sign_in_needed", True),
            ("broken", "storage_not_answering", True),
            ("onedrive", "storage_sign_in_needed", False),
            # On 15 the storage's kind, which decides on the address, can take
            # longer than op-mcp waits.
            ("slow", "storage_not_answering", None),
        ):
            data, text = await listed(key)
            (item,) = data["items"]
            assert item["access"] == "unknown", (key, text)
            assert [n["code"] for n in data["notices"]] == [code], (key, text)
            if has_address is not None:
                assert (item["storage_url"] is not None) == has_address, (key, text)

        data, text = await listed("none")
        assert data["items"] == [] and "No files of a file storage" in text

    user = await asyncio.to_thread(openproject_instance.create_user_with_token)
    ruby = f"""
role = ProjectRole.create!(name: "MCP {secrets.token_hex(4)}", permissions: %i[view_work_packages])
Member.create!(project: Project.find({int(project_id)}), principal: User.find({int(user["id"])}), roles: [role])
puts 'JOINED'
"""
    made = await asyncio.to_thread(
        oc.rails_runner, openproject_instance.container, ruby
    )
    assert "JOINED" in made.stdout, made.stderr[-500:]
    async with OpenProjectClient(openproject_instance.url, user["api_key"]) as reading:
        for key in ("up", "none"):
            result = await call_tool(TOOL, {"work_package_id": work[key]}, reading)
            text = result.content[0].text
            assert result.is_error and text.startswith("Access denied: "), text
            assert "View file links" in text
