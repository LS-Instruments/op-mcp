"""Known or suspected differences between OpenProject versions (issue #31).

Each test exercises one behaviour that was suspected to differ across the
supported versions (docs/versioning.md: the last four majors). Run on the CI
matrix (.github/workflows/integration.yml) or locally:

    OPENPROJECT_DOCKER=1 OPENPROJECT_DOCKER_IMAGE=openproject/openproject:15.5.1 \\
    uv run pytest tests/test_integration_compat.py -v
"""

import re
import warnings

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.server import get_client
from openproject_mcp.services.users import SYSTEM_USER_NOTE, is_system_user
from openproject_mcp.tools.connection import check_permissions
from openproject_mcp.tools.connection import test_connection as connection_tool
from openproject_mcp.tools.relations import (
    create_work_package_relation,
    list_work_package_relations,
)
from openproject_mcp.tools.sprints import list_sprints
from openproject_mcp.tools.time_entries import (
    create_time_entry,
    list_time_entries,
    list_time_entry_activities,
    update_time_entry,
)

pytestmark = pytest.mark.integration


def _id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse an id from: {text!r}"
    return int(match.group(1))


def _version_tuple(version):
    return tuple(int(p) for p in re.findall(r"\d+", version or "")[:2]) or None


async def _new_wp(op_tool, target, subject):
    return _id(
        await op_tool(
            "create_work_package",
            project_id=target.project_id,
            subject=subject,
            type_id=target.type_id,
        )
    )


