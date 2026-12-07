"""Unit tests for the membership tools (openproject_mcp/tools/memberships.py).

Network-free: the tools are called over MCP with a fake client (tool_text,
mcp_session).
"""

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.mapping.base import _PRINCIPAL_KINDS
from openproject_mcp.server import mcp
from openproject_mcp.tools import memberships
from openproject_mcp.utils import formatting

# Memberships as OpenProject 15-18 send them (membership_representer.rb; the
# recorded tests/contract/fixtures/<major>/membership*.json): every one has
# its member (principal), project and roles as links titled with their names,
# at least one role, and createdAt and updatedAt in UTC with milliseconds. A
# write's answer also embeds the member, the project and the roles.
MEMBER_LINKS = {
    "_type": "Membership",
    "id": 31,
    "createdAt": "2026-10-01T08:00:00.431Z",
    "updatedAt": "2026-11-02T09:30:00.120Z",
    "_links": {
        "self": {"href": "/api/v3/memberships/31", "title": "Ada Lovelace"},
        "principal": {"href": "/api/v3/users/3", "title": "Ada Lovelace"},
        "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
        "roles": [
            {"href": "/api/v3/roles/3", "title": "Project admin"},
            {"href": "/api/v3/roles/4", "title": "Member"},
        ],
    },
}

GROUP_MEMBER = {
    "_type": "Membership",
    "id": 32,
    "createdAt": "2026-10-03T10:15:42.007Z",
    "updatedAt": "2026-10-03T10:15:42.009Z",
    "_links": {
        "self": {"href": "/api/v3/memberships/32", "title": "Optics team"},
        "principal": {"href": "/api/v3/groups/9", "title": "Optics team"},
        "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
        "roles": [{"href": "/api/v3/roles/5", "title": "Reader"}],
    },
}

CREATED = {
    "_type": "Membership",
    "id": 40,
    "createdAt": "2026-12-01T14:02:11.250Z",
    "updatedAt": "2026-12-01T14:02:11.253Z",
    "_links": {
        "self": {"href": "/api/v3/memberships/40", "title": "Ada Lovelace"},
        "principal": {"href": "/api/v3/users/3", "title": "Ada Lovelace"},
        "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
        "roles": [
            {"href": "/api/v3/roles/3", "title": "Project admin"},
            {"href": "/api/v3/roles/4", "title": "Member"},
        ],
    },
    "_embedded": {
        "project": {"_type": "Project", "id": 98, "name": "CS Tasks"},
        "principal": {"_type": "User", "id": 3, "name": "Ada Lovelace"},
        "roles": [
            {"_type": "Role", "id": 3, "name": "Project admin"},
            {"_type": "Role", "id": 4, "name": "Member"},
        ],
    },
}


