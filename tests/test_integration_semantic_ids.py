"""Work package IDs like "PROJ-42" against a real OpenProject (#283).

From OpenProject 17.4 on, a work package can be named by a project-based ID.
OpenProject resolves one in the path of /work_packages/{id}, but on 17 not in
filters, and on 17 and 18 not in links inside request bodies, so op-mcp
resolves it to the numeric ID first. Every parameter that takes a work
package is called here with a project-based ID, and must do what the numeric
ID does: on 17 the filters and links would otherwise fail or, for the time
entry activities, silently answer for the wrong context.

The project-based IDs come from converting one scratch project of this
module's own (``convert_project_to_semantic``): finding a work package by
one doesn't depend on the instance-wide setting, so this is safe on a shared
container. Only ``test_display_id_with_the_instance_setting`` switches the
instance to project-based IDs, and only on a container this session owns
(CI's), restoring it after. Before 17.4 the IDs fail as unavailable.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_semantic_ids.py -m integration -v
"""

import contextlib
import re
from dataclasses import dataclass
from typing import Any

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp import compat

pytestmark = pytest.mark.integration


def _version(core_version: str | None) -> tuple[int, ...] | None:
    return compat.parse_version(core_version)


def _id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"no ID in {text!r}"
    return int(match.group(1))


def _href_id(link: dict[str, Any] | None) -> int | None:
    href = (link or {}).get("href")
    return int(str(href).rstrip("/").rsplit("/", 1)[-1]) if href else None


@dataclass
class SemanticProject:
    project_id: int
    type_id: int
    ids: list[int]  # A, B, C, D
    semantic: dict[int, str]  # work package ID -> its project-based ID
    old_identifier: str  # the project's classic identifier, now an alias

    def sem(self, index: int) -> str:
        return self.semantic[self.ids[index]]


@pytest.fixture(scope="module")
def semantic_project(openproject_instance) -> SemanticProject:
    """A scratch project of this module's own with four work packages, given
    project-based IDs. Deleted with the session's other scratch projects."""
    if openproject_instance is None:
        pytest.skip("needs the disposable container (OPENPROJECT_DOCKER=1)")
    version = _version(openproject_instance.core_version)
    if version is None or version[:2] < compat.SEMANTIC_IDS:
        pytest.skip(
            f"project-based work package IDs need OpenProject 17.4+; this is "
            f"{openproject_instance.core_version}"
        )
    project = openproject_instance.create_scratch_project("mcp-sem")
    type_id = openproject_instance.type_id(project["id"])
    ids = [
        openproject_instance.request(
            "POST",
            f"/projects/{project['id']}/work_packages",
            {
                "subject": f"[semantic] {name}",
                "_links": {"type": {"href": f"/api/v3/types/{type_id}"}},
            },
        )["id"]
        for name in "ABCD"
    ]
    semantic = openproject_instance.convert_project_to_semantic(project["id"])
    assert set(ids) <= set(semantic), semantic
    assert all(re.fullmatch(r"[A-Z][A-Z0-9_]*-\d+", semantic[i]) for i in ids)
    return SemanticProject(project["id"], type_id, ids, semantic, project["identifier"])


async def test_every_parameter_takes_a_project_based_id(
    openproject_target, semantic_project, tmp_path, op_tool
):
    sp = semantic_project
    a, b, c, d = sp.ids
    sem_a, sem_b, sem_c, sem_d = (sp.sem(i) for i in range(4))
    client = openproject_target.client

    # Writes, each with the project-based ID.
    # update_work_package: work_package_id and parent_id (a link in the body:
    # OpenProject itself answers 500 for a project-based one).
    await op_tool("update_work_package", work_package_id=sem_b, parent_id=sem_a)
    assert _href_id((await client.get_work_package(b))["_links"]["parent"]) == a

    # create_work_package: parent_id.
    child = _id(
        await op_tool(
            "create_work_package",
            project_id=sp.project_id,
            subject="[semantic] child",
            type_id=sp.type_id,
            parent_id=sem_a,
        )
    )
    assert _href_id((await client.get_work_package(child))["_links"]["parent"]) == a

    # create_work_package_relation: from_id (path) and to_id (a link in the
    # body: OpenProject answers 422 for a project-based one).
    relation = await op_tool(
        "create_work_package_relation", from_id=sem_a, to_id=sem_c, type="relates"
    )
    relation_id = _id(relation.split("**ID**", 1)[1])
    stored = await client.get_work_package_relation(relation_id)
    assert {_href_id(stored["_links"]["from"]), _href_id(stored["_links"]["to"])} == {
        a,
        c,
    }

    # add_work_package_comment, upload_attachment: the path.
    await op_tool(
        "add_work_package_comment", work_package_id=sem_a, comment="semantic comment"
    )
    upload = tmp_path / "semantic.txt"
    upload.write_text("semantic attachment", encoding="utf-8")
    await op_tool("upload_attachment", work_package_id=sem_a, file_path=str(upload))

    # list_time_entry_activities: OpenProject 17 ignores a project-based ID in
    # the form's link, and lists no activities, or another context's.
    by_number = await op_tool("list_time_entry_activities", work_package_id=a)
    assert (
        await op_tool("list_time_entry_activities", work_package_id=sem_a) == by_number
    )
    activity = re.search(r"\(ID: (\d+)\)", by_number)
    assert activity, by_number

    # create_time_entry: a link in the body, ignored by OpenProject 17.
    entry = await op_tool(
        "create_time_entry",
        work_package_id=sem_a,
        hours=1.5,
        spent_on="2026-12-01",
        activity_id=int(activity.group(1)),
    )
    entry_id = _id(entry.split("**ID**", 1)[1])
    stored_entry = await client._request("GET", f"/time_entries/{entry_id}")
    links = stored_entry["_links"]
    assert _href_id(links.get("workPackage") or links.get("entity")) == a

    # Reads: the project-based ID gives what the numeric ID gives.
    reads = [
        ("get_work_package", "work_package_id", {}),
        ("list_work_package_activities", "work_package_id", {}),
        ("list_attachments", "work_package_id", {}),
        ("list_work_package_relations", "work_package_id", {}),  # involved filter
        ("list_work_package_children", "work_package_id", {}),  # parent filter
        ("list_time_entries", "work_package_id", {}),  # entity_id filter
        ("get_work_package_allowed_values", "work_package_id", {}),
        (
            "list_work_packages",
            "parent_id",
            {"project_id": sp.project_id, "active_only": False},
        ),
    ]
    for tool, parameter, others in reads:
        by_number = await op_tool(tool, **others, **{parameter: a})
        by_semantic = await op_tool(tool, **others, **{parameter: sem_a})
        assert by_semantic == by_number, tool

    # ... and they found what the writes made.
    assert f"#{b}" in await op_tool("list_work_package_children", work_package_id=sem_a)
    assert f"#{c}" in await op_tool(
        "list_work_package_relations", work_package_id=sem_a
    )
    assert "semantic.txt" in await op_tool("list_attachments", work_package_id=sem_a)
    assert f"#{entry_id}" in await op_tool("list_time_entries", work_package_id=sem_a)
    assert "semantic comment" in await op_tool(
        "list_work_package_activities", work_package_id=sem_a
    )
    listed = await op_tool(
        "list_work_packages",
        project_id=sp.project_id,
        parent_id=sem_a,
        active_only=False,
    )
    assert f"#{b}" in listed and f"#{child}" in listed

    # delete_work_package, last.
    deleted = await op_tool("delete_work_package", work_package_id=sem_d)
    assert f"Work package #{d} deleted successfully" in deleted
    with pytest.raises(ToolError, match=r"^Not found: "):
        await op_tool("get_work_package", work_package_id=d)
    with contextlib.suppress(ToolError):
        await op_tool("delete_work_package", work_package_id=child)


