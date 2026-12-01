"""Live integration smoke test for the flattened work-package tools.

Skipped by default. It exercises the real flattened payload-building end to end
(create -> read-back -> update(status) -> delete) against a live OpenProject
instance, so the change is covered beyond signatures/imports. It cleans up the
work package it creates.

The read-back uses both ``get_work_package`` (by ID) and ``search_work_packages``
(by subject or ID). The tool imports are at module top so a missing/renamed tool
fails collection even when this test is skipped.

Runs against a disposable container (OPENPROJECT_DOCKER=1) or a live instance
(OPENPROJECT_SMOKE=1 + OPENPROJECT_TEST_PROJECT_ID + credentials); see
tests/conftest.py. Skipped otherwise.

    OPENPROJECT_DOCKER=1 uv run pytest -m integration -v
"""

import os
import re

import pytest

from openproject_mcp.tools.work_packages import (
    create_work_package,
    delete_work_package,
    get_work_package,
    search_work_packages,
    update_work_package,
)

STATUS_ID = os.getenv("OPENPROJECT_TEST_STATUS_ID")

pytestmark = pytest.mark.integration


def _wp_id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse work package id from: {text!r}"
    return int(match.group(1))


async def test_work_package_crud_roundtrip(openproject_target):
    # @mcp.tool wraps the coroutine in a FunctionTool; the callable is at `.fn`.
    create = create_work_package.fn
    update = update_work_package.fn
    get = get_work_package.fn
    search = search_work_packages.fn
    delete = delete_work_package.fn

    created = await create(
        project_id=openproject_target.project_id,
        subject="[smoke] flattened create/update payload",
        type_id=openproject_target.type_id,
        description="Temporary work package from the integration smoke test.",
    )
    assert "created successfully" in created.lower(), created
    wp_id = _wp_id(created)

    try:
        detail = await get(work_package_id=wp_id)
        assert f"Work Package #{wp_id}" in detail, detail
        assert "Temporary work package" in detail, detail

        found = await search(query=str(wp_id), project_id=openproject_target.project_id)
        assert str(wp_id) in found, found

        kwargs = {"work_package_id": wp_id, "subject": "[smoke] updated subject"}
        if STATUS_ID:
            kwargs["status_id"] = int(STATUS_ID)
        updated = await update(**kwargs)
        assert "updated successfully" in updated.lower(), updated
    finally:
        deleted = await delete(wp_id)
        assert "deleted successfully" in deleted.lower(), deleted
