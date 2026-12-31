"""list_custom_fields against a real OpenProject (#56).

The API can't create a custom field, so the test makes them in the container
(rails runner), enabled for one type of a scratch project: on 18, in a form
variant of the project's own.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_custom_fields.py -m integration -v
"""

import asyncio
import json
import secrets

import openproject_container as oc
import pytest
from contract.record_fixtures import RUBY_ENABLE_CUSTOM_FIELD, rails_json

from openproject_mcp.client import OpenProjectClient

pytestmark = pytest.mark.integration


async def test_custom_fields(openproject_instance, openproject_target, call_tool):
    """The fields of the type and only those, with the values they accept;
    a work package made with what the tool says, one refused without its
    required field; a member who may not create work packages gets the fields
    without the values; another type, one the project doesn't use and a
    project that doesn't exist."""
    if openproject_instance is None or not openproject_instance.container:
        pytest.skip("needs the container: the API can't create custom fields")
    project = await asyncio.to_thread(
        openproject_instance.create_scratch_project, "mcp-custom-fields"
    )
    pid = project["id"]
    type_id = await asyncio.to_thread(openproject_instance.type_id, pid)
    viewer = await asyncio.to_thread(openproject_instance.create_user_with_token)
    tag = secrets.token_hex(3)
    seeded = await asyncio.to_thread(
        rails_json,
        openproject_instance,
        RUBY_ENABLE_CUSTOM_FIELD
        + f"""
project = Project.find({int(pid)})
type = Type.find({int(type_id)})
made = {{}}
JSON.parse({json.dumps(json.dumps({"text": "string", "options": "list", "user": "user"}))}).each do |name, format|
  cf = WorkPackageCustomField.new(name: "#{{name}} {tag}", field_format: format, is_for_all: false)
  cf.is_required = true if format == 'string'
  if format == 'list'
    cf.multi_value = true
    60.times {{ |n| cf.custom_options.build(value: "Option #{{n}}") }}
  end
  cf.save!
  enable_custom_field(project, cf, type)
  made[name] = cf.id
end
elsewhere = WorkPackageCustomField.create!(name: "elsewhere {tag}", field_format: 'string', is_for_all: false)
role = ProjectRole.create!(name: "MCP viewer {tag}", permissions: [:view_work_packages])
Member.create!(project: project, principal: User.find({int(viewer["id"])}), roles: [role])
puts 'JSON=' + made.merge(elsewhere: elsewhere.id).to_json
""",
    )
    keys = {name: f"customField{field}" for name, field in seeded.items()}
    here = {"project_id": pid, "type_id": type_id}

    async def fields(client, **arguments):
        answer = await call_tool("list_custom_fields", {**here, **arguments}, client)
        assert not answer.is_error, answer.content[0].text
        data = answer.structured_content
        return {item["key"]: item for item in data["items"]}, data["notices"]

    async def refused(tool, arguments):
        answer = await call_tool(tool, arguments, admin)
        assert answer.is_error, answer.content[0].text
        return answer.content[0].text

    admin = openproject_target.client
    try:
        found, notices = await fields(admin)
        every_field = set(found)
        assert keys["elsewhere"] not in found
        text, options, user = (found[keys[k]] for k in ("text", "options", "user"))
        assert (text["name"], text["kind"]) == (f"text {tag}", "text")
        assert text["required"] and not text["restricted"] and text["writable"]
        assert (options["kind"], options["multiple"]) == ("list", True)
        assert (len(options["allowed_values"]), options["allowed_total"]) == (50, 60)
        assert user["kind"] == "user"
        assert viewer["id"] in {value["id"] for value in user["allowed_values"]}
        assert [notice["code"] for notice in notices] == ["values_cut"]

        # A value past the first 50, found by its name.
        last = {
            "field": keys["options"],
            "value_contains": "option 59",
        }
        found, notices = await fields(admin, **last)
        assert list(found) == [keys["options"]] and notices == []
        (past,) = found[keys["options"]]["allowed_values"]
        assert past["name"] == "Option 59"
        by_name = {"field": keys["user"], "value_contains": viewer["name"].upper()}
        found, _ = await fields(admin, **by_name)
        members = found[keys["user"]]["allowed_values"]
        assert viewer["id"] in {value["id"] for value in members}

        # What the description says a field takes.
        picked = [options["allowed_values"][0], past]
        new = {**here, "subject": "[custom fields] set"}
        values = {
            keys["text"]: "Serial",
            keys["options"]: [
                {"href": f"/api/v3/custom_options/{value['id']}"} for value in picked
            ],
            keys["user"]: {"href": f"/api/v3/users/{viewer['id']}"},
        }
        answer = await call_tool(
            "create_work_package", {**new, "custom_fields": values}, admin
        )
        assert not answer.is_error, answer.content[0].text
        stored = {
            field["key"]: field["value"]
            for field in answer.structured_content["custom_fields_set"]
        }
        assert stored[keys["text"]] == "Serial"
        for value in picked:
            assert f"{value['name']} (ID: {value['id']})" in stored[keys["options"]]
        assert f"(ID: {viewer['id']})" in stored[keys["user"]]
        # An update takes several values the same way.
        wp_id = answer.structured_content["id"]
        links = values[keys["options"]][1:]
        answer = await call_tool(
            "update_work_package",
            {"work_package_id": wp_id, "custom_fields": {keys["options"]: links}},
            admin,
        )
        assert not answer.is_error, answer.content[0].text
        (field,) = answer.structured_content["custom_fields_set"]
        assert field["value"] == f"Option 59 (ID: {past['id']})"
        missing = await refused("create_work_package", new)
        assert missing.startswith("Invalid input: "), missing
        assert f"text {tag}" in missing, missing

        async with OpenProjectClient(
            openproject_instance.url, viewer["api_key"]
        ) as reading:
            seen, notices = await fields(reading)
        assert set(seen) == every_field
        assert not any(field["writable"] for field in seen.values())
        assert seen[keys["options"]]["allowed_total"] is None
        assert [notice["code"] for notice in notices] == ["values_unavailable"]

        types = await asyncio.to_thread(
            openproject_instance.request, "GET", f"/projects/{pid}/types"
        )
        used = {t["id"] for t in types["_embedded"]["elements"]}
        other, _ = await fields(admin, type_id=min(used - {type_id}))
        assert not set(keys.values()) & set(other)
        every = await asyncio.to_thread(openproject_instance.request, "GET", "/types")
        unused = {t["id"] for t in every["_embedded"]["elements"]} - used
        for wrong in (*sorted(unused)[:1], 99_999_999):
            text = await refused("list_custom_fields", {**here, "type_id": wrong})
            assert "Invalid input: " in text and f"(ID: {type_id})" in text, text
        text = await refused("list_custom_fields", {**here, "project_id": 99_999_999})
        assert text.startswith("Not found: "), text
    finally:
        ids = ", ".join(str(int(field)) for field in seeded.values())
        await asyncio.to_thread(
            oc.rails_runner,
            openproject_instance.container,
            f"WorkPackageCustomField.where(id: [{ids}]).destroy_all",
        )
