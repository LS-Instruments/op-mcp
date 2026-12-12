"""A move names the custom fields it hid, against a real OpenProject (#568).

What the live checks of #571 found on 15-18, locked in on every supported
major: a work package moved to a project that doesn't use one of its custom
fields keeps its ID, and OpenProject's answer leaves the field out (not
null) while keeping its value. update_work_package lists the field, by the
name the work package's former schema gives it, with its value before the
move.

The API can't create a custom field or enable it in a project, so the test
does that in the container (rails runner), as
tests/contract/record_fixtures.py does: the field is enabled for the work
package's type in the first of two projects only. Over MCP, so the SDK
client validates the result against the tool's listed output schema
(ADR 0002).

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_move_custom_fields.py -m integration -v
"""

import asyncio
import contextlib
import json
import re
import secrets
from typing import Any

import openproject_container as oc
import pytest
from contract.record_fixtures import RUBY_ENABLE_CUSTOM_FIELD
from fastmcp.exceptions import ToolError

pytestmark = pytest.mark.integration


def _text_field(instance, project_id: int, type_id: int, name: str) -> int:
    """A text custom field, enabled for the type in the project only; its
    ID."""
    ruby = RUBY_ENABLE_CUSTOM_FIELD + (
        f"cf = WorkPackageCustomField.create!(name: {json.dumps(name)}, "
        "field_format: 'string', is_for_all: false)\n"
        f"enable_custom_field(Project.find({int(project_id)}), cf, "
        f"Type.find({int(type_id)}))\n"
        "puts 'CUSTOM_FIELD=' + cf.id.to_s\n"
    )
    result = oc.rails_runner(instance.container, ruby)
    match = re.search(r"^CUSTOM_FIELD=(\d+)$", result.stdout, re.M)
    if not match:
        raise oc.OpenProjectHarnessError(
            f"could not create a custom field: {result.stdout[-300:]} "
            f"{result.stderr[-300:]}"
        )
    return int(match.group(1))


async def test_a_move_names_the_custom_field_it_hid(
    openproject_target, openproject_instance, call_tool
):
    if openproject_target.source != "docker":
        pytest.skip("needs the container: custom fields are made with rails runner")

    async def call(name: str, **arguments: Any) -> tuple[str, Any]:
        result = await call_tool(name, arguments, openproject_target.client)
        text = result.content[0].text
        if result.is_error:
            raise ToolError(text)
        return text, result.structured_content

    here, there = [
        (await asyncio.to_thread(openproject_instance.create_scratch_project))["id"]
        for _ in range(2)
    ]
    type_id = await asyncio.to_thread(openproject_instance.type_id, here)
    name = f"Integration text {secrets.token_hex(3)}"
    field_id = await asyncio.to_thread(
        _text_field, openproject_instance, here, type_id, name
    )
    key = f"customField{field_id}"

    _, created = await call(
        "create_work_package",
        project_id=here,
        subject="[custom fields] moved",
        type_id=type_id,
        custom_fields={key: "Integration value"},
    )
    wp_id = created["id"]
    try:
        assert created["custom_fields_set"] == [
            {"key": key, "name": None, "value": "Integration value"}
        ], created

        text, moved = await call(
            "update_work_package", work_package_id=wp_id, project_id=there
        )
        assert moved["id"] == wp_id
        assert moved["project"]["id"] == there
        assert moved["custom_fields_hidden"] == [
            {"key": key, "name": name, "value": "Integration value"}
        ], moved
        assert f"  - **{name}** (`{key}`): Integration value\n" in text, text

        # Still the same work package, in the target project.
        _, read = await call("get_work_package", work_package_id=wp_id)
        assert (read["id"], read["project"]["id"]) == (wp_id, there)
    finally:
        with contextlib.suppress(Exception):
            await call("delete_work_package", work_package_id=wp_id)