def member(membership_id, principal, *, title="Someone"):
    """A listed membership of ``principal`` (an href) in project #98 as
    Member."""
    return {
        "_type": "Membership",
        "id": membership_id,
        "createdAt": "2026-10-05T07:00:00.000Z",
        "updatedAt": "2026-10-05T07:00:00.000Z",
        "_links": {
            "principal": {"href": principal, "title": title},
            "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
            "roles": [{"href": "/api/v3/roles/4", "title": "Member"}],
        },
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

    async def get_memberships(self, project_id=None, user_id=None):
        return await self._answer("list", project_id, user_id)

    async def get_membership(self, membership_id):
        return await self._answer("get", membership_id)

    async def create_membership(self, data):
        return await self._answer("create", data)

    async def update_membership(self, membership_id, data):
        return await self._answer("update", membership_id, data)

    async def delete_membership(self, membership_id):
        return await self._answer("delete", membership_id)


def collection(elements, total=None):
    return {
        "total": len(elements) if total is None else total,
        "count": len(elements),
        "_embedded": {"elements": elements},
    }


# --- list --------------------------------------------------------------------------


async def test_list_all_shows_principal_project_and_roles(tool_text):
    fake = FakeClient(response=collection([MEMBER_LINKS, GROUP_MEMBER]))

    text = await tool_text("list_memberships", fake)

    assert fake.calls == [("list", None, None)]
    assert text.startswith("✅ **Found 2 membership(s):**")
    assert "- **Ada Lovelace** (User ID: 3), membership ID: 31\n" in text
    assert "- **Optics team** (Group ID: 9), membership ID: 32\n" in text
    assert text.count("  Project: CS Tasks (ID: 98)\n") == 2
    assert "  Roles: Project admin, Member\n" in text
    assert "  Roles: Reader\n" in text
    assert "⚠️" not in text


async def test_list_entry_layout(tool_text):
    fake = FakeClient(response=collection([MEMBER_LINKS]))
    text = await tool_text("list_memberships", fake)
    assert text.endswith(
        "- **Ada Lovelace** (User ID: 3), membership ID: 31\n"
        "  Project: CS Tasks (ID: 98)\n"
        "  Roles: Project admin, Member\n\n"
    )


async def test_list_by_project_still_shows_the_project(tool_text):
    """A project's members (formerly list_project_members): filter sent, project kept."""
    fake = FakeClient(response=collection([MEMBER_LINKS, GROUP_MEMBER]))

    text = await tool_text("list_memberships", fake, project_id=98)

    assert fake.calls == [("list", 98, None)]
    assert text.count("Project: CS Tasks (ID: 98)") == 2
    assert "(Group ID: 9)" in text
    assert "Roles: Project admin, Member" in text


async def test_list_by_user_shows_each_project(tool_text):
    """A user's projects (formerly list_user_projects): filter sent, projects named."""
    other = member(33, "/api/v3/users/3", title="Ada Lovelace")
    other["_links"]["project"] = {"href": "/api/v3/projects/12", "title": "Optics"}
    fake = FakeClient(response=collection([MEMBER_LINKS, other]))

    text = await tool_text("list_memberships", fake, user_id=3)

    assert fake.calls == [("list", None, 3)]
    assert "Project: CS Tasks (ID: 98)" in text
    assert "Project: Optics (ID: 12)" in text
    assert "membership ID: 31" in text and "membership ID: 33" in text


async def test_list_by_project_and_user(tool_text):
    fake = FakeClient(response=collection([MEMBER_LINKS]))
    text = await tool_text("list_memberships", fake, project_id=98, user_id=3)
    assert fake.calls == [("list", 98, 3)]
    assert "Project: CS Tasks (ID: 98)" in text


async def test_list_member_without_links(tool_text):
    fake = FakeClient(response=collection([{"id": 1}]))
    text = await tool_text("list_memberships", fake)
    assert "- **Unknown** (User ID: ?), membership ID: 1\n" in text
    assert "Project: Unknown (ID: ?)" in text
    assert "Roles:" not in text


async def test_list_member_without_id_or_hrefs(tool_text):
    member = {
        "_links": {
            "principal": {"title": "Ghost", "href": None},
            "project": {"title": "Hidden"},
        }
    }
    fake = FakeClient(response=collection([member]))
    text = await tool_text("list_memberships", fake)
    assert "- **Ghost** (User ID: ?), membership ID: ?\n" in text
    assert "Project: Hidden (ID: ?)" in text


async def test_list_ids_tolerate_trailing_slash(tool_text):
    trailing = member(7, "/api/v3/groups/9/", title="Optics team")
    trailing["_links"]["project"]["href"] = "/api/v3/projects/98/"
    fake = FakeClient(response=collection([trailing]))
    text = await tool_text("list_memberships", fake)
    assert "(Group ID: 9), membership ID: 7" in text
    assert "Project: CS Tasks (ID: 98)" in text


@pytest.mark.parametrize(
    "href, label",
    [
        ("/api/v3/users/5", "User ID: 5"),
        ("/api/v3/groups/5", "Group ID: 5"),
        ("/api/v3/placeholder_users/5", "Placeholder user ID: 5"),
        # An instance served under a path that names another kind.
        ("/groups/op/api/v3/users/5", "User ID: 5"),
        ("https://host.example/placeholder_users/api/v3/users/5", "User ID: 5"),
        ("/users/op/api/v3/groups/5", "Group ID: 5"),
        # An unknown segment keeps the fallback.
        ("/api/v3/principals/5", "User ID: 5"),
    ],
)
async def test_list_member_kind_comes_from_the_segment_before_the_id(
    tool_text, href, label
):
    fake = FakeClient(response=collection([member(7, href)]))
    text = await tool_text("list_memberships", fake)
    assert f"- **Someone** ({label}), membership ID: 7\n" in text


def test_every_principal_kind_has_a_label():
    """The list's labels keep in step with the mapper's kinds, its "user"
    fallback included: a kind without a label would fail the whole list."""
    assert set(formatting._KIND_LABELS) == set(_PRINCIPAL_KINDS.values()) | {"user"}


@pytest.mark.parametrize("response", [{}, collection([])])
@pytest.mark.parametrize("kwargs", [{}, {"project_id": 7}, {"user_id": 3}])
async def test_list_empty(response, kwargs, tool_text):
    fake = FakeClient(response=response)
    assert (
        await tool_text("list_memberships", fake, **kwargs) == "No memberships found."
    )


@pytest.mark.parametrize("kwargs", [{}, {"project_id": 7}, {"user_id": 3}])
async def test_list_warns_when_truncated(kwargs, tool_text):
    fake = FakeClient(response=collection([MEMBER_LINKS], total=3455))
    text = await tool_text("list_memberships", fake, **kwargs)
    assert "⚠️ Showing 1 of 3455 memberships" in text
    assert "Filter by project_id or user_id." in text


async def test_list_schema_filters_are_optional_positive_ids():
    params = (await mcp.get_tool("list_memberships")).parameters
    assert params.get("required", []) == []
    for name in ("project_id", "user_id"):
        integer, null = params["properties"][name]["anyOf"]
        assert integer == {"type": "integer", "exclusiveMinimum": 0}
        assert null == {"type": "null"}


# --- get ---------------------------------------------------------------------------


async def test_get_shows_all_details(tool_text):
    fake = FakeClient(response=MEMBER_LINKS)

    text = await tool_text("get_membership", fake, membership_id=31)

    assert fake.calls == [("get", 31)]
    assert text.startswith("✅ **Membership #31**")
    assert "**Project**: CS Tasks" in text
    assert "**User/Group**: Ada Lovelace" in text
    assert "**Roles**: Project admin, Member" in text
    assert "**Created**: 2026-10-01T08:00:00.431Z" in text
    assert "**Updated**: 2026-11-02T09:30:00.120Z" in text


async def test_get_minimal(tool_text):
    fake = FakeClient(response={"id": 5})
    text = await tool_text("get_membership", fake, membership_id=5)
    assert text == "✅ **Membership #5**\n\n"


# --- create ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs,sent",
    [
        (
            {"user_id": 3, "role_ids": [3, 4]},
            {"project_id": 98, "user_id": 3, "role_ids": [3, 4]},
        ),
        (
            {"group_id": 9, "role_ids": [4]},
            {"project_id": 98, "group_id": 9, "role_ids": [4]},
        ),
        (
            {"user_id": 3, "role_ids": [4], "notification_message": "Welcome!"},
            {
                "project_id": 98,
                "user_id": 3,
                "role_ids": [4],
                "notification_message": "Welcome!",
            },
        ),
    ],
)
async def test_create_builds_data(kwargs, sent, tool_text):
    fake = FakeClient(response=CREATED)

    text = await tool_text("create_membership", fake, project_id=98, **kwargs)

    assert fake.calls == [("create", sent)]
    assert text.startswith("✅")
    assert "**ID**: #40" in text
    assert "**Project**: CS Tasks" in text
    assert "**User/Group**: Ada Lovelace" in text
    assert "**Roles**: Project admin, Member" in text


