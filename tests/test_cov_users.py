"""Unit tests for the user and role tools (openproject_mcp/tools/users.py) and the users
gateway (openproject_mcp/api/users.py). Network-free: the tools are called over MCP with
a fake client (tool_text), the gateway is tested over aiohttp faked with aioresponses."""

import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from aioresponses import aioresponses
from fastmcp.exceptions import ToolError
from fixtures.hal import USERS, collection

from openproject_mcp.client import (
    AuthError,
    OpenProjectAPIError,
    OpenProjectClient,
    TransportError,
    UnreadableAnswer,
)
from openproject_mcp.results.connection import CurrentUser
from openproject_mcp.results.users import UserItem
from openproject_mcp.server import mcp
from openproject_mcp.services import users as user_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tools import users
from openproject_mcp.utils import formatting

BASE = "https://op.test"
API = f"{BASE}/api/v3"
CONTRACT = Path(__file__).parent / "contract" / "fixtures"
# The supported majors with recorded fixtures (tests/contract/test_contract.py
# checks they are the supported range).
MAJORS = sorted((d.name for d in CONTRACT.iterdir() if d.is_dir()), key=int)


def contract_body(major, name):
    return json.loads((CONTRACT / major / f"{name}.json").read_text())["body"]


# A role as OpenProject 15-18 send it: no permissions (#352; the recorded
# tests/contract/fixtures/<major>/role.json).
ROLE = {
    "_links": {"self": {"href": "/api/v3/roles/3", "title": "Member"}},
    "_type": "Role",
    "id": 3,
    "name": "Member",
}


# The filtered roles requests list_roles and get_role make (#196), by kind.
ROLE_FILTERS = {
    encode(user_queries.project_role_filters()): "project",
    encode(user_queries.global_role_filters()): "global",
    encode(user_queries.builtin_role_filters()): "builtin",
}

# Roles a fresh OpenProject 17 seeds, and the IDs each filter returns for them.
SEEDED_ROLES = collection(
    [
        {"id": 1, "name": "Non member"},
        {"id": 2, "name": "Anonymous"},
        {"id": 3, "name": "Member"},
        {"id": 6, "name": "Work package editor"},
        {"id": 11, "name": "Staff and projects manager"},
        {"id": 12, "name": "Standard global role"},
    ]
)
SEEDED_KINDS = {"project": [3], "global": [11, 12], "builtin": [1, 2]}


class FakeClient:
    def __init__(self, response=None, error=None, role_kinds=None, role_error=None):
        self.response = response
        self.error = error
        self.role_kinds = role_kinds or {}
        self.role_error = role_error
        self.calls = []

    async def _answer(self, *call):
        self.calls.append(call)
        if self.error:
            raise self.error
        return self.response

    async def get_users(self, filters=None):
        return await self._answer("get_users", filters)

    async def get_user(self, user_id):
        return await self._answer("get_user", user_id)

    async def get_roles(self, filters=None):
        if filters is None:
            return await self._answer("get_roles")
        kind = ROLE_FILTERS[filters]
        self.calls.append(("get_roles", kind))
        if self.role_error:
            raise self.role_error
        return collection([{"id": i} for i in self.role_kinds.get(kind, [])])

    async def get_role(self, role_id):
        return await self._answer("get_role", role_id)


# --- list_users --------------------------------------------------------------------


async def test_list_users_status_is_an_enum_of_user_statuses():
    """Only the statuses OpenProject's users filter knows are accepted (#148)."""
    schema = (await mcp.get_tool("list_users")).parameters["properties"]["status"]
    (option,) = [o for o in schema["anyOf"] if o.get("type") != "null"]
    assert option["enum"] == ["active", "registered", "locked", "invited"]
    assert schema["default"] is None


@pytest.mark.parametrize(
    "kwargs,filters",
    [
        ({}, None),
        ({"name": "ada"}, [{"name": {"operator": "~", "values": ["ada"]}}]),
        ({"status": "locked"}, [{"status": {"operator": "=", "values": ["locked"]}}]),
        (
            {"name": "a", "status": "active"},
            [
                {"name": {"operator": "~", "values": ["a"]}},
                {"status": {"operator": "=", "values": ["active"]}},
            ],
        ),
    ],
)
async def test_list_users_filters(kwargs, filters, tool_text):
    fake = FakeClient(response=collection(USERS))

    text = await tool_text("list_users", fake, **kwargs)

    ((_, sent),) = fake.calls
    assert (json.loads(sent) if sent else None) == filters
    assert text.startswith("✅ **Found 2 user(s):**")
    assert "- **Ada Lovelace** (ID: 3)" in text
    assert "Email: alan@example.test" in text
    assert text.count("✓ Administrator") == 1


