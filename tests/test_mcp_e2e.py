"""End-to-end through the MCP protocol (issue #47).

An in-memory MCP client talks to the real FastMCP server; behind it, the
OpenProject client is a fake that serves recorded OpenProject 17 responses
(tests/contract/fixtures/17). This covers argument parsing, the tool, the
client methods it calls, formatting and the MCP result, together.
"""

import json
from pathlib import Path

import pytest

import openproject_mcp.server as server
from openproject_mcp.client import OpenProjectAPIError, normalize_collection
from openproject_mcp.tools import AREAS

FIXTURES = Path(__file__).resolve().parent / "contract" / "fixtures" / "17"

# No membership response is recorded yet; this one has the HAL shape OpenProject
# returns (the tool reads only _links).
MEMBERSHIPS = [
    {
        "_type": "Membership",
        "id": 31,
        "_links": {
            "self": {"href": "/api/v3/memberships/31"},
            "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
            "principal": {"href": "/api/v3/users/3", "title": "Ada Lovelace"},
            "roles": [{"href": "/api/v3/roles/4", "title": "Member"}],
        },
    },
    {
        "_type": "Membership",
        "id": 32,
        "_links": {
            "self": {"href": "/api/v3/memberships/32"},
            "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
            "principal": {"href": "/api/v3/groups/9", "title": "Optics team"},
            "roles": [{"href": "/api/v3/roles/5", "title": "Reader"}],
        },
    },
]


def _body(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))["body"]


class _RecordedOpenProject:
    """Answers the client calls the tested tools make, from recorded responses."""

    def __init__(self):
        self.wp = _body("work_package")
        self.calls = []

    async def aclose(self):
        pass

    async def get_work_package(self, work_package_id):
        self.calls.append(("get_work_package", work_package_id))
        if work_package_id != self.wp["id"]:
            error = _body("error_404_not_found")
            raise OpenProjectAPIError(
                404, f"API Error 404: {error['message']} [NotFound]"
            )
        return self.wp

    async def get_all_projects(self, filters=None):
        self.calls.append(("get_all_projects", filters))
        collection = normalize_collection(_body("projects_collection"))
        return {**collection, "count": len(collection["_embedded"]["elements"])}

    async def get_statuses(self):
        return normalize_collection(_body("statuses_collection"))

    async def get_memberships(self, project_id=None, user_id=None):
        self.calls.append(("get_memberships", project_id, user_id))
        return {
            "total": len(MEMBERSHIPS),
            "count": len(MEMBERSHIPS),
            "_embedded": {"elements": MEMBERSHIPS},
        }

    async def create_membership(self, data):
        self.calls.append(("create_membership", data))
        # The membership OpenProject created, as it answers a create.
        return {
            "_type": "Membership",
            "id": 40,
            "createdAt": "2026-12-01T14:02:11.250Z",
            "updatedAt": "2026-12-01T14:02:11.253Z",
            "_links": {
                "principal": {"href": "/api/v3/groups/9", "title": "Optics team"},
                "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
                "roles": [{"href": "/api/v3/roles/4", "title": "Member"}],
            },
            "_embedded": {
                "principal": {"_type": "Group", "id": 9, "name": "Optics team"},
                "project": {"_type": "Project", "id": 98, "name": "CS Tasks"},
                "roles": [{"_type": "Role", "id": 4, "name": "Member"}],
            },
        }


@pytest.fixture
def recorded():
    return _RecordedOpenProject()


@pytest.fixture
def call(call_tool, recorded):
    """Call a tool with ``recorded`` as the server's OpenProject client; the
    text of its result, which must not be an error."""

    async def call(name, arguments):
        result = await call_tool(name, arguments, recorded)
        assert not result.is_error, result.content
        return result.content[0].text

    return call


@pytest.fixture
def tools_reference():
    """docs/tools.md, read outside the event loop (ruff ASYNC240)."""
    return (Path(__file__).resolve().parent.parent / "docs" / "tools.md").read_text(
        encoding="utf-8"
    )


