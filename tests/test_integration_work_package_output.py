"""What the work package tools show and find, against a real OpenProject (1.0.1).

- list_work_packages(no_parent_only=True) returns the top-level work packages
  only (#173): OpenProject has no "no parent" filter, the tool filters itself.

Each test reads the state back from the server rather than trusting the
tool's answer, and deletes what it created.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_work_package_output.py -m integration -v
"""

import contextlib
import json
import re
from typing import Any

import pytest

from openproject_mcp.server import get_client
from openproject_mcp.tools.work_packages import (
    create_work_package,
    delete_work_package,
    list_work_packages,
)

pytestmark = pytest.mark.integration

ANY_STATUS = json.dumps([{"status": {"operator": "*", "values": []}}])


def _wp_id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse a work package id from: {text!r}"
    return int(match.group(1))


def _listed_ids(text: str) -> list[int]:
    return [int(i) for i in re.findall(r"^### .*? #(\d+):", text, re.MULTILINE)]


@pytest.fixture
async def new_wp(openproject_target):
    """create(subject, **kwargs) -> (id, answer) via the tool; deletes them afterwards."""
    created: list[int] = []

    async def create(subject: str, **kwargs: Any) -> tuple[int, str]:
        kwargs.setdefault("type_id", openproject_target.type_id)
        text = await create_work_package.fn(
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
            await delete_work_package.fn(wp_id)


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
    openproject_target, new_wp
):
    parent, _ = await new_wp("parent")
    child, _ = await new_wp("child", parent_id=parent)
    grandchild, _ = await new_wp("grandchild", parent_id=child)
    top, _ = await new_wp("top level")

    text = await list_work_packages.fn(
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
    openproject_target, new_wp
):
    parent, _ = await new_wp("paged parent")
    for n in range(3):
        await new_wp(f"paged child {n}", parent_id=parent)
    await new_wp("paged top 1")
    await new_wp("paged top 2")

    everything = _listed_ids(
        await list_work_packages.fn(
            project_id=openproject_target.project_id,
            active_only=False,
            no_parent_only=True,
            page_size=100,
        )
    )
    assert len(everything) >= 3
    second = await list_work_packages.fn(
        project_id=openproject_target.project_id,
        active_only=False,
        no_parent_only=True,
        offset=1,
        page_size=1,
    )
    assert _listed_ids(second) == everything[1:2]
    assert f"Showing 2-2 of {len(everything)} total" in second, second