@pytest.mark.parametrize("response", [{}, collection([])])
async def test_list_users_empty(response, tool_text):
    fake = FakeClient(response=response)
    assert await tool_text("list_users", fake, name="nobody") == "No users found."


async def test_list_users_warns_when_truncated(tool_text):
    fake = FakeClient(response=collection(USERS, total=39))
    text = await tool_text("list_users", fake)
    assert "⚠️ Showing 2 of 39 users" in text
    assert "Narrow the list with the status or name filters." in text


# --- get_user ----------------------------------------------------------------------


@pytest.mark.parametrize("major", MAJORS)
async def test_get_user_from_real_response(major, tool_text):
    body = contract_body(major, "users_me")
    fake = FakeClient(response=body)

    text = await tool_text("get_user", fake, user_id=body["id"])

    assert fake.calls == [("get_user", body["id"])]
    assert text.startswith(f"✅ **User #{body['id']}**")
    assert f"**Name**: {body['name']}" in text
    assert f"**Status**: {body['status']}" in text
    assert f"**Admin**: {'Yes' if body['admin'] else 'No'}" in text
    assert f"**Created**: {body['createdAt']}" in text
    assert f"**Updated**: {body['updatedAt']}" in text


async def test_get_user_minimal(tool_text):
    fake = FakeClient(response={"id": 4, "name": "Alan Turing"})
    text = await tool_text("get_user", fake, user_id=4)
    assert "**Email**: N/A" in text
    assert "**Admin**: No" in text
    assert "**Created**" not in text and "**Updated**" not in text


# --- roles -------------------------------------------------------------------------


async def test_list_roles(tool_text):
    fake = FakeClient(
        response=collection(
            [{"id": 3, "name": "Project admin"}, {"id": 4, "name": "Reader"}]
        ),
        role_kinds={"project": [3, 4]},
    )
    text = await tool_text("list_roles", fake)
    assert fake.calls == [
        ("get_roles",),
        ("get_roles", "project"),
        ("get_roles", "global"),
        ("get_roles", "builtin"),
    ]
    assert text.startswith("✅ **Available Roles:**")
    assert "- **Project admin** (ID: 3)\n" in text
    assert "- **Reader** (ID: 4)\n" in text
    assert "**Other roles**" not in text


async def test_list_roles_lists_project_roles_first_and_marks_the_others(tool_text):
    """Built-in and global roles can't be given in a project; say so (#196)."""
    fake = FakeClient(response=SEEDED_ROLES, role_kinds=SEEDED_KINDS)
    text = await tool_text("list_roles", fake)
    project, _, others = text.partition("**Other roles**")
    assert "**Project roles** (for role_ids in create_membership" in project
    assert "- **Member** (ID: 3)\n" in project
    assert "Non member" not in project and "global role" not in project
    assert others.startswith(" (can't be given in a project membership):\n")
    assert others.splitlines()[1:] == [
        "- **Non member** (ID: 1) (built-in: can't be given in a project)",
        "- **Anonymous** (ID: 2) (built-in: can't be given in a project)",
        "- **Work package editor** (ID: 6) "
        "(not a project role: can't be given in a project)",
        "- **Staff and projects manager** (ID: 11) "
        "(global role: not for project memberships)",
        "- **Standard global role** (ID: 12) "
        "(global role: not for project memberships)",
    ]


async def test_list_roles_without_visible_project_roles(tool_text):
    fake = FakeClient(response=SEEDED_ROLES, role_kinds={"builtin": [1, 2]})
    text = await tool_text("list_roles", fake)
    assert "update_membership):\n- none visible to this API key\n" in text
    assert "- **Member** (ID: 3) (not a project role" in text


@pytest.mark.parametrize(
    "error",
    [OpenProjectAPIError(400, "Filter unknown"), TransportError("timed out")],
)
async def test_list_roles_unmarked_when_the_filters_fail(error, tool_text):
    """A server that rejects the roles filters still gets its roles listed."""
    fake = FakeClient(response=SEEDED_ROLES, role_error=error)
    text = await tool_text("list_roles", fake)
    assert "Couldn't find out which of these are project roles" in text
    assert "**Project roles**" not in text and "**Other roles**" not in text
    assert "- **Non member** (ID: 1)\n" in text
    assert "- **Member** (ID: 3)\n" in text


