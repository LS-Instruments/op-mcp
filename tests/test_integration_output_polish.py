"""Output wording against a real OpenProject (#194).

- Booleans read "Yes"/"No", never Python's True/False
  (get_work_package_allowed_values on scheduleManually).
- search_work_packages and list_work_package_children print one header, not
  their own title plus a second "Found N work package(s)" line; the title
  says "Found N work package(s)" like every work package list (#233).
- A 404 asks the caller to check the ID (an MCP caller has no URL) and keeps
  the "Not found:" category.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_output_polish.py -m integration -v
"""

import contextlib
import re
import uuid

import pytest
from fastmcp.exceptions import ToolError

pytestmark = pytest.mark.integration


def _wp_id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse a work package id from: {text!r}"
    return int(match.group(1))


@pytest.fixture
async def family(openproject_target, op_tool):
    """(parent_id, [child ids], marker): a parent with two children, deleted afterwards."""
    marker = f"polish-{uuid.uuid4().hex[:8]}"
    created: list[int] = []

    async def create(subject: str, **kwargs: object) -> int:
        text = await op_tool(
            "create_work_package",
            project_id=openproject_target.project_id,
            subject=f"[{marker}] {subject}",
            type_id=openproject_target.type_id,
            **kwargs,
        )
        created.append(_wp_id(text))
        return created[-1]

    parent = await create("parent")
    children = [await create(f"child {i}", parent_id=parent) for i in (1, 2)]
    yield parent, children, marker
    for wp_id in reversed(created):
        with contextlib.suppress(Exception):
            await op_tool("delete_work_package", work_package_id=wp_id)


async def test_allowed_values_show_booleans_as_yes_no(family, op_tool):
    parent, _, _ = family
    text = await op_tool(
        "get_work_package_allowed_values",
        work_package_id=parent,
        fields=["scheduleManually"],
    )
    assert re.search(r"\(`scheduleManually`\): (Yes|No)\b", text), text
    assert "True" not in text and "False" not in text, text


async def test_children_list_has_one_header(family, op_tool):
    parent, children, _ = family
    text = await op_tool("list_work_package_children", work_package_id=parent)
    assert text.startswith(
        f"✅ **Children of Work Package #{parent}**: Found 2 work package(s)\n\n### "
    ), text
    assert text.count("Found") == 1, text
    for child in children:
        assert f"#{child}:" in text, text


async def test_search_has_one_header(family, op_tool):
    _, _, marker = family
    text = await op_tool("search_work_packages", query=marker)
    assert text.startswith(
        f"🔍 **Search Results for '{marker}'** (active only): "
        "Found 3 work package(s)\n\n### "
    ), text
    assert text.count("Found") == 1, text


async def test_not_found_asks_to_check_the_id(openproject_target, op_tool):
    with pytest.raises(ToolError) as caught:
        await op_tool("get_work_package", work_package_id=99_999_999)
    text = str(caught.value)
    assert text.startswith("Not found: "), text
    assert "Check the ID" in text, text
    # It names the OPENPROJECT_URL setting (#203), but never asks for a URL.
    assert "URL" not in text.replace("OPENPROJECT_URL", ""), text
