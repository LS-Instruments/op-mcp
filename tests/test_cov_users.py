"""Unit tests for the user and role tools (openproject_mcp/tools/users.py) and the users
gateway (openproject_mcp/api/users.py). Network-free: tools get a fake client, the gateway
is tested over aiohttp faked with aioresponses."""

import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from aioresponses import aioresponses
from fastmcp.exceptions import ToolError
from fixtures.hal import USERS, collection

from openproject_mcp.client import OpenProjectAPIError, OpenProjectClient
from openproject_mcp.server import mcp
from openproject_mcp.tools import users

BASE = "https://op.test"
API = f"{BASE}/api/v3"
CONTRACT = Path(__file__).parent / "contract" / "fixtures"
MAJORS = ["14", "15", "16", "17"]


def contract_body(major, name):
    return json.loads((CONTRACT / major / f"{name}.json").read_text())["body"]


ROLE = {
    "id": 3,
    "name": "Project admin",
    "_embedded": {"permissions": [{"name": f"perm_{i}"} for i in range(12)]},
}


class FakeClient:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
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

    async def get_roles(self):
        return await self._answer("get_roles")

    async def get_role(self, role_id):
        return await self._answer("get_role", role_id)


@pytest.fixture
def use(monkeypatch):
    def install(**kwargs):
        fake = FakeClient(**kwargs)
        monkeypatch.setattr(users, "get_client", lambda: fake)
        return fake

    return install


# --- list_users --------------------------------------------------------------------


def test_list_users_status_is_an_enum_of_user_statuses():
    """Only the statuses OpenProject's users filter knows are accepted (#148)."""
    schema = users.list_users.parameters["properties"]["status"]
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
async def test_list_users_filters(use, kwargs, filters):
    fake = use(response=collection(USERS))

    text = await users.list_users.fn(**kwargs)

    ((_, sent),) = fake.calls
    assert (json.loads(sent) if sent else None) == filters
    assert text.startswith("✅ **Found 2 user(s):**")
    assert "- **Ada Lovelace** (ID: 3)" in text
    assert "Email: alan@example.test" in text
    assert text.count("✓ Administrator") == 1


@pytest.mark.parametrize("response", [{}, collection([])])
async def test_list_users_empty(use, response):
    use(response=response)
    assert await users.list_users.fn(name="nobody") == "No users found."


async def test_list_users_warns_when_truncated(use):
    use(response=collection(USERS, total=39))
    text = await users.list_users.fn()
    assert "⚠️ Showing 2 of 39 users" in text
    assert "Narrow the list with the status or name filters." in text


# --- get_user ----------------------------------------------------------------------


@pytest.mark.parametrize("major", MAJORS)
async def test_get_user_from_real_response(use, major):
    body = contract_body(major, "users_me")
    fake = use(response=body)

    text = await users.get_user.fn(user_id=body["id"])

    assert fake.calls == [("get_user", body["id"])]
    assert text.startswith(f"✅ **User #{body['id']}**")
    assert f"**Name**: {body['name']}" in text
    assert f"**Status**: {body['status']}" in text
    assert f"**Admin**: {'Yes' if body['admin'] else 'No'}" in text
    assert f"**Created**: {body['createdAt']}" in text
    assert f"**Updated**: {body['updatedAt']}" in text


async def test_get_user_minimal(use):
    use(response={"id": 4, "name": "Alan Turing"})
    text = await users.get_user.fn(user_id=4)
    assert "**Email**: N/A" in text
    assert "**Admin**: No" in text
    assert "**Created**" not in text and "**Updated**" not in text


# --- roles -------------------------------------------------------------------------


async def test_list_roles(use):
    fake = use(response=collection([{"id": 3, "name": "Project admin"}, {"id": 4}]))
    text = await users.list_roles.fn()
    assert fake.calls == [("get_roles",)]
    assert text.startswith("✅ **Available Roles:**")
    assert "- **Project admin** (ID: 3)" in text
    assert "- **Unnamed** (ID: 4)" in text


async def test_list_roles_empty(use):
    use(response=collection([]))
    assert await users.list_roles.fn() == "No roles found."


async def test_get_role_shows_first_ten_permissions(use):
    fake = use(response=ROLE)
    text = await users.get_role.fn(role_id=3)
    assert fake.calls == [("get_role", 3)]
    assert "**Name**: Project admin" in text
    assert "**Permissions** (12):" in text
    assert "- perm_9" in text
    assert "perm_10" not in text
    assert "... and 2 more" in text


@pytest.mark.parametrize(
    "role",
    [
        {"id": 5, "name": "Reader"},
        {"id": 5, "name": "Reader", "_embedded": {"permissions": []}},
        {"id": 5, "name": "Reader", "_embedded": {"permissions": [{"name": "view"}]}},
    ],
)
async def test_get_role_permission_variants(use, role):
    use(response=role)
    text = await users.get_role.fn(role_id=5)
    assert "**Name**: Reader" in text
    perms = role.get("_embedded", {}).get("permissions")
    assert ("**Permissions** (1):" in text) == bool(perms)
    assert "more" not in text


# --- removed membership tools (#141) -----------------------------------------------


async def test_membership_listing_lives_in_list_memberships():
    """list_project_members and list_user_projects were folded into list_memberships."""
    tools = await mcp.get_tools()
    assert "list_project_members" not in tools
    assert "list_user_projects" not in tools
    assert not hasattr(users, "list_project_members")
    assert not hasattr(users, "list_user_projects")
    assert "list_memberships" in tools


# --- errors ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "call,message",
    [
        (lambda: users.list_users.fn(), "Failed to list users"),
        (lambda: users.get_user.fn(user_id=1), "Failed to get user"),
        (lambda: users.list_roles.fn(), "Failed to list roles"),
        (lambda: users.get_role.fn(role_id=1), "Failed to get role"),
    ],
)
async def test_client_errors_become_error_messages(use, call, message):
    use(error=OpenProjectAPIError(403, "denied"))
    with pytest.raises(ToolError, match=r"^Access denied: ") as caught:
        await call()
    assert message in str(caught.value)
    assert "denied" in str(caught.value)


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


async def test_gateway_check_permissions_swallows_errors(client, http):
    http.get(f"{API}/users/me", status=401, payload={"_type": "Error", "message": "no"})
    assert await client.check_permissions() == {}


async def test_gateway_roles(client, http):
    http.get(f"{API}/roles", payload={"_type": "Collection", "total": 0})
    http.get(f"{API}/roles/3", payload=ROLE)

    assert (await client.get_roles())["_embedded"]["elements"] == []
    assert await client.get_role(3) == ROLE


async def test_gateway_get_user_error_raises(client, http):
    http.get(
        f"{API}/users/99",
        status=404,
        payload={"_type": "Error", "message": "Not found"},
    )
    with pytest.raises(OpenProjectAPIError) as exc:
        await client.get_user(99)
    assert exc.value.status == 404