async def test_the_forms_a_caller_may_write(
    openproject_target, semantic_project, op_tool
):
    sp = semantic_project
    a = sp.ids[0]
    sem_a = sp.sem(0)
    expected = await op_tool("get_work_package", work_package_id=a)

    for written in (f"#{sem_a}", f"  {sem_a} ", f"#{a}", str(a)):
        assert await op_tool("get_work_package", work_package_id=written) == expected, (
            written
        )

    # The project's classic identifier stays an alias: "<old>-<number>".
    alias = f"{sp.old_identifier}-{sem_a.rsplit('-', 1)[1]}"
    assert await op_tool("get_work_package", work_package_id=alias) == expected

    # OpenProject matches the case exactly: a hint, not a guess.
    with pytest.raises(ToolError, match=r"^Not found: ") as caught:
        await op_tool("get_work_package", work_package_id=sem_a.lower())
    assert f"try '{sem_a}'" in str(caught.value)

    with pytest.raises(ToolError, match=r"^Invalid input: "):
        await op_tool("get_work_package", work_package_id=f"{sem_a} x")


async def test_display_id_with_the_instance_setting(
    openproject_instance, openproject_target, semantic_project, op_tool
):
    """With the instance switched to project-based IDs (17.5+), work packages
    carry theirs as displayId, and get_work_package leads with it; a parent
    link carries its parent's, which the answers give next to its number
    (#569)."""
    if not openproject_instance.may_change_settings:
        pytest.skip(
            "switches an instance-wide setting: only on a container this "
            "session owns (CI), or with OPENPROJECT_TEST_INSTANCE_SETTINGS=1"
        )
    version = _version(openproject_instance.core_version)
    if version is None or version[:2] < (17, 5):
        pytest.skip("the instance setting needs OpenProject 17.5+")
    a = semantic_project.ids[0]
    sem_a = semantic_project.sem(0)
    client = openproject_target.client
    assert (await client.get_work_package(a))["displayId"] == str(a)
    openproject_instance.set_work_package_identifier("semantic")
    try:
        assert (await client.get_work_package(a))["displayId"] == sem_a
        text = await op_tool("get_work_package", work_package_id=sem_a)
        assert text.startswith(f"✅ Work Package {sem_a} (#{a})\n"), text
        child = _id(
            await op_tool(
                "create_work_package",
                project_id=semantic_project.project_id,
                subject="[semantic] parent shown",
                type_id=semantic_project.type_id,
                parent_id=a,
            )
        )
        detail = await op_tool("get_work_package", work_package_id=child)
        assert f"**Parent**: {sem_a} (#{a}) [semantic] A\n" in detail, detail
        children = await op_tool("list_work_package_children", work_package_id=a)
        assert f"  Parent: {sem_a} (#{a}) [semantic] A\n" in children, children
    finally:
        openproject_instance.set_work_package_identifier("classic")
    assert (await client.get_work_package(a))["displayId"] == str(a)


async def test_older_servers_say_unavailable(openproject_target, op_tool):
    version = _version(openproject_target.core_version)
    if version is None:
        pytest.skip("server version unknown (live instance without a reported version)")
    if version[:2] >= compat.SEMANTIC_IDS:
        pytest.skip(f"OpenProject {openproject_target.core_version} takes them")
    with pytest.raises(ToolError, match=r"^Unavailable: ") as caught:
        await op_tool("get_work_package", work_package_id="PROJ-1")
    assert "Work package IDs like 'PROJ-42'" in str(caught.value)
    assert "17.4" in str(caught.value)
