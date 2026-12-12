"""get_version, update_version and delete_version against a real OpenProject
(#58), and the sharing create_version takes.

What the live checks of #571 found on 15-18, locked in on every supported
major: a rename keeps the version's ID and its work packages; null dates and
an empty description clear them; every sharing value is accepted from an
administrator, and a value the key's user may not set fails with the rule;
closing isn't refused while work packages are open; OpenProject refuses to
delete a version in use and deletes an unused one; a subproject sees a
version shared with descendants, and doesn't see one that isn't shared;
and a narrower sharing takes the version from a subproject's work package,
which update_version's answer lists.

Over MCP, so the SDK client validates each result against the tool's listed
output schema (ADR 0002).

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_versions.py -m integration -v
"""

import asyncio
import contextlib
import secrets
from typing import Any

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.tools.versions import SHARING_RULE

pytestmark = pytest.mark.integration

SHARINGS = ["none", "descendants", "hierarchy", "tree", "system"]


@pytest.fixture
def call(openproject_target, call_tool):
    """call(tool, client=None, **arguments) -> (text, structured content);
    an error result raises ToolError with its text."""

    async def run(name: str, client: Any = None, /, **arguments: Any):
        result = await call_tool(name, arguments, client or openproject_target.client)
        text = result.content[0].text
        if result.is_error:
            raise ToolError(text)
        return text, result.structured_content

    return run


@pytest.fixture
async def new_version(openproject_target, call):
    """new_version(name, **arguments) -> the created version's structured
    content; the versions are deleted afterwards (with their work packages
    deleted first by the test)."""
    created: list[int] = []

    async def create(name: str, **arguments: Any) -> dict[str, Any]:
        project_id = arguments.pop("project_id", openproject_target.project_id)
        _, version = await call(
            "create_version",
            project_id=project_id,
            name=f"[versions-it] {name} {secrets.token_hex(3)}",
            **arguments,
        )
        created.append(version["id"])
        return version

    yield create
    for version_id in created:
        with contextlib.suppress(Exception):
            await call("delete_version", version_id=version_id)


def _version_fields(updated: dict[str, Any]) -> dict[str, Any]:
    """update_version's answer without what only it reports (the work
    packages a narrower sharing unlinked): the fields get_version gives."""
    return {
        key: value
        for key, value in updated.items()
        if key not in ("unlinked_work_packages", "unlinked_checked")
    }


async def _work_package(call, target, subject: str, version_id: int) -> int:
    _, created = await call(
        "create_work_package",
        project_id=target.project_id,
        subject=f"[versions-it] {subject}",
        type_id=target.type_id,
        version_id=version_id,
    )
    return created["id"]


async def _in_version(call, version_id: int) -> set[int]:
    _, listed = await call(
        "list_work_packages", version_ids=[version_id], active_only=False
    )
    return {item["id"] for item in listed["items"]}


async def test_a_rename_keeps_the_id_and_the_work_packages(
    openproject_target, call, new_version
):
    version = await new_version("round 1")
    work = [
        await _work_package(call, openproject_target, f"rename {n}", version["id"])
        for n in (1, 2)
    ]
    try:
        assert await _in_version(call, version["id"]) == set(work)

        renamed = f"[versions-it] round 1, retargeted {secrets.token_hex(3)}"
        text, updated = await call(
            "update_version", version_id=version["id"], name=renamed
        )
        assert updated["id"] == version["id"]
        assert updated["name"] == renamed
        assert f"**Name**: {renamed}\n" in text, text

        # Read back: the same version, with the same work packages.
        _, read = await call("get_version", version_id=version["id"])
        assert read == _version_fields(updated)
        assert await _in_version(call, version["id"]) == set(work)
    finally:
        for wp_id in work:
            with contextlib.suppress(Exception):
                await call("delete_work_package", work_package_id=wp_id)


