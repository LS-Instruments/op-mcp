"""The single write path against a real OpenProject (#142, #143).

update_work_package is the only tool that changes a work package: it sets the
assignee, parent and version, and its ``clear`` list empties them (and the
dates and the description). create_work_package takes parent_id, and applies
status_id with an update after creating. Each test reads the state back from
the server instead of trusting the tool's answer, and deletes what it created.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_write_path.py -m integration -v
"""

import contextlib
import json
import re
from typing import Any
from urllib.parse import quote

import pytest

from openproject_mcp.server import get_client
from openproject_mcp.tools.versions import create_version

pytestmark = pytest.mark.integration


def _wp_id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse a work package id from: {text!r}"
    return int(match.group(1))


def _href_id(link: dict[str, Any] | None) -> int | None:
    """ID at the end of a link's href, or None when the link is unset."""
    href = (link or {}).get("href")
    return int(str(href).rstrip("/").rsplit("/", 1)[-1]) if href else None


def _link(wp: dict[str, Any], name: str) -> int | None:
    return _href_id((wp.get("_links") or {}).get(name))


def _version(wp: dict[str, Any]) -> int | None:
    """The work package's version: the ``version`` link, or on OpenProject
    17.9+, which replaced it, the first of ``targetVersions``."""
    links = wp.get("_links") or {}
    if "version" in links:
        return _href_id(links["version"])
    targets = links.get("targetVersions") or []
    return _href_id(targets[0]) if targets else None


def _allowed_ids(field_schema: dict[str, Any]) -> list[int]:
    """IDs a form schema field allows, when they are listed inline."""
    embedded = (field_schema.get("_embedded") or {}).get("allowedValues")
    if isinstance(embedded, list):
        return [int(v["id"]) for v in embedded if "id" in v]
    linked = (field_schema.get("_links") or {}).get("allowedValues")
    if isinstance(linked, list):
        return [i for i in (_href_id(v) for v in linked) if i is not None]
    return []


@pytest.fixture
async def new_wp(openproject_target, op_tool):
    """create(subject, **kwargs) -> id via the tool; deletes them all afterwards."""
    created: list[int] = []

    async def create(subject: str, **kwargs: Any) -> int:
        text = await op_tool(
            "create_work_package",
            project_id=openproject_target.project_id,
            subject=f"[write-path] {subject}",
            type_id=openproject_target.type_id,
            **kwargs,
        )
        assert "created successfully" in text.lower(), text
        wp_id = _wp_id(text)
        created.append(wp_id)
        return wp_id

    yield create
    # Children first; deleting a parent also deletes its children, so an
    # already deleted one is not an error here.
    for wp_id in reversed(created):
        with contextlib.suppress(Exception):
            await op_tool("delete_work_package", work_package_id=wp_id)


async def _read(wp_id: int) -> dict[str, Any]:
    return await get_client().get_work_package(wp_id)


async def _admin_user_id() -> int:
    """The admin user to assign: the API user, unless that is OpenProject's
    built-in System user (the disposable container's token), which cannot be
    a project member; then the seeded user with login 'admin'."""
    client = get_client()
    me = await client._request("GET", "/users/me")
    if me.get("login"):
        return me["id"]
    login_filter = json.dumps([{"login": {"operator": "=", "values": ["admin"]}}])
    users = await client._request("GET", f"/users?filters={quote(login_filter)}")
    elements = (users.get("_embedded") or {}).get("elements") or []
    if not elements:
        pytest.skip("the API user is not a real user and there is no 'admin' user")
    return elements[0]["id"]


async def _assignable_admin(project_id: int, wp_id: int) -> tuple[int, int | None]:
    """(admin user id, membership id to delete afterwards or None).

    The assignee must be a project member with an assignable role. The admin
    is not always one in the scratch project; then add a membership.
    """
    client = get_client()
    me = await _admin_user_id()
    form = await client.get_work_package_form(wp_id)
    schema = (form.get("_embedded") or {}).get("schema") or {}
    assignee = schema.get("assignee") or {}
    href = ((assignee.get("_links") or {}).get("allowedValues") or {}).get("href")
    if href:
        sep = "&" if "?" in href else "?"
        users = await client.get_by_href(f"{href}{sep}pageSize=200")
        ids = [u.get("id") for u in (users.get("_embedded") or {}).get("elements", [])]
    else:
        ids = _allowed_ids(assignee)
    if me in ids:
        return me, None

    roles = (await client._request("GET", "/roles"))["_embedded"]["elements"]
    by_name = {r.get("name"): r["id"] for r in roles}
    role_id = by_name.get("Member") or by_name.get("Project admin")
    if role_id is None:
        pytest.skip("no 'Member' or 'Project admin' role to make the user assignable")
    membership = await client.create_membership(
        {"project_id": project_id, "user_id": me, "role_ids": [role_id]}
    )
    return me, membership["id"]