async def test_create_sends_role_ids_only(tool_text):
    fake = FakeClient(response=CREATED)
    await tool_text("create_membership", fake, project_id=98, user_id=3, role_ids=[5])
    ((_, data),) = fake.calls
    assert data["role_ids"] == [5]
    assert "role_id" not in data


async def test_create_minimal_response(tool_text):
    fake = FakeClient(response={"id": 41})
    text = await tool_text(
        "create_membership", fake, project_id=98, user_id=3, role_ids=[4]
    )
    assert "**ID**: #41" in text
    assert "**Project**" not in text and "**Roles**" not in text


async def test_create_rejects_missing_principal(tool_text):
    fake = FakeClient(response=CREATED)
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text("create_membership", fake, project_id=98, role_ids=[4])
    assert str(caught.value) == (
        "Invalid input: Failed to create membership: user_id or group_id is "
        "required: pass the user or the group to add (see list_users)"
    )
    assert fake.calls == []


async def test_create_has_no_single_role_id_parameter():
    # Called directly: the function refuses the argument before it runs, so
    # no client is needed (over MCP the schema refuses it, as an unknown
    # parameter).
    with pytest.raises(TypeError):
        await memberships.create_membership(project_id=98, user_id=3, role_id=4)


async def test_create_schema_requires_role_ids():
    params = (await mcp.get_tool("create_membership")).parameters
    assert set(params["required"]) == {"project_id", "role_ids"}
    assert "role_id" not in params["properties"]
    role_ids = params["properties"]["role_ids"]
    assert role_ids["type"] == "array"
    assert role_ids["minItems"] == 1
    assert role_ids["items"] == {"type": "integer", "exclusiveMinimum": 0}


