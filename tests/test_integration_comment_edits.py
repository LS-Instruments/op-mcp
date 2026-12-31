"""update_work_package_comment against a real OpenProject (#59).

OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_comment_edits.py -m integration -v
"""

import asyncio
import secrets

import openproject_container as oc
import pytest

from openproject_mcp.client import OpenProjectClient

pytestmark = pytest.mark.integration

TOOL = "update_work_package_comment"


async def test_edit_a_comment(openproject_instance, call_tool):
    """An author edits their own comment and an administrator someone else's,
    the author staying the same; another member is refused, and so are an
    entry that only records changes, another work package's comment, an empty
    text and a missing activity, all leaving the text as it was."""
    if openproject_instance is None or not openproject_instance.container:
        pytest.skip("needs the container: the API can't create roles")
    project = await asyncio.to_thread(
        openproject_instance.create_scratch_project, "mcp-comments"
    )
    pid = project["id"]
    type_id = await asyncio.to_thread(openproject_instance.type_id, pid)
    work, elsewhere = [
        (
            await asyncio.to_thread(
                openproject_instance.request,
                "POST",
                "/work_packages",
                {
                    "subject": subject,
                    "_links": {
                        "project": {"href": f"/api/v3/projects/{pid}"},
                        "type": {"href": f"/api/v3/types/{type_id}"},
                    },
                },
            )
        )["id"]
        for subject in ("Commented", "Another")
    ]
    author, other = [
        await asyncio.to_thread(openproject_instance.create_user_with_token)
        for _ in range(2)
    ]
    # OpenProject 15 calls the permissions ..._work_package_notes.
    ruby = f"""
known = OpenProject::AccessControl.permissions.map(&:name)
wanted = %i[view_work_packages add_work_package_comments add_work_package_notes
            edit_own_work_package_comments edit_own_work_package_notes]
role = ProjectRole.create!(name: "MCP {secrets.token_hex(4)}", permissions: wanted & known)
[{int(author["id"])}, {int(other["id"])}].each do |user|
  Member.create!(project: Project.find({int(pid)}), principal: User.find(user), roles: [role])
end
puts 'JOINED'
"""
    made = await asyncio.to_thread(
        oc.rails_runner, openproject_instance.container, ruby
    )
    assert "JOINED" in made.stdout, made.stderr[-500:]

    url = openproject_instance.url
    async with (
        OpenProjectClient(url, author["api_key"]) as writing,
        OpenProjectClient(url, other["api_key"]) as reading,
        OpenProjectClient(url, openproject_instance.api_key) as admin,
    ):
        added = await call_tool(
            "add_work_package_comment",
            {"work_package_id": work, "comment": "First *text*"},
            writing,
        )
        assert not added.is_error, added.content[0].text
        comment = added.structured_content["id"]

        async def edit(client, text, activity_id=comment, work_package_id=work):
            return await call_tool(
                TOOL,
                {
                    "work_package_id": work_package_id,
                    "activity_id": activity_id,
                    "comment": text,
                },
                client,
            )

        async def entries():
            answer = await call_tool(
                "list_work_package_activities", {"work_package_id": work}, admin
            )
            return answer.structured_content["items"]

        async def stored():
            return next(e["comment"] for e in await entries() if e["id"] == comment)

        async def refused(category, *args, **kwargs):
            before = await entries()
            answer = await edit(*args, **kwargs)
            text = answer.content[0].text
            assert answer.is_error and text.startswith(f"{category}: "), text
            assert await entries() == before
            return text

        previous = "First *text*"
        for client, text in ((writing, "Second\n\n- one"), (admin, "Third")):
            edited = await edit(client, text)
            assert not edited.is_error, edited.content[0].text
            data = edited.structured_content
            assert (data["comment"], data["previous_comment"]) == (text, previous)
            assert data["user"]["id"] == author["id"]
            assert await stored() == text
            previous = text

        text = await refused("Access denied", reading, "Not mine")
        assert "'Edit own comments'" in text and "'Moderate comments'" in text
        await refused("Invalid input", writing, " ")
        await refused("Invalid input", writing, "x", work_package_id=elsewhere)
        await refused("Not found", writing, "x", activity_id=99_999_999)
        changes = next(e["id"] for e in await entries() if e["kind"] == "changes")
        # OpenProject itself would add the text to it: the administrator made it.
        text = await refused("Invalid input", admin, "x", activity_id=changes)
        assert "is not a comment" in text