async def test_list_roles_empty(tool_text):
    fake = FakeClient(response=collection([]))
    assert await tool_text("list_roles", fake) == "No roles found."


async def test_get_role_shows_name_and_kind(tool_text):
    fake = FakeClient(response=ROLE, role_kinds={"project": [3]})
    text = await tool_text("get_role", fake, role_id=3)
    assert fake.calls == [
        ("get_role", 3),
        ("get_roles", "project"),
        ("get_roles", "global"),
        ("get_roles", "builtin"),
    ]
    assert text == (
        "✅ **Role #3**\n\n"
        "**Name**: Member\n"
        "**Kind**: project role: use it in create_membership and update_membership\n"
    )


async def test_get_role_ignores_embedded_permissions(tool_text):
    """Guards #352 against the permissions block coming back: get_role shows
    name and kind only. This role is not a realistic response: OpenProject
    15-18 embed no permissions in a role."""
    role = {**ROLE, "_embedded": {"permissions": [{"name": "view_work_packages"}]}}
    fake = FakeClient(response=role, role_kinds={"project": [3]})
    text = await tool_text("get_role", fake, role_id=3)
    assert text == (
        "✅ **Role #3**\n\n"
        "**Name**: Member\n"
        "**Kind**: project role: use it in create_membership and update_membership\n"
    )


async def test_get_role_promises_no_permissions():
    """OpenProject 15-18 send no permissions for a role, so get_role's
    description doesn't offer them (#352)."""
    tool = await mcp.get_tool("get_role")
    assert "permission" not in (tool.description or "").lower()
    assert "permission" not in (users.get_role.__doc__ or "").lower()


@pytest.mark.parametrize(
    "role_id,kind",
    [
        (1, "built-in: can't be given in a project"),
        (6, "not a project role: can't be given in a project"),
        (12, "global role: not for project memberships"),
    ],
)
async def test_get_role_says_why_a_project_cant_use_it(role_id, kind, tool_text):
    fake = FakeClient(response={"id": role_id, "name": "x"}, role_kinds=SEEDED_KINDS)
    text = await tool_text("get_role", fake, role_id=role_id)
    assert f"**Kind**: {kind}\n" in text


async def test_get_role_without_kind_when_the_filters_fail(tool_text):
    fake = FakeClient(
        response={"id": 1, "name": "Non member"},
        role_error=OpenProjectAPIError(400, "Filter unknown"),
    )
    text = await tool_text("get_role", fake, role_id=1)
    assert "**Name**: Non member" in text
    assert "**Kind**" not in text


# --- the result models (ADR 0002, #277) ---------------------------------------------
#
# Before they returned result models, the tools wrote their text with
# utils.formatting's users and roles formatters. The renderers write the
# same text, byte for byte, for every answer these tests give (and for every
# recorded one: tests/contract/test_contract.py).

# Another user as a member's API key sees them: the ID and the name.
MEMBER_VIEW = {"_type": "User", "id": 9, "name": "Grace\nHopper"}
# A user as they see themselves: no admin flag (OpenProject tells admins only).
OWN_VIEW = {
    "_type": "User",
    "id": 5,
    "name": "Katherine Johnson",
    "login": "katherine",
    "email": "katherine@example.test",
    "status": "active",
    "createdAt": "2026-03-02T08:15:30.250Z",
    "updatedAt": "2026-11-20T16:45:10.500Z",
}
USER_LISTS = {
    "an admin's": collection(USERS),
    "a member's": collection([MEMBER_VIEW, OWN_VIEW]),
    "cut": collection(USERS, total=39),
    "empty": collection([]),
    "no elements": {},
}


@pytest.mark.parametrize("response", USER_LISTS.values(), ids=USER_LISTS)
async def test_the_user_list_text_is_todays(tool_text, response):
    text = await tool_text("list_users", FakeClient(response=response))
    assert text == formatting.format_user_list(response)


@pytest.mark.parametrize(
    "user",
    [*USERS, MEMBER_VIEW, OWN_VIEW, contract_body(MAJORS[-1], "users_me_system")],
    ids=["admin", "not admin", "member's view", "own view", "System user"],
)
async def test_the_user_text_is_todays(tool_text, user):
    text = await tool_text("get_user", FakeClient(response=user), user_id=user["id"])
    assert text == formatting.format_user_detail(user)


