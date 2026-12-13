"""list_time_entries(project_id=...) against a real OpenProject (#258).

The recorded fixtures showed, on 15.5.1, 16.6.10, 17.9.11 and 18.0.2: the
project filter lists the time logged in the project, not its subprojects';
OpenProject leaves out an entry whose timer is still running. This test
checks both on the server CI runs it against, and that a running timer's own
answer says it runs (``ongoing``). It deletes what it created.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_time_entries_project.py -m integration -v
"""

import contextlib
import re
import secrets

import pytest

pytestmark = pytest.mark.integration

DAY = "2026-09-07"


def _id(text: str, pattern: str = r"#(\d+)") -> int:
    match = re.search(pattern, text)
    assert match, f"could not parse an id from: {text!r}"
    return int(match.group(1))


def _entry_ids(text: str) -> set[int]:
    return {int(m) for m in re.findall(r"^\*\*Time Entry #(\d+)\*\*", text, re.M)}


async def _activity(client, wp_id: int) -> int:
    """An activity OpenProject allows for time on the work package."""
    form = await client._request(
        "POST",
        "/time_entries/form",
        {"_links": {"workPackage": {"href": f"/api/v3/work_packages/{wp_id}"}}},
    )
    allowed = (
        form.get("_embedded", {})
        .get("schema", {})
        .get("activity", {})
        .get("_embedded", {})
        .get("allowedValues", [])
    )
    if not allowed:
        pytest.skip("no time-entry activities in this project")
    return int(allowed[0]["id"])


async def test_a_projects_time_without_subprojects_or_running_timers(
    openproject_instance, openproject_target, op_tool
):
    target = openproject_target
    client = target.client
    project = await client.get_project(target.project_id)

    async def new_wp(project_id: int, subject: str) -> int:
        return _id(
            await op_tool(
                "create_work_package",
                project_id=project_id,
                subject=subject,
                type_id=target.type_id,
            )
        )

    async def log(wp_id: int, hours: float) -> int:
        text = await op_tool(
            "create_time_entry",
            work_package_id=wp_id,
            hours=hours,
            spent_on=DAY,
            activity_id=await _activity(client, wp_id),
        )
        return _id(text, r"\*\*ID\*\*: #(\d+)")

    identifier = f"mcp-time-{secrets.token_hex(4)}"
    sub_id = _id(
        await op_tool(
            "create_project",
            name=identifier,
            identifier=identifier,
            parent_id=target.project_id,
        ),
        r"\*\*ID\*\*: #(\d+)",
    )
    wp = await new_wp(target.project_id, "[#258] project time")
    timer = None
    try:
        sub_wp = await new_wp(sub_id, "[#258] subproject time")
        logged = await log(wp, 1.25)
        in_sub = await log(sub_wp, 2.0)
        started = await client._request(
            "POST",
            "/time_entries",
            {
                "ongoing": True,
                "spentOn": DAY,
                "_links": {
                    "workPackage": {"href": f"/api/v3/work_packages/{wp}"},
                    "activity": {
                        "href": "/api/v3/time_entries/activities/"
                        f"{await _activity(client, wp)}"
                    },
                },
            },
        )
        timer = started["id"]

        # The scratch project is shared: other tests' time may be in it too.
        listed = await op_tool("list_time_entries", project_id=target.project_id)
        ids = _entry_ids(listed)
        assert logged in ids, listed
        assert in_sub not in ids, listed
        assert timer not in ids, listed
        assert f"  Project: {project['name']} (ID: {target.project_id})\n" in listed

        in_subproject = await op_tool("list_time_entries", project_id=sub_id)
        assert _entry_ids(in_subproject) == {in_sub}, in_subproject

        # Without a project either: the running timer isn't listed.
        that_day = await op_tool("list_time_entries", from_date=DAY, to_date=DAY)
        assert {logged, in_sub} <= _entry_ids(that_day), that_day
        assert timer not in _entry_ids(that_day), that_day

        # Its own answer says it runs.
        updated = await op_tool("update_time_entry", time_entry_id=timer, comment="x")
        assert "**Hours**: none yet, its timer is running\n" in updated, updated
    finally:
        if timer is not None:
            with contextlib.suppress(Exception):
                await op_tool("delete_time_entry", time_entry_id=timer)
        with contextlib.suppress(Exception):
            await op_tool("delete_work_package", work_package_id=wp)
        with contextlib.suppress(Exception):
            await op_tool("delete_project", project_id=sub_id)
        if openproject_instance is not None:
            # Gone before the next test: deletions that overlap can archive
            # projects nobody deleted (#334).
            openproject_instance.wait_until_deleted(sub_id)
