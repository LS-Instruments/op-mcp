"""Known or suspected differences between OpenProject versions (issue #31).

Each test exercises one behaviour that was suspected to differ across the
supported versions (ROADMAP §4a: the last four majors). Run on the CI matrix
(.github/workflows/integration.yml) or locally:

    OPENPROJECT_DOCKER=1 OPENPROJECT_DOCKER_IMAGE=openproject/openproject:14.6.3 \\
    uv run pytest tests/test_integration_compat.py -v
"""

import re

import pytest

from src.server import get_client
from src.tools.relations import (
    CreateRelationInput,
    create_work_package_relation,
    list_work_package_relations,
)
from src.tools.sprints import list_sprints
from src.tools.time_entries import (
    CreateTimeEntryInput,
    UpdateTimeEntryInput,
    create_time_entry,
    list_time_entries,
    list_time_entry_activities,
    update_time_entry,
)
from src.tools.work_packages import create_work_package, delete_work_package

pytestmark = pytest.mark.integration


def _id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse an id from: {text!r}"
    return int(match.group(1))


def _version_tuple(version):
    return tuple(int(p) for p in re.findall(r"\d+", version or "")[:2]) or None


async def _new_wp(target, subject):
    return _id(
        await create_work_package.fn(
            project_id=target.project_id, subject=subject, type_id=target.type_id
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
        form.get("_embedded", {}).get("schema", {}).get("activity", {})
        .get("_embedded", {}).get("allowedValues", [])
    )
    return [a["id"] for a in allowed]


async def _activity_of(time_entry_id):
    entry = await get_client()._request("GET", f"/time_entries/{time_entry_id}")
    href = entry.get("_links", {}).get("activity", {}).get("href") or ""
    return int(href.rstrip("/").rsplit("/", 1)[-1]) if href else None


async def test_list_time_entries_filtered_by_work_package(openproject_target):
    wp = await _new_wp(openproject_target, "[compat] time entries filter")
    try:
        activities = await _allowed_activities(wp)
        if not activities:
            pytest.skip("no time-entry activities in this project")
        created = await create_time_entry.fn(
            input=CreateTimeEntryInput(
                work_package_id=wp, hours=1.5, spent_on="2026-09-01", activity_id=activities[0]
            )
        )
        assert "created successfully" in created.lower(), created

        listed = await list_time_entries.fn(work_package_id=wp)
        assert "❌" not in listed, listed
        assert f"#{_id(created)}" in listed, listed
    finally:
        await delete_work_package.fn(wp)


async def test_time_entry_activity_is_stored(openproject_target):
    """The activity sent on create and update is the one OpenProject stores."""
    wp = await _new_wp(openproject_target, "[compat] time entry activity")
    try:
        activities = await _allowed_activities(wp)
        if len(activities) < 2:
            pytest.skip("need two time-entry activities to tell them apart")
        first, second = activities[-1], activities[-2]  # avoid the default (usually first)

        created = await create_time_entry.fn(
            input=CreateTimeEntryInput(
                work_package_id=wp, hours=1, spent_on="2026-09-01", activity_id=first
            )
        )
        assert "created successfully" in created.lower(), created
        entry_id = _id(created)
        assert await _activity_of(entry_id) == first

        updated = await update_time_entry.fn(
            input=UpdateTimeEntryInput(time_entry_id=entry_id, activity_id=second)
        )
        assert "❌" not in updated, updated
        assert await _activity_of(entry_id) == second
    finally:
        await delete_work_package.fn(wp)


async def test_list_time_entry_activities_reports_real_activities(openproject_target):
    """Issue #22: the tool must list the instance's activities, not invented IDs."""
    wp = await _new_wp(openproject_target, "[compat] activities")
    try:
        allowed = await _allowed_activities(wp)
        listed = await list_time_entry_activities.fn(work_package_id=wp)
        assert "❌" not in listed, listed
        for activity_id in allowed:
            assert f"(ID: {activity_id})" in listed, listed

        in_project = await list_time_entry_activities.fn(project_id=openproject_target.project_id)
        assert "Common Time Entry Activities" not in in_project, in_project

        no_context = await list_time_entry_activities.fn()
        assert "Common Time Entry Activities" not in no_context, no_context
    finally:
        await delete_work_package.fn(wp)


async def test_list_relations_of_work_package(openproject_target):
    a = await _new_wp(openproject_target, "[compat] relation a")
    b = await _new_wp(openproject_target, "[compat] relation b")
    try:
        created = await create_work_package_relation.fn(
            input=CreateRelationInput(from_id=b, to_id=a, type="follows")
        )
        assert "❌" not in created, created

        listed = await list_work_package_relations.fn(work_package_id=a)
        assert "❌" not in listed, listed
        assert "(1)" in listed, listed  # exactly one relation reported
    finally:
        await delete_work_package.fn(b)
        await delete_work_package.fn(a)


async def test_sprints_on_17_3_and_later(openproject_target):
    version = _version_tuple(openproject_target.core_version)
    if version is None or version < (17, 3):
        pytest.skip(
            f"sprints need OpenProject 17.3+ (this is {openproject_target.core_version}); "
            "a clear message below 17.3 comes with #30"
        )
    result = await list_sprints.fn(project_id=openproject_target.project_id)
    assert "❌" not in result, result