ROLE_KINDS = {
    "seeded": (SEEDED_ROLES, SEEDED_KINDS),
    "no project role": (SEEDED_ROLES, {"builtin": [1, 2]}),
    "every one a project role": (SEEDED_ROLES, {"project": [1, 2, 3, 6, 11, 12]}),
    "a line break": (
        collection([{"id": 3, "name": "Member\nof staff"}, {"id": 4, "name": "x"}]),
        {"project": [3]},
    ),
}


def _kinds(role_kinds):
    """The kinds by ID that ``FakeClient``'s filters give for ``role_kinds``,
    as utils.formatting's formatters take them."""
    kinds = {}
    for kind in ("builtin", "global", "project"):
        kinds.update(dict.fromkeys(role_kinds.get(kind, []), kind))
    return kinds


@pytest.mark.parametrize("roles, role_kinds", ROLE_KINDS.values(), ids=ROLE_KINDS)
async def test_the_role_list_text_is_todays(tool_text, roles, role_kinds):
    text = await tool_text(
        "list_roles", FakeClient(response=roles, role_kinds=role_kinds)
    )
    elements = roles["_embedded"]["elements"]
    assert text == formatting.format_role_list(elements, _kinds(role_kinds))
    failed = FakeClient(response=roles, role_error=TransportError("timed out"))
    text = await tool_text("list_roles", failed)
    assert text == formatting.format_role_list(elements, None)


async def test_the_empty_role_list_text_is_todays(tool_text):
    text = await tool_text("list_roles", FakeClient(response=collection([])))
    assert text == formatting.format_role_list([], None)


@pytest.mark.parametrize("role_id", [1, 3, 6, 12])
async def test_the_role_text_is_todays(tool_text, role_id):
    role = {"_type": "Role", "id": role_id, "name": "Some role"}
    fake = FakeClient(response=role, role_kinds=SEEDED_KINDS)
    text = await tool_text("get_role", fake, role_id=role_id)
    assert text == formatting.format_role_detail(role, _kinds(SEEDED_KINDS))
    failed = FakeClient(response=role, role_error=OpenProjectAPIError(400, "no"))
    text = await tool_text("get_role", failed, role_id=role_id)
    assert text == formatting.format_role_detail(role, None)


def test_a_user_has_the_fields_of_the_current_user():
    """A user has check_permissions' field names, so a client reads the API
    key's own user and any other the same way (#277, Q8 (a))."""
    assert list(UserItem.model_fields) == [
        name for name in CurrentUser.model_fields if name != "notices"
    ]


async def test_a_list_publishes_its_users(call_tool):
    fake = FakeClient(response=collection([USERS[0], MEMBER_VIEW]))
    result = await call_tool("list_users", {}, fake)
    assert result.structured_content == {
        "items": [
            {
                "id": 3,
                "name": "Ada Lovelace",
                "email": "ada@example.test",
                "login": "ada",
                "status": "active",
                "admin": True,
            },
            {
                "id": 9,
                "name": "Grace\nHopper",
                "email": None,
                "login": None,
                "status": None,
                "admin": None,
            },
        ],
        "page": {
            "offset": 0,
            "count": 2,
            "total": 2,
            "total_exact": True,
            "next_offset": None,
            "truncated": False,
        },
        "notices": [],
    }


async def test_a_cut_list_says_so(call_tool):
    result = await call_tool(
        "list_users", {}, FakeClient(response=collection(USERS, total=39))
    )
    page = result.structured_content["page"]
    assert (page["count"], page["total"], page["truncated"]) == (2, 39, True)


async def test_get_user_publishes_the_user(call_tool):
    result = await call_tool("get_user", {"user_id": 5}, FakeClient(response=OWN_VIEW))
    assert result.structured_content == {
        "id": 5,
        "name": "Katherine Johnson",
        "email": "katherine@example.test",
        "login": "katherine",
        "status": "active",
        "admin": None,
        "created_at": "2026-03-02T08:15:30.250000Z",
        "updated_at": "2026-11-20T16:45:10.500000Z",
    }


async def test_list_roles_publishes_project_roles_first(call_tool):
    fake = FakeClient(response=SEEDED_ROLES, role_kinds=SEEDED_KINDS)
    result = await call_tool("list_roles", {}, fake)
    data = result.structured_content
    assert [(r["id"], r["kind"]) for r in data["items"]] == [
        (3, "project"),
        (1, "builtin"),
        (2, "builtin"),
        (6, "other"),
        (11, "global"),
        (12, "global"),
    ]
    assert data["items"][0] == {"id": 3, "name": "Member", "kind": "project"}
    assert data["notices"] == []
    assert data["page"]["total"] == 6