async def test_fields_are_set_then_cleared(call, new_version):
    version = await new_version("clear")
    _, updated = await call(
        "update_version",
        version_id=version["id"],
        description="Round **two**",
        start_date="2026-01-05",
        due_date="2026-02-27",
        status="locked",
    )
    assert (updated["description"], updated["start_date"], updated["due_date"]) == (
        "Round **two**",
        "2026-01-05",
        "2026-02-27",
    )
    assert updated["status"] == "locked"

    text, cleared = await call(
        "update_version",
        version_id=version["id"],
        clear=["start_date", "due_date", "description"],
    )
    assert (cleared["description"], cleared["start_date"], cleared["due_date"]) == (
        None,
        None,
        None,
    )
    assert cleared["status"] == "locked"  # left unchanged
    assert "Start Date" not in text and "End Date" not in text, text
    _, read = await call("get_version", version_id=version["id"])
    assert read == _version_fields(cleared)


async def test_every_sharing_value_is_stored(openproject_target, call, new_version):
    if openproject_target.source != "docker":
        pytest.skip("system sharing needs an administrator's key: the container's")
    version = await new_version("sharing", sharing="descendants")
    assert version["sharing"] == "descendants"
    for sharing in SHARINGS:
        text, updated = await call(
            "update_version", version_id=version["id"], sharing=sharing
        )
        assert updated["sharing"] == sharing
        assert f"**Sharing**: {sharing}\n" in text, text
        _, read = await call("get_version", version_id=version["id"])
        assert read["sharing"] == sharing


async def test_a_refused_sharing_names_the_rule(
    openproject_instance, openproject_target, call, new_version
):
    """A Project admin of the (top-level) scratch project may share with the
    tree, not with every project: OpenProject's 422 names no rule, the
    error does."""
    if openproject_instance is None:
        pytest.skip("needs the disposable container (creates a user)")
    from openproject_mcp.client import OpenProjectClient

    roles = {
        r["name"]: r["id"]
        for r in openproject_instance.request("GET", "/roles")["_embedded"]["elements"]
    }
    user = await asyncio.to_thread(openproject_instance.create_user_with_token)
    openproject_instance.request(
        "POST",
        "/memberships",
        {
            "_links": {
                "principal": {"href": f"/api/v3/users/{user['id']}"},
                "project": {
                    "href": f"/api/v3/projects/{openproject_target.project_id}"
                },
                "roles": [{"href": f"/api/v3/roles/{roles['Project admin']}"}],
            }
        },
    )
    version = await new_version("refused sharing")
    as_user = OpenProjectClient(openproject_instance.url, user["api_key"])
    try:
        _, shared = await call(
            "update_version", as_user, version_id=version["id"], sharing="tree"
        )
        assert shared["sharing"] == "tree"
        with pytest.raises(ToolError) as caught:
            await call(
                "update_version", as_user, version_id=version["id"], sharing="system"
            )
    finally:
        await as_user.aclose()
    text = str(caught.value)
    assert text.startswith(
        f"Invalid input: Failed to update version #{version['id']}: API Error 422: "
    ), text
    assert "attribute: sharing" in text, text
    assert text.endswith(SHARING_RULE), text
    _, read = await call("get_version", version_id=version["id"])
    assert read["sharing"] == "tree"


async def test_closing_is_not_refused_while_work_is_open(
    openproject_target, call, new_version
):
    version = await new_version("close")
    wp_id = await _work_package(call, openproject_target, "still open", version["id"])
    try:
        _, open_work = await call(
            "list_work_packages", version_ids=[version["id"]], active_only=True
        )
        assert [item["id"] for item in open_work["items"]] == [wp_id]

        _, locked = await call(
            "update_version", version_id=version["id"], status="locked"
        )
        assert locked["status"] == "locked"
        _, closed = await call(
            "update_version", version_id=version["id"], status="closed"
        )
        assert closed["status"] == "closed"
        # The work package keeps its version, still open.
        assert await _in_version(call, version["id"]) == {wp_id}
    finally:
        with contextlib.suppress(Exception):
            await call("delete_work_package", work_package_id=wp_id)


