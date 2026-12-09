"""What the work package tools show and find, against a real OpenProject (1.0.1).

- list_work_packages(no_parent_only=True) returns the top-level work packages
  only (#173): OpenProject has no "no parent" filter, the tool filters itself.
- A milestone's single date is shown by get/list/create/update, and what
  became of start_date/due_date on a milestone is stated; the scheduling mode
  is shown (#174).
- The create answer flags what OpenProject filled in (a new child's dates
  from its parent), and the update answer echoes every field it set or
  cleared, parent and description included (#175).

Each test reads the state back from the server rather than trusting the
tool's answer, and deletes what it created.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_work_package_output.py -m integration -v
"""

import contextlib
import json
import re
from typing import Any

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.server import get_client

pytestmark = pytest.mark.integration

ANY_STATUS = json.dumps([{"status": {"operator": "*", "values": []}}])


def _wp_id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse a work package id from: {text!r}"
    return int(match.group(1))


def _listed_ids(text: str) -> list[int]:
    return [int(i) for i in re.findall(r"^### .*? #(\d+):", text, re.MULTILINE)]


@pytest.fixture
async def new_wp(openproject_target, op_tool):
    """create(subject, **kwargs) -> (id, answer) via the tool; deletes them afterwards."""
    created: list[int] = []

    async def create(subject: str, **kwargs: Any) -> tuple[int, str]:
        kwargs.setdefault("type_id", openproject_target.type_id)
        text = await op_tool(
            "create_work_package",
            project_id=openproject_target.project_id,
            subject=f"[wp-output] {subject}",
            **kwargs,
        )
        assert "created successfully" in text.lower(), text
        wp_id = _wp_id(text)
        created.append(wp_id)
        return wp_id, text

    yield create
    # Children first; deleting a parent also deletes its children.
    for wp_id in reversed(created):
        with contextlib.suppress(Exception):
            await op_tool("delete_work_package", work_package_id=wp_id)


async def _all_in_project(project_id: int) -> list[dict[str, Any]]:
    """Every work package of the project, open and closed, read directly."""
    client = get_client()
    rows: list[dict[str, Any]] = []
    page = 1
    while True:
        result = await client.get_work_packages(
            project_id=project_id, filters=ANY_STATUS, offset=page, page_size=100
        )
        batch = result["_embedded"]["elements"]
        rows += batch
        if not batch or len(rows) >= result["total"]:
            return rows
        page += 1


# --- #173: no_parent_only ------------------------------------------------------


async def test_no_parent_only_lists_only_top_level_work_packages(
    openproject_target,
    new_wp,
    op_tool,
):
    parent, _ = await new_wp("parent")
    child, _ = await new_wp("child", parent_id=parent)
    grandchild, _ = await new_wp("grandchild", parent_id=child)
    top, _ = await new_wp("top level")

    text = await op_tool(
        "list_work_packages",
        project_id=openproject_target.project_id,
        active_only=False,
        no_parent_only=True,
        page_size=100,
    )
    listed = _listed_ids(text)
    assert parent in listed and top in listed, text
    assert child not in listed and grandchild not in listed, text

    # Exactly the project's top-level work packages, as the server has them.
    rows = await _all_in_project(openproject_target.project_id)
    expected = {
        r["id"] for r in rows if not (r["_links"].get("parent") or {}).get("href")
    }
    assert set(listed) == expected


async def test_no_parent_only_pages_over_top_level_work_packages(
    openproject_target,
    new_wp,
    op_tool,
):
    parent, _ = await new_wp("paged parent")
    for n in range(3):
        await new_wp(f"paged child {n}", parent_id=parent)
    await new_wp("paged top 1")
    await new_wp("paged top 2")

    # Both calls sort explicitly: without sort_by, a loaded server returned
    # the rows in another order on the second call (#233).
    everything = _listed_ids(
        await op_tool(
            "list_work_packages",
            project_id=openproject_target.project_id,
            active_only=False,
            no_parent_only=True,
            page_size=100,
            sort_by="created_at",
        )
    )
    assert len(everything) >= 3
    second = await op_tool(
        "list_work_packages",
        project_id=openproject_target.project_id,
        active_only=False,
        no_parent_only=True,
        offset=1,
        page_size=1,
        sort_by="created_at",
    )
    assert _listed_ids(second) == everything[1:2]
    noun = "work package" if len(everything) == 1 else "work packages"
    assert f"Showing 2-2 of {len(everything)} {noun} total" in second, second


# --- #174: milestone dates and the scheduling mode -------------------------------


async def _read(wp_id: int) -> dict[str, Any]:
    return await get_client().get_work_package(wp_id)


