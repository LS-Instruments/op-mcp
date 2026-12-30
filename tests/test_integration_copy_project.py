"""copy_project against a real OpenProject (#61).

What the live checks of #571 found on 15-18, locked in on every supported
major: the copy waits for OpenProject's background job and reads the new
project back, under the parent asked for and with the identifier asked
for; the parts the copy form offers depend on the major (phases from 16,
sprints and backlog buckets from 17), and each is counted; a copy of every
part brings the template's work packages along, one of none brings none;
a copy without a parent keeps the template's; and a part the server doesn't
offer is refused before anything is copied.

Over MCP, so the SDK client validates each result against the tool's listed
output schema (ADR 0002).

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_copy_project.py -m integration -v
"""

import contextlib
import json
import re
import secrets
from typing import Any

import openproject_container as oc
import pytest
from fastmcp.exceptions import ToolError

pytestmark = pytest.mark.integration

COMMON = {
    "members",
    "versions",
    "categories",
    "work_packages",
    "work_package_attachments",
    "work_package_shares",
    "wiki",
    "wiki_page_attachments",
    "forums",
    "queries",
    "boards",
    "overview",
    "storages",
    "storage_project_folders",
    "file_links",
}


@pytest.fixture
def call(openproject_target, call_tool):
    """call(tool, **arguments) -> (text, structured content); an error
    result raises ToolError with its text."""

    async def run(name: str, /, **arguments: Any):
        result = await call_tool(name, arguments, openproject_target.client)
        text = result.content[0].text
        if result.is_error:
            raise ToolError(text)
        return text, result.structured_content

    return run


@pytest.fixture
def template(openproject_instance):
    """A template project holding two work packages, and a project to put
    the copies under: (template ID, parent ID). The harness deletes both at
    the end of the session."""
    if openproject_instance is None:
        pytest.skip("needs OPENPROJECT_DOCKER=1: it creates projects")
    project = openproject_instance.create_scratch_project("mcp-copy-template")
    type_id = openproject_instance.type_id(project["id"])
    for subject in ("Specify", "Build"):
        openproject_instance.request(
            "POST",
            "/work_packages",
            {
                "subject": subject,
                "_links": {
                    "project": {"href": f"/api/v3/projects/{project['id']}"},
                    "type": {"href": f"/api/v3/types/{type_id}"},
                },
            },
        )
    parent = openproject_instance.create_scratch_project("mcp-copy-parent")
    return project["id"], parent["id"]


@pytest.fixture
def copies(openproject_instance):
    """The IDs of the copies a test made, deleted afterwards one at a time
    (#334)."""
    made: list[int] = []
    yield made
    for project_id in made:
        with contextlib.suppress(Exception):
            openproject_instance.delete_project(project_id)


def _major(openproject_target) -> int | None:
    match = re.match(r"(\d+)\.", openproject_target.core_version or "")
    return int(match.group(1)) if match else None


async def _work_packages(openproject_target, project_id: int) -> list[str]:
    result = await openproject_target.client.get_work_packages(
        project_id, json.dumps([{"status": {"operator": "*", "values": []}}])
    )
    return sorted(
        wp["subject"] for wp in (result.get("_embedded") or {}).get("elements", [])
    )


async def test_a_copy_under_a_parent(openproject_target, template, copies, call):
    template_id, parent_id = template
    identifier = f"mcp-copy-{secrets.token_hex(4)}"
    text, copied = await call(
        "copy_project",
        template_id=template_id,
        name=f"Copy {identifier}",
        identifier=identifier,
        parent_id=parent_id,
    )
    if copied["project"] is not None:
        copies.append(copied["project"]["id"])
    assert copied["finished"] is True, text
    assert copied["job_status"] == "success"
    project = copied["project"]
    assert project["identifier"] == identifier
    assert project["name"] == f"Copy {identifier}"
    assert project["parent"]["id"] == parent_id
    assert copied["notices"] == []

    parts = {part["part"]: part for part in copied["parts"]}
    assert all(part["copied"] for part in parts.values())
    assert parts["work_packages"]["in_template"] == 2
    expected = {
        15: COMMON,
        16: COMMON | {"phases"},
        17: COMMON | {"phases", "sprints", "backlog_buckets"},
        18: COMMON | {"phases", "sprints", "backlog_buckets"},
    }.get(_major(openproject_target))
    if expected is not None:
        assert set(parts) == expected

    # Read back on its own: under the parent, with the template's work.
    fetched = await openproject_target.client.get_project(project["id"])
    assert fetched["_links"]["parent"]["href"].rstrip("/").endswith(f"/{parent_id}")
    assert await _work_packages(openproject_target, project["id"]) == [
        "Build",
        "Specify",
    ]


async def test_a_copy_keeps_the_template_s_parent(
    openproject_instance, template, copies, call
):
    """Without parent_id, OpenProject keeps the template's parent, here for
    an admin key, which may create subprojects anywhere (#61)."""
    _, parent_id = template
    child = f"mcp-copy-child-{secrets.token_hex(4)}"
    inner = openproject_instance.request(
        "POST",
        "/projects",
        {
            "name": child,
            "identifier": child,
            "_links": {"parent": {"href": f"/api/v3/projects/{parent_id}"}},
        },
    )
    copies.append(inner["id"])
    identifier = f"mcp-kept-{secrets.token_hex(4)}"
    _, copied = await call(
        "copy_project",
        template_id=inner["id"],
        name=identifier,
        identifier=identifier,
        copy=[],
    )
    if copied["project"] is not None:
        copies.insert(0, copied["project"]["id"])
    assert copied["finished"] is True
    assert copied["project"]["parent"]["id"] == parent_id
    assert "parent_inherited" in [n["code"] for n in copied["notices"]]


