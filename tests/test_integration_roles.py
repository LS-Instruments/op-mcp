"""list_roles and get_role mark the roles a project membership can't use (#196).

Against the roles a fresh OpenProject seeds: the built-in "Non member" and
"Anonymous" roles and the global "Standard global role" (where the version
seeds it) are listed apart from the project roles and marked; "Member" is a
project role. Runs only against the disposable container, whose seeded role
names are known.

    OPENPROJECT_DOCKER=1 uv run pytest -m integration tests/test_integration_roles.py -v
"""

import re

import pytest

pytestmark = pytest.mark.integration


def _sections(text: str) -> tuple[str, str]:
    project, _, others = text.partition("**Other roles**")
    assert "**Project roles**" in project, text
    return project, others


def _role_id(text: str, name: str) -> int:
    match = re.search(rf"- \*\*{re.escape(name)}\*\* \(ID: (\d+),", text)
    assert match, f"{name!r} not listed:\n{text}"
    return int(match.group(1))


async def test_seeded_special_roles_are_marked(openproject_target, op_tool):
    if openproject_target.source != "docker":
        pytest.skip("needs the seeded roles of a fresh container")

    text = await op_tool("list_roles")
    project, others = _sections(text)

    assert re.search(r"- \*\*Member\*\* \(ID: \d+, kind: project\)\n", project), text
    assert "**Member**" not in others, text
    for name in ("Non member", "Anonymous"):
        assert name not in project, text
        assert re.search(
            rf"- \*\*{name}\*\* \(ID: \d+, kind: builtin\) "
            r"\(OpenProject applies it itself\)",
            others,
        ), text
    if "Standard global role" in text:  # seeded on the newer majors
        assert "Standard global role" not in project, text
        assert re.search(
            r"- \*\*Standard global role\*\* \(ID: \d+, kind: global\) "
            r"\(given outside any project\)",
            others,
        ), text


async def test_get_role_says_whether_a_project_can_use_it(openproject_target, op_tool):
    if openproject_target.source != "docker":
        pytest.skip("needs the seeded roles of a fresh container")

    listed = await op_tool("list_roles")

    member = await op_tool("get_role", role_id=_role_id(listed, "Member"))
    assert "**Kind**: project (use it in role_ids of create_membership" in member, (
        member
    )

    non_member = await op_tool("get_role", role_id=_role_id(listed, "Non member"))
    assert (
        "**Kind**: builtin (can't be given in a project membership; "
        "OpenProject applies it itself)\n"
    ) in non_member, non_member