def _mode_line(wp: dict[str, Any]) -> str:
    """The line the tools show for the work package's scheduling mode."""
    manual = wp["scheduleManually"]
    return "**Scheduling mode**: " + ("manual" if manual else "automatic")


@pytest.fixture
async def milestone_type(openproject_target) -> int:
    types = await get_client().get_types(openproject_target.project_id)
    for work_type in types["_embedded"]["elements"]:
        if work_type.get("isMilestone"):
            return int(work_type["id"])
    pytest.skip("the scratch project has no milestone type")


async def test_milestone_date_is_shown_by_get_list_and_create(
    openproject_target,
    new_wp,
    milestone_type,
    op_tool,
):
    ms, created = await new_wp(
        "milestone", type_id=milestone_type, start_date="2026-12-21"
    )
    stored = await _read(ms)
    # OpenProject (15-18) stores a milestone's one date in "date".
    assert stored.get("date") == "2026-12-21", stored
    assert "startDate" not in stored and "dueDate" not in stored

    assert "**Date**: 2026-12-21\n" in created, created
    assert "From start_date 2026-12-21, OpenProject stored the date 2026-12-21." in (
        created
    )
    assert _mode_line(stored) in created

    detail = await op_tool("get_work_package", work_package_id=ms)
    assert "**Date**: 2026-12-21\n" in detail, detail
    assert _mode_line(stored) in detail, detail

    listed = await op_tool(
        "list_work_packages",
        project_id=openproject_target.project_id,
        type_ids=[milestone_type],
        active_only=False,
        page_size=100,
    )
    row = listed.split(f"#{ms}:", 1)[1].split("\n### ", 1)[0]
    assert "  Date: 2026-12-21\n" in row, listed


async def test_scheduling_mode_is_shown_for_a_task(openproject_target, new_wp, op_tool):
    task, created = await new_wp(
        "scheduled task", start_date="2026-12-01", due_date="2026-12-04"
    )
    stored = await _read(task)
    assert isinstance(stored.get("scheduleManually"), bool), stored
    assert _mode_line(stored) in created
    assert _mode_line(stored) in await op_tool("get_work_package", work_package_id=task)

    flipped = not stored["scheduleManually"]
    updated = await op_tool(
        "update_work_package", work_package_id=task, schedule_manually=flipped
    )
    after = await _read(task)
    assert _mode_line(after) in updated, updated
    if after["scheduleManually"] is flipped:
        assert "was not applied" not in updated, updated
    else:
        # OpenProject 15+ keeps a work package without predecessors or
        # children in manual scheduling (200, but unchanged); the answer
        # says so instead of implying the switch happened.
        assert flipped is False, after
        assert "schedule_manually=false was not applied" in updated, updated


async def test_milestone_create_with_two_dates_keeps_the_due_date(
    new_wp, milestone_type
):
    ms, created = await new_wp(
        "milestone two dates",
        type_id=milestone_type,
        start_date="2026-12-18",
        due_date="2026-12-21",
    )
    stored = await _read(ms)
    assert stored.get("date") == "2026-12-21", stored
    assert "**Date**: 2026-12-21\n" in created
    assert "Not kept: start_date 2026-12-18." in created, created


async def test_milestone_update_needs_both_dates_on_the_same_day(
    new_wp,
    milestone_type,
    op_tool,
):
    ms, _ = await new_wp(
        "milestone update", type_id=milestone_type, due_date="2026-12-21"
    )

    # One date alone is rejected (15-18: only a type change unifies the dates);
    # the error says why.
    with pytest.raises(ToolError) as caught:
        await op_tool(
            "update_work_package", work_package_id=ms, start_date="2026-12-29"
        )
    message = str(caught.value)
    assert message.startswith("Invalid input: "), message
    assert f"#{ms} is a milestone" in message, message
    assert (await _read(ms)).get("date") == "2026-12-21"

    updated = await op_tool(
        "update_work_package",
        work_package_id=ms,
        start_date="2027-01-04",
        due_date="2027-01-04",
    )
    assert (await _read(ms)).get("date") == "2027-01-04"
    assert "**Date**: 2027-01-04\n" in updated, updated
    assert "OpenProject stored the date 2027-01-04." in updated


# --- #175: what OpenProject set on create, and what an update changed ------------