@pytest.mark.parametrize(
    "role_ids",
    [[], [0], [-1], [3, 0], None],
    ids=["empty", "zero", "negative", "one-bad", "null"],
)
async def test_create_rejects_bad_role_ids_over_mcp(mcp_session, role_ids):
    fake = FakeClient(response=CREATED)
    async with mcp_session(fake) as client:
        result = await client.call_tool(
            "create_membership",
            {"project_id": 98, "user_id": 3, "role_ids": role_ids},
            raise_on_error=False,
        )
    assert result.is_error
    assert "role_ids" in result.content[0].text
    assert fake.calls == []


async def test_create_without_role_ids_is_rejected_over_mcp(mcp_session):
    fake = FakeClient(response=CREATED)
    async with mcp_session(fake) as client:
        result = await client.call_tool(
            "create_membership", {"project_id": 98, "user_id": 3}, raise_on_error=False
        )
    assert result.is_error
    assert "role_ids" in result.content[0].text
    assert fake.calls == []


async def test_create_over_mcp_sends_role_ids(mcp_session):
    fake = FakeClient(response=CREATED)
    async with mcp_session(fake) as client:
        result = await client.call_tool(
            "create_membership", {"project_id": 98, "user_id": 3, "role_ids": [3, 4]}
        )
    assert "**ID**: #40" in result.content[0].text
    assert fake.calls == [
        ("create", {"project_id": 98, "user_id": 3, "role_ids": [3, 4]})
    ]


# role_ids accept the forms every ID list accepts (#195, #231).
ROLE_ID_FORMS = {
    "array": [3, 4],
    "string": "3,4",
    "spaced": " 3 , 4 ",
    "quoted": '"3,4"',
    "escaped-quotes": '"\\"3,4\\""',
    "json-text": "[3, 4]",
    "json-strings": '["3", "4"]',
    "string-elements": ["3", "4"],
    "one-element-string": ["3,4"],
    "one-element-json-text": ["[3, 4]"],
}


@pytest.mark.parametrize("role_ids", ROLE_ID_FORMS.values(), ids=ROLE_ID_FORMS.keys())
async def test_create_accepts_every_id_list_form_over_mcp(mcp_session, role_ids):
    fake = FakeClient(response=CREATED)
    async with mcp_session(fake) as client:
        result = await client.call_tool(
            "create_membership",
            {"project_id": 98, "user_id": 3, "role_ids": role_ids},
            raise_on_error=False,
        )
    assert not result.is_error, result.content[0].text
    assert fake.calls == [
        ("create", {"project_id": 98, "user_id": 3, "role_ids": [3, 4]})
    ]


@pytest.mark.parametrize("role_ids", ROLE_ID_FORMS.values(), ids=ROLE_ID_FORMS.keys())
async def test_update_accepts_every_id_list_form_over_mcp(mcp_session, role_ids):
    fake = FakeClient(response=CREATED)
    async with mcp_session(fake) as client:
        result = await client.call_tool(
            "update_membership",
            {"membership_id": 40, "role_ids": role_ids},
            raise_on_error=False,
        )
    assert not result.is_error, result.content[0].text
    assert fake.calls == [("update", 40, {"role_ids": [3, 4]})]