async def test_list_roles_without_kinds_says_so(call_tool):
    fake = FakeClient(response=SEEDED_ROLES, role_error=TransportError("timed out"))
    result = await call_tool("list_roles", {}, fake)
    data = result.structured_content
    assert [r["id"] for r in data["items"]] == [1, 2, 3, 6, 11, 12]
    assert {r["kind"] for r in data["items"]} == {None}
    ((notice),) = data["notices"]
    assert (notice["code"], notice["field"]) == ("role_kinds_unknown", "kind")


async def test_an_empty_role_list_has_no_notice(call_tool):
    fake = FakeClient(response=collection([]), role_error=TransportError("x"))
    result = await call_tool("list_roles", {}, fake)
    assert result.structured_content["items"] == []
    assert result.structured_content["notices"] == []
    assert fake.calls == [("get_roles",)]


@pytest.mark.parametrize(
    "role_kinds, kind",
    [
        (SEEDED_KINDS, "builtin"),
        ({}, "other"),
        ({"global": [1]}, "global"),
        ({"project": [1]}, "project"),
    ],
)
async def test_get_role_publishes_its_kind(call_tool, role_kinds, kind):
    fake = FakeClient(response={"id": 1, "name": "Non member"}, role_kinds=role_kinds)
    result = await call_tool("get_role", {"role_id": 1}, fake)
    assert result.structured_content == {"id": 1, "name": "Non member", "kind": kind}


async def test_get_role_without_a_kind_when_the_filters_fail(call_tool):
    fake = FakeClient(response=ROLE, role_error=OpenProjectAPIError(400, "no"))
    result = await call_tool("get_role", {"role_id": 3}, fake)
    assert result.structured_content["kind"] is None


@pytest.mark.parametrize(
    "tool, arguments, answer",
    [
        ("get_user", {"user_id": 4}, {"id": 4}),
        ("get_user", {"user_id": 4}, {"name": "Alan Turing"}),
        ("list_users", {}, collection([{"id": 4}])),
        ("get_role", {"role_id": 3}, {"id": 3}),
        ("list_roles", {}, collection([{"name": "Member"}])),
    ],
    ids=["user without name", "user without ID", "listed user", "role", "listed role"],
)
async def test_an_answer_op_mcp_cant_read_is_an_internal_error(
    tool_text, tool, arguments, answer
):
    """OpenProject 15-18 always send a user's and a role's ID and name
    (#277, Q6): an answer without one is op-mcp's to report, not a success
    built from placeholders."""
    fake = FakeClient(response=answer, role_kinds={"project": [3]})
    with pytest.raises(ToolError, match=r"^Internal error: "):
        await tool_text(tool, fake, **arguments)


# --- removed membership tools (#141) -----------------------------------------------


async def test_membership_listing_lives_in_list_memberships():
    """list_project_members and list_user_projects were folded into list_memberships."""
    tools = {t.name: t for t in await mcp.list_tools()}
    assert "list_project_members" not in tools
    assert "list_user_projects" not in tools
    assert not hasattr(users, "list_project_members")
    assert not hasattr(users, "list_user_projects")
    assert "list_memberships" in tools


# --- errors ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tool,arguments,message",
    [
        ("list_users", {}, "Failed to list users"),
        ("get_user", {"user_id": 1}, "Failed to get user"),
        ("list_roles", {}, "Failed to list roles"),
        ("get_role", {"role_id": 1}, "Failed to get role"),
    ],
)
async def test_client_errors_become_error_messages(tool_text, tool, arguments, message):
    fake = FakeClient(error=OpenProjectAPIError(403, "denied"))
    with pytest.raises(ToolError, match=r"^Access denied: ") as caught:
        await tool_text(tool, fake, **arguments)
    assert message in str(caught.value)
    assert "denied" in str(caught.value)


@pytest.mark.parametrize(
    "error, text",
    [
        (
            OpenProjectAPIError(500, ""),
            "OpenProject server error: Failed to list users: ServerError",
        ),
        (ValueError(), "Internal error: Failed to list users: ValueError"),
    ],
)
async def test_an_error_without_a_message_is_named_by_its_class(tool_text, error, text):
    # Since the tools take the client (#274) the wrapper reports their errors:
    # one with no message of its own ends with its class name, not with ": ".
    with pytest.raises(ToolError) as caught:
        await tool_text("list_users", FakeClient(error=error))
    assert str(caught.value) == text


