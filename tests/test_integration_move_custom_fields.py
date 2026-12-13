"""A move names the custom fields it hid, a type change those it removed,
against a real OpenProject (#568).

What the live checks of #571 and OpenProject's source found on 15-18,
locked in on every supported major: a work package moved to a project that
doesn't use one of its custom fields keeps its ID, and OpenProject's answer
leaves the field out (not null) while keeping its value in the database. A
type change to a type that doesn't use the field deletes the value
(WorkPackages::UpdateService, reset_custom_values!). update_work_package
lists the field as hidden or removed, by the name the work package's former
schema gives it, with its value before the call; the test counts the values
left in the database.

The API can't create a custom field or enable it in a project, so the test
does that in the container (rails runner), as
tests/contract/record_fixtures.py does: the field is enabled for one type
in the first of two projects only. Over MCP, so the SDK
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


def _stored_values(instance, field_id: int, *wp_ids: int) -> dict[int, int]:
    """How many non-empty values of the custom field each work package has in
    the database: what OpenProject kept, whatever the API shows."""
    ruby = "".join(
        f"puts 'VALUES={int(wp_id)}=' + CustomValue.where(customized_type: "
        f"'WorkPackage', customized_id: {int(wp_id)}, custom_field_id: "
        f"{int(field_id)}).where.not(value: [nil, '']).count.to_s\n"
        for wp_id in wp_ids
    )
    result = oc.rails_runner(instance.container, ruby)
    found = {
        int(wp): int(count)
        for wp, count in re.findall(r"^VALUES=(\d+)=(\d+)$", result.stdout, re.M)
    }
    if set(found) != set(wp_ids):
        raise oc.OpenProjectHarnessError(
            f"could not count custom values: {result.stdout[-300:]} "
            f"{result.stderr[-300:]}"
        )
    return found


async def test_a_move_hides_a_custom_field_and_a_type_change_removes_it(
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
    types = await asyncio.to_thread(
        openproject_instance.request, "GET", f"/projects/{here}/types"
    )
    other_type = next(
        (
            t["id"]
            for t in types["_embedded"]["elements"]
            if t["id"] != type_id and not t.get("isMilestone")
        ),
        None,
    )
    assert other_type, f"project {here} has no second type that isn't a milestone"
    name = f"Integration text {secrets.token_hex(3)}"
    field_id = await asyncio.to_thread(
        _text_field, openproject_instance, here, type_id, name
    )
    key = f"customField{field_id}"

    ids = []
    for subject in ("moved", "retyped"):
        _, created = await call(
            "create_work_package",
            project_id=here,
            subject=f"[custom fields] {subject}",
            type_id=type_id,
            custom_fields={key: "Integration value"},
        )
        assert created["custom_fields_set"] == [
            {"key": key, "name": None, "value": "Integration value"}
        ], created
        ids.append(created["id"])
    moved_id, retyped_id = ids
    entry = {"key": key, "name": name, "value": "Integration value"}
    try:
        # A move hides the field: the value is kept.
        text, moved = await call(
            "update_work_package", work_package_id=moved_id, project_id=there
        )
        assert moved["id"] == moved_id
        assert moved["project"]["id"] == there
        assert moved["custom_fields_hidden"] == [entry], moved
        assert moved["custom_fields_removed"] == [], moved
        assert "hidden by the move" in text, text
        assert f"  - **{name}** (`{key}`): Integration value\n" in text, text
        # Still the same work package, in the target project.
        _, read = await call("get_work_package", work_package_id=moved_id)
        assert (read["id"], read["project"]["id"]) == (moved_id, there)

        # A type change to a type without the field removes it: the value
        # is deleted.
        text, retyped = await call(
            "update_work_package", work_package_id=retyped_id, type_id=other_type
        )
        assert retyped["type"]["id"] == other_type
        assert retyped["custom_fields_removed"] == [entry], retyped
        assert retyped["custom_fields_hidden"] == [], retyped
        assert "removed by the type change" in text, text

        stored = await asyncio.to_thread(
            _stored_values, openproject_instance, field_id, moved_id, retyped_id
        )
        assert stored == {moved_id: 1, retyped_id: 0}, stored
    finally:
        for wp_id in ids:
            with contextlib.suppress(Exception):
                await call("delete_work_package", work_package_id=wp_id)
