"""The warning when the API key belongs to OpenProject's System user (#236).

Network-free. The recorded System-user responses are checked in
tests/contract/test_contract.py; these cover the detection and the failure
paths of test_connection's extra request.
"""

import pytest
from aioresponses import aioresponses
from fastmcp.exceptions import ToolError

from openproject_mcp.client import OpenProjectClient
from openproject_mcp.services.users import SYSTEM_USER_NOTE, is_system_user

BASE = "https://op.test"
API = f"{BASE}/api/v3"
ROOT = {"_type": "Root", "instanceName": "Test", "coreVersion": "17.9.8"}
SYSTEM = {"_type": "User", "id": 1, "name": "System", "login": "", "admin": True}
PERSON = {"_type": "User", "id": 5, "name": "Jane Doe", "login": "jdoe"}


@pytest.mark.parametrize(
    "user,expected",
    [
        (SYSTEM, True),
        ({**SYSTEM, "login": None}, True),
        (PERSON, False),
        # A login the key may not see is left out, not sent empty.
        ({"_type": "User", "id": 5, "name": "Jane Doe"}, False),
        ({}, False),
    ],
)
def test_is_system_user(user, expected):
    assert is_system_user(user) is expected


async def test_check_permissions_without_a_login(tool_text):
    """OpenProject always sends a user their own login (15-18:
    user_representer.rb, cached for the user themselves), "" for the System
    user: a /users/me without one is an answer op-mcp can't read (#277, Q8),
    no longer a "**Login**: N/A" line."""

    class _Client:
        async def check_permissions(self):
            return {"id": 5, "name": "Jane Doe", "status": "active"}

    with pytest.raises(
        ToolError, match=r"^Internal error: Failed to check permissions: 'login'$"
    ):
        await tool_text("check_permissions", _Client())


async def test_check_permissions_with_no_answer(tool_text):
    class _Client:
        async def check_permissions(self):
            return {}  # what the gateway returns when /users/me fails

    with pytest.raises(
        ToolError,
        match=r"^OpenProject error: OpenProject returned no information about "
        r"this API key$",
    ):
        await tool_text("check_permissions", _Client())


class _Root:
    def __init__(self, me=None, error=None):
        self.me, self.error = me, error

    async def test_connection(self):
        return ROOT

    async def check_permissions(self):
        if self.error:
            raise self.error
        return self.me


@pytest.mark.parametrize(
    "client",
    [
        _Root(me={}),  # what the gateway returns when /users/me fails
        _Root(error=RuntimeError("boom")),
        _Root(me=None),
    ],
    ids=["empty", "raises", "none"],
)
async def test_connection_never_fails_on_the_extra_request(tool_text, client):
    text = await tool_text("test_connection", client)
    assert text.startswith("✅ API connection successful!"), text
    assert "**Supported**: yes" in text
    assert SYSTEM_USER_NOTE not in text


@pytest.fixture
async def client():
    async with OpenProjectClient(BASE, "k") as c:
        yield c


@pytest.mark.parametrize(
    "me,warned",
    [({"status": 200, "payload": SYSTEM}, True), ({"status": 401}, False)],
    ids=["system-user", "users-me-fails"],
)
async def test_connection_over_http(tool_text, client, me, warned):
    """One extra GET /users/me; a failed one leaves the answer as it was."""
    with aioresponses() as http:
        http.get(API, payload=ROOT)
        http.get(f"{API}/users/me", **me)
        text = await tool_text("test_connection", client)
    assert text.startswith("✅ API connection successful!"), text
    assert (SYSTEM_USER_NOTE in text) is warned
