"""The connection tools' results (tools/connection.py; ADR 0002, #277).
Network-free.

Before they returned result models, test_connection and check_permissions
wrote their text with utils.formatting's format_connection and
format_current_user. The renderers write the same text, byte for byte, for
every answer these tests give (and every recorded one:
tests/contract/test_contract.py). The structured content carries the same
facts: the version and whether it is supported, with a notice saying why
not (Q12), and the API key's own user (Q8).
"""

import itertools

import pytest

from openproject_mcp.services.users import SYSTEM_USER_NOTE
from openproject_mcp.utils.formatting import format_connection, format_current_user

ADMIN = {
    "_type": "User",
    "id": 4,
    "name": "OpenProject Admin",
    "login": "admin",
    "email": "admin@example.test",
    "status": "active",
    "admin": True,
}
# A member's key: OpenProject sends "admin" to admins only.
MEMBER = {
    "_type": "User",
    "id": 5,
    "name": "Ada Lovelace",
    "login": "ada",
    "email": "ada@example.test",
    "status": "active",
}
# The System user: an empty login and no email.
SYSTEM = {
    "_type": "User",
    "id": 1,
    "name": "System",
    "login": "",
    "status": "active",
    "admin": True,
}
USERS = {"admin": ADMIN, "member": MEMBER, "system": SYSTEM}

VERSIONS = {
    "supported": "17.9.10",
    "oldest": "15.0.0",
    "older": "14.6.3",
    "newer": "19.0.0",
    "unreadable": "dev",
    "empty": "",
    "absent": None,
}
INSTANCES = {"named": "Example Works", "empty": "", "absent": None}


def _root(version, instance):
    root = {"_type": "Root"}
    if version is not None:
        root["coreVersion"] = version
    if instance is not None:
        root["instanceName"] = instance
    return root


class _Client:
    """The API root, and /users/me: a body, or an error to raise."""

    def __init__(self, root, me):
        self.root, self.me = root, me

    async def test_connection(self):
        return self.root

    async def check_permissions(self):
        if isinstance(self.me, Exception):
            raise self.me
        return self.me


# Every me test_connection may read: a user, an empty JSON object ({}),
# nothing, or an error (a failed /users/me raises, #203).
MES = {**USERS, "empty": {}, "none": None, "raises": RuntimeError("boom")}


@pytest.mark.parametrize(
    ("version", "instance", "me"),
    list(itertools.product(VERSIONS, INSTANCES, MES)),
)
async def test_the_connection_text_is_todays(tool_text, version, instance, me):
    root = _root(VERSIONS[version], INSTANCES[instance])
    text = await tool_text("test_connection", _Client(root, MES[me]))
    read = None if isinstance(MES[me], Exception) else MES[me]
    assert text == format_connection(root, read)


@pytest.mark.parametrize(
    "user",
    [ADMIN, MEMBER, SYSTEM, {**MEMBER, "email": ""}],
    ids=["admin", "member", "system", "empty email"],
)
async def test_the_user_text_is_todays(tool_text, user):
    text = await tool_text("check_permissions", _Client({}, user))
    assert text == format_current_user(user)


@pytest.mark.parametrize(
    ("version", "supported", "code"),
    [
        ("supported", True, None),
        ("older", False, "version_unsupported"),
        ("newer", False, "version_untested"),
        ("unreadable", None, "version_unreadable"),
        ("absent", None, None),
    ],
)
async def test_the_connection_says_whether_the_version_is_supported(
    call_tool, version, supported, code
):
    """supported is null when the version isn't reported or can't be read; a
    notice on "supported" says why it isn't true, except for a version this
    key isn't told, which the text says in its version line (Q12). The text
    says "Supported: yes" only when it is true: the parity check can't see
    that line, as supported moves with the version it prints."""
    root = _root(VERSIONS[version], "Example Works")
    result = await call_tool("test_connection", {}, _Client(root, MEMBER))
    data = result.structured_content
    assert data["instance_name"] == "Example Works"
    assert data["openproject_version"] == VERSIONS[version]
    assert data["supported"] is supported
    text = result.content[0].text
    assert ("**Supported**: yes\n" in text) is (supported is True)
    if version == "absent":
        assert (
            "**OpenProject version**: not reported to this API key; "
            "version-specific checks are skipped.\n"
        ) in text
    else:
        assert f"**OpenProject version**: {VERSIONS[version]}\n" in text
    notices = data["notices"]
    if code is None:
        assert notices == []
    else:
        [notice] = notices
        assert (notice["code"], notice["field"]) == (code, "supported")
        assert f"\n⚠️ {notice['message']}\n" in result.content[0].text


async def test_the_connection_names_the_system_user(call_tool):
    root = _root("18.0.1", "Example Works")
    result = await call_tool("test_connection", {}, _Client(root, SYSTEM))
    assert result.structured_content["notices"] == [
        {"code": "system_user", "field": None, "message": SYSTEM_USER_NOTE}
    ]
    assert result.content[0].text.endswith(f"\n⚠️ {SYSTEM_USER_NOTE}\n")


async def test_an_empty_instance_name_is_null(call_tool):
    root = _root("18.0.1", "")
    result = await call_tool("test_connection", {}, _Client(root, None))
    assert result.structured_content["instance_name"] is None


async def test_the_users_own_fields(call_tool):
    result = await call_tool("check_permissions", {}, _Client({}, MEMBER))
    assert result.structured_content == {
        "id": 5,
        "name": "Ada Lovelace",
        "email": "ada@example.test",
        "login": "ada",
        "status": "active",
        "admin": False,  # OpenProject sends "admin" to admins only
        "notices": [],
    }


async def test_the_system_user_says_so(call_tool):
    result = await call_tool("check_permissions", {}, _Client({}, SYSTEM))
    data = result.structured_content
    assert (data["login"], data["email"], data["admin"]) == ("", None, True)
    assert data["notices"] == [
        {"code": "system_user", "field": None, "message": SYSTEM_USER_NOTE}
    ]