@pytest.mark.parametrize("role_ids", [7, "7", ["7"]], ids=["int", "string", "list"])
async def test_create_accepts_a_single_role_id_over_mcp(mcp_session, role_ids):
    fake = FakeClient(response=CREATED)
    async with mcp_session(fake) as client:
        result = await client.call_tool(
            "create_membership",
            {"project_id": 98, "user_id": 3, "role_ids": role_ids},
            raise_on_error=False,
        )
    assert not result.is_error, result.content[0].text
    assert fake.calls == [("create", {"project_id": 98, "user_id": 3, "role_ids": [7]})]


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("create_membership", {"project_id": 98, "user_id": 3}),
        ("update_membership", {"membership_id": 40}),
    ],
)
@pytest.mark.parametrize(
    ("role_ids", "message"),
    [
        ("3,abc", "pass a list of integer IDs, e.g. [1, 7] (got 'abc')"),
        ('"\\"1,x\\""', "pass a list of integer IDs, e.g. [1, 7] (got 'x')"),
        (["1,x"], "pass a list of integer IDs, e.g. [1, 7] (got 'x')"),
        ([1.5], "pass a list of integer IDs, e.g. [1, 7] (got 1.5)"),
        ([], "pass at least one integer ID, e.g. [1, 7]"),
        ("", "pass at least one integer ID, e.g. [1, 7]"),
        ("[]", "pass at least one integer ID, e.g. [1, 7]"),
        ('""', "pass at least one integer ID, e.g. [1, 7]"),
    ],
    ids=repr,
)
async def test_bad_role_ids_get_one_plain_error_over_mcp(
    mcp_session, tool, arguments, role_ids, message
):
    fake = FakeClient(response=CREATED)
    async with mcp_session(fake) as client:
        result = await client.call_tool(
            tool, {**arguments, "role_ids": role_ids}, raise_on_error=False
        )
    assert result.is_error
    assert result.content[0].text == f"Invalid input: role_ids: {message}"
    assert fake.calls == []


async def test_create_null_role_ids_gets_the_plain_error_over_mcp(mcp_session):
    fake = FakeClient(response=CREATED)
    async with mcp_session(fake) as client:
        result = await client.call_tool(
            "create_membership",
            {"project_id": 98, "user_id": 3, "role_ids": None},
            raise_on_error=False,
        )
    assert result.is_error
    assert result.content[0].text == (
        "Invalid input: role_ids: pass a list of integer IDs, e.g. [1, 7] (got None)"
    )
    assert fake.calls == []


async def test_update_null_role_ids_keeps_the_roles_over_mcp(mcp_session):
    fake = FakeClient(response=CREATED)
    async with mcp_session(fake) as client:
        result = await client.call_tool(
            "update_membership",
            {"membership_id": 40, "role_ids": None, "notification_message": "Hi"},
            raise_on_error=False,
        )
    assert not result.is_error, result.content[0].text
    assert fake.calls == [("update", 40, {"notification_message": "Hi"})]


# --- update ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs,sent",
    [
        ({"role_ids": [3, 4]}, {"role_ids": [3, 4]}),
        ({"role_ids": [4]}, {"role_ids": [4]}),
        ({"notification_message": "Hi"}, {"notification_message": "Hi"}),
        (
            {"role_ids": [4], "notification_message": "Hi"},
            {"role_ids": [4], "notification_message": "Hi"},
        ),
    ],
)
async def test_update_builds_data(kwargs, sent, tool_text):
    fake = FakeClient(response=CREATED)

    text = await tool_text("update_membership", fake, membership_id=40, **kwargs)

    assert fake.calls == [("update", 40, sent)]
    assert text.startswith("✅")
    assert "Membership #40 updated" in text
    assert "**Roles**: Project admin, Member" in text


async def test_update_response_without_roles(tool_text):
    fake = FakeClient(response={"id": 40})
    text = await tool_text("update_membership", fake, membership_id=40, role_ids=[4])
    assert "**Roles**" not in text