async def test_a_version_in_use_is_kept_and_an_unused_one_deleted(
    openproject_target, call, new_version
):
    version = await new_version("in use")
    wp_id = await _work_package(call, openproject_target, "uses it", version["id"])
    try:
        with pytest.raises(ToolError) as caught:
            await call("delete_version", version_id=version["id"])
        text = str(caught.value)
        assert text.startswith(
            f"Invalid input: Failed to delete version #{version['id']}: API Error 422: "
        ), text
        assert "attribute: base" in text, text
        _, kept = await call("get_version", version_id=version["id"])
        assert kept["id"] == version["id"]
    finally:
        with contextlib.suppress(Exception):
            await call("delete_work_package", work_package_id=wp_id)

    text, deleted = await call("delete_version", version_id=version["id"])
    assert deleted == {"id": version["id"]}
    assert text == f"✅ Version #{version['id']} has been permanently deleted."
    with pytest.raises(ToolError, match=r"^Not found: "):
        await call("get_version", version_id=version["id"])


async def test_a_subproject_sees_a_version_shared_with_descendants(
    openproject_instance, openproject_target, call, new_version
):
    identifier = f"mcp-ver-{secrets.token_hex(4)}"
    _, sub = await call(
        "create_project",
        name=identifier,
        identifier=identifier,
        parent_id=openproject_target.project_id,
    )
    try:
        unshared = await new_version("unshared")
        shared_on_create = await new_version("shared", sharing="descendants")

        async def listed() -> set[int]:
            _, versions = await call("list_versions", project_id=sub["id"])
            return {item["id"] for item in versions["items"]}

        seen = await listed()
        assert shared_on_create["id"] in seen
        assert unshared["id"] not in seen

        _, updated = await call(
            "update_version", version_id=unshared["id"], sharing="descendants"
        )
        assert updated["sharing"] == "descendants"
        assert unshared["id"] in await listed()

        await call("update_version", version_id=unshared["id"], sharing="none")
        assert unshared["id"] not in await listed()
    finally:
        with contextlib.suppress(Exception):
            await call("delete_project", project_id=sub["id"])
        if openproject_instance is not None:
            # Gone before the next test: deletions that overlap can archive
            # projects nobody deleted (#334).
            openproject_instance.wait_until_deleted(sub["id"])


async def test_a_narrower_sharing_reports_the_work_packages_it_unlinked(
    openproject_instance, openproject_target, call, new_version
):
    """descendants -> none takes the version from a subproject's work
    package (Versions::UpdateService#after_perform), not from one of the
    version's own project; the answer lists the first, and the work package
    has really lost it (#58)."""
    if openproject_instance is None:
        pytest.skip("needs the disposable container (reads the subproject's types)")
    identifier = f"mcp-ver-{secrets.token_hex(4)}"
    _, sub = await call(
        "create_project",
        name=identifier,
        identifier=identifier,
        parent_id=openproject_target.project_id,
    )
    work: list[int] = []
    try:
        version = await new_version("narrowed", sharing="descendants")
        own = await _work_package(call, openproject_target, "own", version["id"])
        work.append(own)
        _, in_sub = await call(
            "create_work_package",
            project_id=sub["id"],
            subject="[versions-it] in the subproject",
            type_id=openproject_instance.type_id(sub["id"]),
            version_id=version["id"],
        )
        work.append(in_sub["id"])
        assert await _in_version(call, version["id"]) == {own, in_sub["id"]}

        text, updated = await call(
            "update_version", version_id=version["id"], sharing="none"
        )
        assert updated["sharing"] == "none"
        assert updated["unlinked_checked"] is True
        assert updated["unlinked_work_packages"] == [
            {
                "work_package": {
                    "id": in_sub["id"],
                    "name": "[versions-it] in the subproject",
                },
                "project": {"id": sub["id"], "name": sub["name"]},
            }
        ]
        assert "⚠️ OpenProject removed this version from 1 work package" in text, text
        assert f"  - #{in_sub['id']} [versions-it] in the subproject" in text, text
        # Read back: OpenProject really took it from the subproject's one.
        assert await _in_version(call, version["id"]) == {own}

        # A narrowing that takes it from none says nothing.
        await call("update_version", version_id=version["id"], sharing="descendants")
        text, updated = await call(
            "update_version", version_id=version["id"], sharing="none"
        )
        assert updated["unlinked_work_packages"] == []
        assert "removed this version" not in text, text
    finally:
        for wp_id in work:
            with contextlib.suppress(Exception):
                await call("delete_work_package", work_package_id=wp_id)
        with contextlib.suppress(Exception):
            await call("delete_project", project_id=sub["id"])
        openproject_instance.wait_until_deleted(sub["id"])