async def test_create_flags_dates_a_new_child_gets_from_its_parent(new_wp):
    parent, _ = await new_wp("dated parent")
    await new_wp(
        "dated child", parent_id=parent, start_date="2026-12-07", due_date="2026-12-10"
    )
    parent_wp = await _read(parent)
    child, created = await new_wp("dateless child", parent_id=parent)
    child_wp = await _read(child)

    start, due = child_wp.get("startDate"), child_wp.get("dueDate")
    if parent_wp.get("startDate") or parent_wp.get("dueDate"):
        # The parent took its child's dates; OpenProject (15-18) gives a new
        # child without dates the parent's dates.
        assert (start, due) == (parent_wp.get("startDate"), parent_wp.get("dueDate"))
    if start or due:
        assert "⚠️ Set by OpenProject (not requested):\n" in created, created
        if start:
            assert f"  - start_date: {start}\n" in created
        if due:
            assert f"  - due_date: {due}\n" in created
        assert "gets its parent's dates" in created
    else:
        assert "Set by OpenProject" not in created, created


async def test_create_without_defaults_flags_nothing(new_wp):
    _, created = await new_wp(
        "nothing defaulted", start_date="2026-12-01", due_date="2026-12-02"
    )
    assert "Set by OpenProject" not in created, created


async def test_update_shows_parent_and_description(new_wp, op_tool):
    parent, _ = await new_wp("echo parent")
    wp_id, _ = await new_wp("echo child", description="Initial text")

    text = await op_tool("update_work_package", work_package_id=wp_id, parent_id=parent)
    assert f"**Parent**: #{parent} [wp-output] echo parent\n" in text, text
    # get_work_package shows the parent the same way.
    detail = await op_tool("get_work_package", work_package_id=wp_id)
    assert f"**Parent**: #{parent} [wp-output] echo parent\n" in detail, detail

    text = await op_tool(
        "update_work_package",
        work_package_id=wp_id,
        description="New text for the description",
    )
    # The description goes whole on the lines after its label (#277).
    assert "**Description**:\nNew text for the description\n" in text, text

    text = await op_tool(
        "update_work_package", work_package_id=wp_id, clear=["description", "parent"]
    )
    # Every field as it is now, as get_work_package gives it (#277).
    assert "**Description**: none\n" in text, text
    assert "**Parent**: none (top-level, or one you can't see)\n" in text, text
    after = await _read(wp_id)
    assert not (after.get("description") or {}).get("raw")
    assert not (after["_links"].get("parent") or {}).get("href")
    # A top-level work package says so, like get_project (#175).
    detail = await op_tool("get_work_package", work_package_id=wp_id)
    assert "**Parent**: none (top-level, or one you can't see)\n" in detail, detail


async def test_a_parent_the_key_cannot_see_reads_like_none(
    openproject_instance,
    openproject_target,
    op_tool,
):
    """A parent in a project the API key isn't a member of comes with a null
    href, exactly like no parent (17.9.8), which is why get_work_package's
    "none" line allows for a parent you can't see (#175)."""
    if openproject_instance is None:
        pytest.skip("needs the disposable container (creates a user)")
    from openproject_mcp.client import OpenProjectClient

    def new(subject: str, project_id: int, type_id: int, parent: int | None) -> int:
        links: dict[str, Any] = {
            "project": {"href": f"/api/v3/projects/{project_id}"},
            "type": {"href": f"/api/v3/types/{type_id}"},
        }
        if parent is not None:
            links["parent"] = {"href": f"/api/v3/work_packages/{parent}"}
        body = {"subject": f"[wp-output] {subject}", "_links": links}
        return int(openproject_instance.request("POST", "/work_packages", body)["id"])

    hidden = openproject_instance.create_scratch_project("mcp-hidden")
    parent = new(
        "hidden parent", hidden["id"], openproject_instance.type_id(hidden["id"]), None
    )
    here = openproject_target.project_id
    child = new("visible child", here, openproject_target.type_id, parent)
    member = {
        r["name"]: r["id"]
        for r in openproject_instance.request("GET", "/roles")["_embedded"]["elements"]
    }["Member"]
    user = openproject_instance.create_user_with_token()
    openproject_instance.request(
        "POST",
        "/memberships",
        {
            "_links": {
                "principal": {"href": f"/api/v3/users/{user['id']}"},
                "project": {"href": f"/api/v3/projects/{here}"},
                "roles": [{"href": f"/api/v3/roles/{member}"}],
            }
        },
    )
    as_user = OpenProjectClient(openproject_instance.url, user["api_key"])
    try:
        raw = await as_user.get_work_package(child)
        detail = await op_tool("get_work_package", as_user, work_package_id=child)
    finally:
        await as_user.aclose()
        with contextlib.suppress(Exception):
            openproject_instance.request("DELETE", f"/work_packages/{child}")
    assert not (raw["_links"].get("parent") or {}).get("href"), raw["_links"]
    assert "**Parent**: none (top-level, or one you can't see)\n" in detail, detail