async def test_update_without_fields_is_rejected(tool_text):
    fake = FakeClient(response=CREATED)
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text("update_membership", fake, membership_id=40)
    assert str(caught.value) == (
        "Invalid input: Failed to update membership: no field to update: pass at "
        "least one of role_ids, notification_message"
    )
    assert fake.calls == []


async def test_update_has_no_single_role_id_parameter():
    # Called directly, as test_create_has_no_single_role_id_parameter.
    with pytest.raises(TypeError):
        await memberships.update_membership(membership_id=40, role_id=4)


async def test_update_schema_role_ids_optional_but_not_empty():
    params = (await mcp.get_tool("update_membership")).parameters
    assert params["required"] == ["membership_id"]
    assert "role_id" not in params["properties"]
    array, null = params["properties"]["role_ids"]["anyOf"]
    assert array["type"] == "array"
    assert array["minItems"] == 1
    assert array["items"] == {"type": "integer", "exclusiveMinimum": 0}
    assert null == {"type": "null"}


@pytest.mark.parametrize("role_ids", [[], [0], [-2]], ids=["empty", "zero", "negative"])
async def test_update_rejects_bad_role_ids_over_mcp(mcp_session, role_ids):
    fake = FakeClient(response=CREATED)
    async with mcp_session(fake) as client:
        result = await client.call_tool(
            "update_membership",
            {"membership_id": 40, "role_ids": role_ids},
            raise_on_error=False,
        )
    assert result.is_error
    assert "role_ids" in result.content[0].text
    assert fake.calls == []


# --- delete ------------------------------------------------------------------------


async def test_delete(tool_text):
    fake = FakeClient(response=True)
    text = await tool_text("delete_membership", fake, membership_id=31)
    assert fake.calls == [("delete", 31)]
    assert text.startswith("✅")
    assert "#31" in text


async def test_delete_not_confirmed(tool_text):
    fake = FakeClient(response=False)
    with pytest.raises(ToolError, match=r"^OpenProject error: ") as caught:
        await tool_text("delete_membership", fake, membership_id=31)
    assert fake.calls == [("delete", 31)]
    assert "#31" in str(caught.value)


# --- errors ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tool,arguments,message",
    [
        ("list_memberships", {}, "Failed to list memberships"),
        ("get_membership", {"membership_id": 1}, "Failed to get membership"),
        (
            "create_membership",
            {"project_id": 1, "user_id": 3, "role_ids": [4]},
            "Failed to create membership",
        ),
        (
            "update_membership",
            {"membership_id": 1, "role_ids": [4]},
            "Failed to update membership",
        ),
    ],
)
async def test_client_errors_become_error_messages(tool_text, tool, arguments, message):
    fake = FakeClient(error=OpenProjectAPIError(403, "denied"))
    with pytest.raises(ToolError, match=r"^Access denied: ") as caught:
        await tool_text(tool, fake, **arguments)
    assert message in str(caught.value)
    assert "denied" in str(caught.value)


async def test_delete_client_error_keeps_its_category(tool_text):
    fake = FakeClient(error=OpenProjectAPIError(403, "denied"))
    with pytest.raises(ToolError, match=r"^Access denied: ") as caught:
        await tool_text("delete_membership", fake, membership_id=1)
    assert "Failed to delete membership" in str(caught.value)
    assert "denied" in str(caught.value)


async def test_placeholder_users_are_not_labelled_as_users(tool_text):
    placeholder = member(77, "/api/v3/placeholder_users/12", title="Designer TBD")

    class _Fake:
        async def get_memberships(self, project_id=None, user_id=None):
            return {"_embedded": {"elements": [placeholder]}, "total": 1, "count": 1}

    text = await tool_text("list_memberships", _Fake(), project_id=98)
    assert "(Placeholder user ID: 12), membership ID: 77" in text


async def test_create_refuses_both_user_and_group(tool_text):
    calls = []

    class _Fake:
        async def create_membership(self, data):
            calls.append(data)
            return {}

    with pytest.raises(
        ToolError,
        match=r"^Invalid input: Failed to create membership: pass user_id or "
        r"group_id, not both$",
    ):
        await tool_text(
            "create_membership",
            _Fake(),
            project_id=1,
            role_ids=[3],
            user_id=7,
            group_id=9,
        )
    assert calls == []