async def _allowed_activities(wp_id):
    """Activity IDs OpenProject allows for time on this work package (from the form)."""
    form = await get_client()._request(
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
    return [a["id"] for a in allowed]


async def _activity_of(time_entry_id):
    entry = await get_client()._request("GET", f"/time_entries/{time_entry_id}")
    href = entry.get("_links", {}).get("activity", {}).get("href") or ""
    return int(href.rstrip("/").rsplit("/", 1)[-1]) if href else None


async def test_list_time_entries_filtered_by_work_package(openproject_target, op_tool):
    wp = await _new_wp(op_tool, openproject_target, "[compat] time entries filter")
    try:
        activities = await _allowed_activities(wp)
        if not activities:
            pytest.skip("no time-entry activities in this project")
        created = await create_time_entry(
            work_package_id=wp,
            hours=1.5,
            spent_on="2026-09-01",
            activity_id=activities[0],
        )
        assert "created successfully" in created.lower(), created

        listed = await list_time_entries(work_package_id=wp)
        assert "❌" not in listed, listed
        assert f"#{_id(created)}" in listed, listed
    finally:
        await op_tool("delete_work_package", work_package_id=wp)


async def test_time_entry_activity_is_stored(openproject_target, op_tool):
    """The activity sent on create and update is the one OpenProject stores."""
    wp = await _new_wp(op_tool, openproject_target, "[compat] time entry activity")
    try:
        activities = await _allowed_activities(wp)
        if len(activities) < 2:
            pytest.skip("need two time-entry activities to tell them apart")
        first, second = (
            activities[-1],
            activities[-2],
        )  # avoid the default (usually first)

        created = await create_time_entry(
            work_package_id=wp, hours=1, spent_on="2026-09-01", activity_id=first
        )
        assert "created successfully" in created.lower(), created
        entry_id = _id(created)
        assert await _activity_of(entry_id) == first

        updated = await update_time_entry(time_entry_id=entry_id, activity_id=second)
        assert "❌" not in updated, updated
        assert await _activity_of(entry_id) == second
    finally:
        await op_tool("delete_work_package", work_package_id=wp)


async def test_list_time_entry_activities_reports_real_activities(
    openproject_target, op_tool
):
    """Issue #22: the tool must list the instance's activities, not invented IDs."""
    wp = await _new_wp(op_tool, openproject_target, "[compat] activities")
    try:
        allowed = await _allowed_activities(wp)
        listed = await list_time_entry_activities(work_package_id=wp)
        assert "❌" not in listed, listed
        for activity_id in allowed:
            assert f"(ID: {activity_id})" in listed, listed

        in_project = await list_time_entry_activities(
            project_id=openproject_target.project_id
        )
        assert "Common Time Entry Activities" not in in_project, in_project

        # Without a work package or project there is no real list to show:
        # the tool says what to pass instead of inventing one.
        with pytest.raises(ToolError, match=r"^Invalid input: ") as no_context:
            await list_time_entry_activities()
        assert "Common Time Entry Activities" not in str(no_context.value)
    finally:
        await op_tool("delete_work_package", work_package_id=wp)


async def test_list_relations_of_work_package(openproject_target, op_tool):
    a = await _new_wp(op_tool, openproject_target, "[compat] relation a")
    b = await _new_wp(op_tool, openproject_target, "[compat] relation b")
    try:
        created = await create_work_package_relation(from_id=b, to_id=a, type="follows")
        assert "❌" not in created, created

        listed = await list_work_package_relations(work_package_id=a)
        assert "❌" not in listed, listed
        assert "(1)" in listed, listed  # exactly one relation reported
    finally:
        await op_tool("delete_work_package", work_package_id=b)
        await op_tool("delete_work_package", work_package_id=a)


async def test_sprints_need_17_3(openproject_target):
    """Below 17.3 the sprint tools say so clearly (#30); from 17.3 they work."""
    version = _version_tuple(openproject_target.core_version)
    if version is None:
        pytest.skip("server version unknown (live instance without a reported version)")
    if version < (17, 3):
        with pytest.raises(ToolError, match=r"^Unavailable: ") as caught:
            await list_sprints(project_id=openproject_target.project_id)
        message = str(caught.value)
        assert "need OpenProject 17.3 or later" in message, message
        assert openproject_target.core_version in message, message
    else:
        result = await list_sprints(project_id=openproject_target.project_id)
        assert "❌" not in result, result


async def test_connection_reports_supported_version(openproject_target):
    result = await connection_tool()
    assert result.startswith("✅"), result
    if openproject_target.core_version:
        assert openproject_target.core_version in result, result
        assert "**Supported**: yes" in result, result
    # The System user warning follows whoever the configured key is (#236).
    me = await get_client()._request("GET", "/users/me")
    assert (SYSTEM_USER_NOTE in result) is is_system_user(me), (me, result)


async def test_version_visible_to_non_admin_keys(
    openproject_instance, openproject_target, monkeypatch
):
    """Records whether OpenProject reports its version to an ordinary API key.

    Version checks need ``coreVersion``; if only admins see it, they are skipped
    for normal users (the tools still work, just without the early message).
    """
    if openproject_instance is None:
        pytest.skip("needs the disposable container (creates a user)")
    import openproject_mcp.server as server
    from openproject_mcp.client import OpenProjectClient

    user = openproject_instance.create_user_with_token()
    client = OpenProjectClient(openproject_instance.url, user["api_key"])
    root = await client.test_connection()
    visible = bool(root.get("coreVersion"))
    warnings.warn(
        f"OpenProject {openproject_target.core_version}: coreVersion "
        f"{'IS' if visible else 'is NOT'} visible to a non-admin API key",
        stacklevel=1,
    )

    monkeypatch.setattr(server, "_client", client)
    result = await connection_tool()
    assert result.startswith("✅"), result
    if not visible:
        assert "not reported to this API key" in result, result
    # An ordinary person's key is not taken for the System user (#236).
    assert SYSTEM_USER_NOTE not in result, result
    permissions = await check_permissions()
    assert SYSTEM_USER_NOTE not in permissions, permissions
    assert "**Login**: (empty)" not in permissions, permissions

    # A non-admin key can read the API spec (#75), so endpoint detection works...
    from openproject_mcp import compat

    paths = await compat.api_paths(client)
    assert paths is not None, "a non-admin key could not read /api/v3/spec.json"

    # ...and sprint tools refuse up front on servers that don't offer sprints.
    version = _version_tuple(openproject_target.core_version)
    if version is not None and version < (17, 3):
        with pytest.raises(ToolError, match=r"^Unavailable: ") as refused:
            await list_sprints()
        assert "its API doesn't offer them" in str(refused.value)


async def test_spec_lists_sprints_only_from_17_3(openproject_target):
    """/api/v3/spec.json lists the sprint endpoints exactly on 17.3+ (#75)."""
    from openproject_mcp import compat

    version = _version_tuple(openproject_target.core_version)
    if version is None:
        pytest.skip("server version unknown")
    offered = await compat.has_endpoint(get_client(), "/api/v3/sprints")
    assert offered is (version >= (17, 3)), (openproject_target.core_version, offered)