async def test_clear_assignee_unassigns(openproject_target, new_wp, op_tool):
    wp = await new_wp("assignee")
    me, membership = await _assignable_admin(openproject_target.project_id, wp)
    try:
        await op_tool("update_work_package", work_package_id=wp, assignee_id=me)
        assert _link(await _read(wp), "assignee") == me

        await op_tool("update_work_package", work_package_id=wp, clear=["assignee"])
        after = await _read(wp)
        assert _link(after, "assignee") is None, after["_links"].get("assignee")
        assert "**Assignee**: Unassigned" in await op_tool(
            "get_work_package", work_package_id=wp
        )
    finally:
        if membership is not None:
            await get_client().delete_membership(membership)


async def test_version_set_on_create_and_update_and_cleared(
    openproject_target, new_wp, op_tool
):
    """On every supported version, including 17.9+ where the work package has
    targetVersions instead of a version link (#161)."""
    text = await create_version(
        project_id=openproject_target.project_id, name="[write-path] v1"
    )
    match = re.search(r"\*\*ID\*\*: #(\d+)", text)
    assert match, text
    version = int(match.group(1))
    created = await new_wp("version on create", version_id=version)
    wp = await new_wp("version")
    try:
        assert _version(await _read(created)) == version

        await op_tool("update_work_package", work_package_id=wp, version_id=version)
        assert _version(await _read(wp)) == version
        assert f"(ID: {version})" in await op_tool(
            "get_work_package", work_package_id=wp
        )

        listed = await op_tool(
            "list_work_packages",
            project_id=openproject_target.project_id,
            version_ids=[version],
        )
        assert f"#{wp}" in listed and f"#{created}" in listed, listed

        await op_tool("update_work_package", work_package_id=wp, clear=["version"])
        after = await _read(wp)
        assert _version(after) is None, after["_links"]
    finally:
        # The version can only go once nothing uses it.
        await op_tool("delete_work_package", work_package_id=wp)
        await op_tool("delete_work_package", work_package_id=created)
        await get_client()._request("DELETE", f"/versions/{version}")


async def test_clear_dates_empties_both(new_wp, op_tool):
    wp = await new_wp("dates", start_date="2026-03-02", due_date="2026-03-06")
    before = await _read(wp)
    assert (before["startDate"], before["dueDate"]) == ("2026-03-02", "2026-03-06")

    await op_tool(
        "update_work_package", work_package_id=wp, clear=["start_date", "due_date"]
    )
    after = await _read(wp)
    assert after.get("startDate") is None, after.get("startDate")
    assert after.get("dueDate") is None, after.get("dueDate")


async def test_clear_one_date_keeps_the_other(new_wp, op_tool):
    wp = await new_wp("one date", start_date="2026-03-02", due_date="2026-03-06")

    await op_tool("update_work_package", work_package_id=wp, clear=["due_date"])
    after = await _read(wp)
    assert after.get("startDate") == "2026-03-02"
    assert after.get("dueDate") is None, after.get("dueDate")


async def test_clear_description_empties_it(new_wp, op_tool):
    wp = await new_wp("description", description="Text that is about to go.")
    assert (await _read(wp))["description"]["raw"] == "Text that is about to go."

    await op_tool("update_work_package", work_package_id=wp, clear=["description"])
    after = await _read(wp)
    assert not (after.get("description") or {}).get("raw"), after.get("description")
    assert "**Description**" not in await op_tool(
        "get_work_package", work_package_id=wp
    )


async def test_parent_id_sets_and_clear_parent_removes(new_wp, op_tool):
    parent = await new_wp("parent")
    child = await new_wp("child")

    await op_tool("update_work_package", work_package_id=child, parent_id=parent)
    assert _link(await _read(child), "parent") == parent
    assert f"**Parent**: #{parent}" in await op_tool(
        "get_work_package", work_package_id=child
    )

    await op_tool("update_work_package", work_package_id=child, clear=["parent"])
    after = await _read(child)
    assert _link(after, "parent") is None, after["_links"].get("parent")


async def test_create_with_parent_id_makes_a_child(new_wp):
    parent = await new_wp("parent for create")
    child = await new_wp("child by create", parent_id=parent)

    assert _link(await _read(child), "parent") == parent


async def test_create_with_status_id_ends_in_that_status(new_wp):
    # Which statuses the workflow lets this user move a new work package to:
    # the transitions from the type's default status, read from a probe.
    probe = await new_wp("status probe")
    probe_wp = await _read(probe)
    default_status = _link(probe_wp, "status")
    form = await get_client().get_work_package_form(probe, current=probe_wp)
    schema = (form.get("_embedded") or {}).get("schema") or {}
    targets = [
        s for s in _allowed_ids(schema.get("status") or {}) if s != default_status
    ]
    if not targets:
        pytest.skip(f"the workflow allows no status other than #{default_status}")
    status = targets[0]

    wp = await new_wp("with status", status_id=status)
    assert _link(await _read(wp), "status") == status
