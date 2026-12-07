"""The connection tools' results (tools/connection.py; ADR 0002, #277).
Network-free.

The structured content and the text carry the same facts (ADR 0006): the
version and whether it is supported, with a notice saying why not (Q12),
and the API key's own user (Q8).
"""

import pytest

from openproject_mcp.services.users import SYSTEM_USER_NOTE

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


# What test_connection says about each version: its lines, and the notice.
SUPPORT_TEXT = {
    "supported": ("**OpenProject version**: 17.9.10\n**Supported**: yes\n", None),
    "oldest": ("**OpenProject version**: 15.0.0\n**Supported**: yes\n", None),
    "older": (
        "**OpenProject version**: 14.6.3\n**Supported**: no\n",
        "OpenProject 14.6.3 is older than the supported versions (15–18); some "
        "tools may fail.",
    ),
    "newer": (
        "**OpenProject version**: 19.0.0\n**Supported**: no\n",
        "OpenProject 19.0.0 is newer than the supported versions (15–18): it "
        "isn't supported until a release of op-mcp is tested on it, though most "
        "tools should work.",
    ),
    "unreadable": (
        "**OpenProject version**: dev\n**Supported**: unknown\n",
        "OpenProject's version 'dev' couldn't be read, so whether it is one of "
        "the supported versions (15–18) is unknown; version-specific checks are "
        "skipped.",
    ),
    **{
        name: (
            "**OpenProject version**: not reported to this API key; "
            "version-specific checks are skipped.\n**Supported**: unknown\n",
            None,
        )
        for name in ("empty", "absent")
    },
}


@pytest.mark.parametrize("version", VERSIONS)
async def test_the_connection_text_says_whether_the_version_is_supported(
    tool_text, version
):
    lines, notice = SUPPORT_TEXT[version]
    root = _root(VERSIONS[version], "Example Works")
    text = await tool_text("test_connection", _Client(root, MEMBER))
    warning = f"\n⚠️ {notice}\n" if notice else ""
    assert text == (
        f"✅ API connection successful!\n\n**Instance**: Example Works\n{lines}"
        + warning
    )


@pytest.mark.parametrize("instance", INSTANCES)
async def test_the_connection_text_names_the_instance(tool_text, instance):
    root = _root(VERSIONS["supported"], INSTANCES[instance])
    text = await tool_text("test_connection", _Client(root, MEMBER))
    named = "**Instance**: Example Works\n" if instance == "named" else ""
    assert text == (
        f"✅ API connection successful!\n\n{named}{SUPPORT_TEXT['supported'][0]}"
    )


@pytest.mark.parametrize("me", MES)
async def test_only_the_system_user_changes_the_connection_text(tool_text, me):
    """test_connection reads /users/me only to warn about the System user's
    key: whatever else it reads, or a failure, leaves the text as it is."""
    root = _root(VERSIONS["supported"], "Example Works")
    text = await tool_text("test_connection", _Client(root, MES[me]))
    expected = (
        "✅ API connection successful!\n\n**Instance**: Example Works\n"
        f"{SUPPORT_TEXT['supported'][0]}"
    )
    if me == "system":
        expected += f"\n⚠️ {SYSTEM_USER_NOTE}\n"
    assert text == expected


USER_TEXT = {
    "admin": (
        ADMIN,
        "**ID**: 4\n**Name**: OpenProject Admin\n**Email**: admin@example.test\n"
        "**Login**: admin\n**Status**: active\n**Admin**: Yes\n",
    ),
    "member": (
        MEMBER,
        "**ID**: 5\n**Name**: Ada Lovelace\n**Email**: ada@example.test\n"
        "**Login**: ada\n**Status**: active\n**Admin**: No\n",
    ),
    "system": (
        SYSTEM,
        "**ID**: 1\n**Name**: System\n**Email**: N/A\n**Login**: (empty)\n"
        f"**Status**: active\n**Admin**: Yes\n\n⚠️ {SYSTEM_USER_NOTE}\n",
    ),
    "empty email": (
        {**MEMBER, "email": ""},
        "**ID**: 5\n**Name**: Ada Lovelace\n**Email**: \n"
        "**Login**: ada\n**Status**: active\n**Admin**: No\n",
    ),
    "null email": (
        {**MEMBER, "email": None},
        "**ID**: 5\n**Name**: Ada Lovelace\n**Email**: N/A\n"
        "**Login**: ada\n**Status**: active\n**Admin**: No\n",
    ),
}


@pytest.mark.parametrize("user", USER_TEXT)
async def test_the_user_text_states_every_field(tool_text, user):
    body, lines = USER_TEXT[user]
    text = await tool_text("check_permissions", _Client({}, body))
    assert text == "✅ User Permissions Retrieved\n\n" + lines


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
    says it in a line of its own, from the published field: yes, no or
    unknown (tests/parity.py's boolean_findings changes it alone)."""
    root = _root(VERSIONS[version], "Example Works")
    result = await call_tool("test_connection", {}, _Client(root, MEMBER))
    data = result.structured_content
    assert data["instance_name"] == "Example Works"
    assert data["openproject_version"] == VERSIONS[version]
    assert data["supported"] is supported
    text = result.content[0].text
    said = {True: "yes", False: "no", None: "unknown"}[supported]
    assert f"**Supported**: {said}\n" in text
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