async def test_a_copy_of_no_part(openproject_target, template, copies, call):
    template_id, parent_id = template
    identifier = f"mcp-bare-{secrets.token_hex(4)}"
    _, copied = await call(
        "copy_project",
        template_id=template_id,
        name=identifier,
        identifier=identifier,
        parent_id=parent_id,
        copy=[],
    )
    if copied["project"] is not None:
        copies.append(copied["project"]["id"])
    assert copied["finished"] is True
    assert not any(part["copied"] for part in copied["parts"])
    assert await _work_packages(openproject_target, copied["project"]["id"]) == []


async def test_a_part_the_server_doesnt_offer(template, call):
    template_id, _ = template
    identifier = f"mcp-none-{secrets.token_hex(4)}"
    with pytest.raises(ToolError) as caught:
        await call(
            "copy_project",
            template_id=template_id,
            name=identifier,
            identifier=identifier,
            copy=["work_packages", "nonsense"],
        )
    assert str(caught.value).startswith(
        f"Invalid input: Failed to copy project #{template_id}: unknown part(s) "
        "to copy: nonsense; this OpenProject can copy: "
    )
    # Nothing was copied.
    _, found = await call("list_projects", name_contains=identifier)
    assert found["items"] == []


async def test_a_taken_identifier(openproject_target, template, call):
    """Refused at once (422), with no job (#571)."""
    template_id, parent_id = template
    taken = (await openproject_target.client.get_project(parent_id))["identifier"]
    with pytest.raises(ToolError) as caught:
        await call(
            "copy_project",
            template_id=template_id,
            name="Taken",
            identifier=taken,
            parent_id=parent_id,
        )
    assert str(caught.value).startswith(
        f"Invalid input: Failed to copy project #{template_id}: "
    )
    assert "Copy projects" not in str(caught.value)


async def test_a_category_with_an_assignee_needs_the_members(
    openproject_target, openproject_instance, template, copies, call
):
    """Without the members, a category whose default assignee isn't a member
    of the copy isn't copied, and its work package has no category there. The
    warning says so on every major; OpenProject itself, only from 17. Work
    assigned to such a person (by the category, or by hand) isn't copied on
    15 and 16, which report it, and comes out unassigned from 17 on (#626).
    The key here is an administrator's, so nobody becomes a member."""
    template_id, _ = template
    user = openproject_instance.create_user_with_token(token=False)
    role = next(
        r["id"]
        for r in openproject_instance.request("GET", "/roles?pageSize=100")[
            "_embedded"
        ]["elements"]
        if r["name"] == "Member"
    )
    openproject_instance.request(
        "POST",
        "/memberships",
        {
            "_links": {
                "project": {"href": f"/api/v3/projects/{template_id}"},
                "principal": {"href": f"/api/v3/users/{user['id']}"},
                "roles": [{"href": f"/api/v3/roles/{role}"}],
            }
        },
    )
    made = openproject_instance.create_categories(template_id, "Assigned", "Plain")
    ruby = (
        f"Category.find({made['Assigned']}).update!(assigned_to_id: {user['id']}); "
        'puts "ASSIGNED"'
    )
    assert "ASSIGNED" in oc.rails_runner(openproject_instance.container, ruby).stdout
    category = {"href": f"/api/v3/categories/{made['Assigned']}"}
    person = {"href": f"/api/v3/users/{user['id']}"}
    type_id = openproject_instance.type_id(template_id)
    # A category gives new work its default assignee: "Filed" is freed of it.
    for subject, links in (
        ("Filed", {"category": category}),
        ("Assigned work", {"assignee": person}),
        ("Accounted work", {"responsible": person}),
    ):
        wp = openproject_instance.request(
            "POST",
            "/work_packages",
            {
                "subject": subject,
                "_links": {
                    "project": {"href": f"/api/v3/projects/{template_id}"},
                    "type": {"href": f"/api/v3/types/{type_id}"},
                    **links,
                },
            },
        )
        if subject == "Filed":
            openproject_instance.request(
                "PATCH",
                f"/work_packages/{wp['id']}",
                {
                    "lockVersion": wp["lockVersion"],
                    "_links": {"assignee": {"href": None}},
                },
            )
    major = _major(openproject_target)
    assert major is not None

    for members, expected in ((False, ["Plain"]), (True, ["Assigned", "Plain"])):
        identifier = f"mcp-copy-{secrets.token_hex(4)}"
        text, copied = await call(
            "copy_project",
            template_id=template_id,
            name=f"Copy {identifier}",
            identifier=identifier,
            copy=["categories", "work_packages", *(["members"] if members else [])],
        )
        assert copied["finished"] is True, text
        copies.append(copied["project"]["id"])
        listed = openproject_instance.request(
            "GET", f"/projects/{copied['project']['id']}/categories"
        )["_embedded"]["elements"]
        assert sorted(c["name"] for c in listed) == expected, text
        assert ("A category whose default assignee" in text) is not members, text
        work = {
            wp["subject"]: wp["_links"]
            for wp in openproject_instance.request(
                "GET", f"/projects/{copied['project']['id']}/work_packages"
            )["_embedded"]["elements"]
        }
        assert work["Filed"]["category"].get("title") == (
            "Assigned" if members else None
        )
        errors = "\n".join(copied["errors"])
        assert ("Category 'Assigned'" in errors) is (not members and major >= 17), text
        for subject, link in (
            ("Assigned work", "assignee"),
            ("Accounted work", "responsible"),
        ):
            dropped = not members and major < 17
            assert (subject not in work) is dropped, text
            assert (subject in errors) is dropped, text
            if not dropped:
                assert (work[subject][link].get("href") is None) is not members, text
