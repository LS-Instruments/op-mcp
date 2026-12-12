"""Categories against a real OpenProject (#57): a project's categories, a
work package filed under one, the list filtered by it, the category set,
cleared, and what a move to another project does with it.

OpenProject 15-18 can't create categories through the API (#571), so the
test makes them with one rails runner in the container. Of the two
categories of its first project, the second project has one of the same
name: a move relinks that one to the target's, and empties the other,
without a warning; the answer lists both changes.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_categories.py -m integration -v
"""

import asyncio
import contextlib
import re

import pytest

pytestmark = pytest.mark.integration


def _id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse an id from: {text!r}"
    return int(match.group(1))


async def test_categories_from_listing_to_a_move(
    openproject_target, openproject_instance, op_tool
):
    if openproject_target.source != "docker":
        pytest.skip("needs the container: categories are made with rails runner")
    here, there = [
        (await asyncio.to_thread(openproject_instance.create_scratch_project))["id"]
        for _ in range(2)
    ]
    source = await asyncio.to_thread(
        openproject_instance.create_categories,
        here,
        "Integration assembly",
        "Integration spare part",
    )
    target = await asyncio.to_thread(
        openproject_instance.create_categories, there, "Integration assembly"
    )
    kept, dropped = source["Integration assembly"], source["Integration spare part"]
    other = target["Integration assembly"]

    listed = await op_tool("list_categories", project_id=here)
    assert f"- **Integration assembly** (ID: {kept})\n" in listed, listed
    assert f"- **Integration spare part** (ID: {dropped})\n" in listed, listed
    assert "Default assignee" not in listed, listed
    assert "of 2 work package categories total" in listed, listed

    type_id = await asyncio.to_thread(openproject_instance.type_id, here)
    filed = await op_tool(
        "create_work_package",
        project_id=here,
        subject="[categories] filed",
        type_id=type_id,
        category_id=kept,
    )
    filed_id = _id(filed)
    plain_id = _id(
        await op_tool(
            "create_work_package",
            project_id=here,
            subject="[categories] plain",
            type_id=type_id,
        )
    )
    try:
        assert f"**Category**: Integration assembly (ID: {kept})\n" in filed, filed
        assert "  - category:" not in filed, filed

        by_category = await op_tool(
            "list_work_packages", project_id=here, category_ids=[kept]
        )
        assert f"#{filed_id}" in by_category, by_category
        assert f"#{plain_id}" not in by_category, by_category

        updated = await op_tool(
            "update_work_package", work_package_id=plain_id, category_id=dropped
        )
        assert f"**Category**: Integration spare part (ID: {dropped})\n" in updated
        cleared = await op_tool(
            "update_work_package", work_package_id=plain_id, clear=["category"]
        )
        assert "**Category**: none\n" in cleared, cleared
        await op_tool(
            "update_work_package", work_package_id=plain_id, category_id=dropped
        )

        # A move: relinked by name, or emptied, as the answer's changes say.
        relinked = await op_tool(
            "update_work_package", work_package_id=filed_id, project_id=there
        )
        assert (
            f"  - category: Integration assembly (ID: {kept}) → "
            f"Integration assembly (ID: {other})\n"
        ) in relinked, relinked
        emptied = await op_tool(
            "update_work_package", work_package_id=plain_id, project_id=there
        )
        assert (
            f"  - category: Integration spare part (ID: {dropped}) → none\n"
        ) in emptied, emptied
        assert "**Category**: none\n" in emptied, emptied
    finally:
        for wp_id in (filed_id, plain_id):
            with contextlib.suppress(Exception):
                await op_tool("delete_work_package", work_package_id=wp_id)