# --- gateway (openproject_mcp/api/users.py) ----------------------------------------------------


@pytest.fixture
async def client():
    async with OpenProjectClient(BASE, "k") as c:
        yield c


@pytest.fixture
def http():
    with aioresponses() as mocked:
        yield mocked


def _urls(http):
    return [str(url) for (_, url), calls in http.requests.items() for _ in calls]


def _query(url):
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


async def test_gateway_get_users_pages_and_encodes_filters(client, http):
    http.get(
        re.compile(rf"{API}/users\?.*offset=1.*"),
        payload=collection(USERS[:1], total=2),
    )
    http.get(
        re.compile(rf"{API}/users\?.*offset=2.*"),
        payload=collection(USERS[1:], total=2),
    )
    filters = json.dumps([{"status": {"operator": "=", "values": ["active"]}}])

    result = await client.get_users(filters)

    assert [u["id"] for u in result["_embedded"]["elements"]] == [3, 4]
    assert (result["total"], result["count"]) == (2, 2)
    first, second = _urls(http)
    assert urlsplit(first).path == "/api/v3/users"
    assert _query(first) == {"filters": filters, "offset": "1", "pageSize": "100"}
    assert _query(second)["offset"] == "2"


async def test_gateway_get_users_without_filters(client, http):
    http.get(re.compile(rf"{API}/users\?.*"), payload=collection([]))
    result = await client.get_users()
    assert result["_embedded"]["elements"] == []
    (url,) = _urls(http)
    assert _query(url) == {"offset": "1", "pageSize": "100"}


@pytest.mark.parametrize("major", MAJORS)
async def test_gateway_get_user_and_permissions(client, http, major):
    body = contract_body(major, "users_me")
    http.get(f"{API}/users/{body['id']}", payload=body)
    http.get(f"{API}/users/me", payload=body)

    assert await client.get_user(body["id"]) == body
    assert await client.check_permissions() == body


async def test_gateway_check_permissions_raises_a_failure(client, http):
    """GET /users/me fails like any other request (#203): a wrong key is an
    AuthError, a page in place of the API or an empty answer an
    UnreadableAnswer."""
    http.get(f"{API}/users/me", status=401, payload={"_type": "Error", "message": "no"})
    with pytest.raises(AuthError):
        await client.check_permissions()
    http.get(
        f"{API}/users/me",
        body="<!DOCTYPE html><html><title>Sign in</title></html>",
        headers={"Content-Type": "text/html"},
    )
    with pytest.raises(UnreadableAnswer, match="OPENPROJECT_URL"):
        await client.check_permissions()
    http.get(f"{API}/users/me", status=200, body="")
    with pytest.raises(UnreadableAnswer, match="is empty"):
        await client.check_permissions()


async def test_gateway_roles(client, http):
    http.get(f"{API}/roles", payload={"_type": "Collection", "total": 0})
    http.get(f"{API}/roles/3", payload=ROLE)

    assert (await client.get_roles())["_embedded"]["elements"] == []
    assert await client.get_role(3) == ROLE


async def test_gateway_roles_encodes_filters(client, http):
    http.get(re.compile(rf"{API}/roles\?.*"), payload=collection([{"id": 3}]))
    filters = encode(user_queries.project_role_filters())

    result = await client.get_roles(filters)

    assert [r["id"] for r in result["_embedded"]["elements"]] == [3]
    (url,) = _urls(http)
    assert urlsplit(url).path == "/api/v3/roles"
    assert json.loads(_query(url)["filters"]) == [
        {"grantable": {"operator": "=", "values": ["t"]}},
        {"unit": {"operator": "=", "values": ["project"]}},
    ]


def test_role_filters():
    assert user_queries.global_role_filters() == [
        {"unit": {"operator": "=", "values": ["system"]}}
    ]
    assert user_queries.builtin_role_filters() == [
        {"grantable": {"operator": "=", "values": ["f"]}}
    ]


async def test_gateway_get_user_error_raises(client, http):
    http.get(
        f"{API}/users/99",
        status=404,
        payload={"_type": "Error", "message": "Not found"},
    )
    with pytest.raises(OpenProjectAPIError) as exc:
        await client.get_user(99)
    assert exc.value.status == 404
