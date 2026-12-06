"""Allowed values carry their names against a real OpenProject (#356).

Parent candidates are work packages, named by their subject: the allowed
values of ``parent`` print "id: subject", never "id: ?".

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_allowed_value_names.py -m integration -v
"""

import contextlib
import re
import uuid

import pytest

pytestmark = pytest.mark.integration


async def test_parent_candidates_are_named(openproject_target, op_tool):
    marker = f"names-{uuid.uuid4().hex[:8]}"
    text = await op_tool(
        "create_work_package",
        project_id=openproject_target.project_id,
        subject=f"[{marker}] child",
        type_id=openproject_target.type_id,
    )
    match = re.search(r"#(\d+)", text)
    assert match, text
    wp_id = int(match.group(1))
    try:
        text = await op_tool(
            "get_work_package_allowed_values", work_package_id=wp_id, fields=["parent"]
        )
    finally:
        with contextlib.suppress(Exception):
            await op_tool("delete_work_package", work_package_id=wp_id)

    allowed = re.search(r"\(`parent`\).*\n  Allowed \([^)]*\): (.*)\n", text)
    assert allowed, text
    entries = allowed.group(1).split(", ")
    assert not [e for e in entries if re.fullmatch(r"\d+: \?", e)], text