async def test_tool_list_matches_the_reference(mcp_session, tools_reference):
    async with mcp_session() as client:
        tools = await client.list_tools()
    reference = tools_reference
    assert f"**{len(tools)} tools**" in reference
    assert all(f"### `{t.name}`" in reference for t in tools)


async def test_get_work_package_over_mcp(call, recorded):
    wp = recorded.wp
    text = await call("get_work_package", {"work_package_id": wp["id"]})
    assert f"Work Package #{wp['id']}" in text
    assert wp["subject"] in text
    assert "**Assignee**: Unassigned" in text
    assert recorded.calls == [("get_work_package", wp["id"])]


async def test_missing_work_package_is_a_readable_error_over_mcp(mcp_session, recorded):
    async with mcp_session(recorded) as client:
        result = await client.call_tool(
            "get_work_package", {"work_package_id": 99999999}, raise_on_error=False
        )
    assert result.is_error
    text = result.content[0].text
    assert text.startswith("Not found: ")
    assert "Failed to get work package #99999999" in text
    assert "cannot be found" in text


async def test_list_projects_over_mcp(call, recorded):
    text = await call("list_projects", {"active_only": False})
    for project in _body("projects_collection")["_embedded"]["elements"]:
        assert f"identifier: {project['identifier']}" in text


async def test_list_statuses_over_mcp(call, recorded):
    text = await call("list_statuses", {})
    for status in _body("statuses_collection")["_embedded"]["elements"]:
        assert status["name"] in text


async def test_list_memberships_over_mcp(call, recorded):
    text = await call("list_memberships", {"project_id": 98})
    assert recorded.calls == [("get_memberships", 98, None)]
    assert "- **Ada Lovelace** (member ID: 3, kind: user), membership ID: 31" in text
    assert "- **Optics team** (member ID: 9, kind: group), membership ID: 32" in text
    assert text.count("Project: CS Tasks (ID: 98)") == 2
    assert "Roles: Member" in text


async def test_list_memberships_by_user_over_mcp(call, recorded):
    await call("list_memberships", {"user_id": 3})
    assert recorded.calls == [("get_memberships", None, 3)]


async def test_old_membership_list_tools_are_gone(mcp_session):
    async with mcp_session() as client:
        names = {t.name for t in await client.list_tools()}
    assert "list_memberships" in names
    assert not names & {"list_project_members", "list_user_projects"}


async def test_create_membership_schema_over_mcp(mcp_session):
    async with mcp_session() as client:
        tool = {t.name: t for t in await client.list_tools()}["create_membership"]
    schema = tool.input_schema
    assert "role_ids" in schema["required"]
    assert "role_id" not in schema["properties"]
    assert schema["properties"]["role_ids"]["minItems"] == 1
    assert schema["properties"]["role_ids"]["items"]["exclusiveMinimum"] == 0


async def test_create_membership_over_mcp(call, recorded):
    text = await call(
        "create_membership", {"project_id": 98, "group_id": 9, "role_ids": [4]}
    )
    assert "**ID**: #40" in text
    assert recorded.calls == [
        ("create_membership", {"project_id": 98, "group_id": 9, "role_ids": [4]})
    ]


async def test_create_membership_with_empty_roles_is_rejected_over_mcp(
    mcp_session, recorded
):
    async with mcp_session(recorded) as client:
        result = await client.call_tool(
            "create_membership",
            {"project_id": 98, "user_id": 3, "role_ids": []},
            raise_on_error=False,
        )
    assert result.is_error
    assert "role_ids" in result.content[0].text
    assert recorded.calls == []


async def test_tools_are_listed_in_module_order(mcp_session):
    """Clients see the tools grouped by area, in AREAS order (#46)."""
    module_of = {
        tool.name: tool.fn.__module__.rsplit(".", 1)[-1]
        for tool in await server.mcp.list_tools()
    }
    async with mcp_session() as client:
        listed = [t.name for t in await client.list_tools()]
    order = [module_of[listed[0]]]
    for name in listed[1:]:
        if module_of[name] != order[-1]:
            order.append(module_of[name])
    assert order == [area.name for area in AREAS]
    assert listed[0] == "test_connection"
