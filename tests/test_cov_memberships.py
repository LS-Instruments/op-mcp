"""Unit tests for the membership tools (openproject_mcp/tools/memberships.py).

Network-free: the tools are called over MCP with a fake client (tool_text,
mcp_session).
"""

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.mapping.base import UNDISCLOSED
from openproject_mcp.presentation import render
from openproject_mcp.results import Notice, Page, Ref
from openproject_mcp.results.memberships import MembershipItem, MembershipList
from openproject_mcp.server import mcp
from openproject_mcp.tools import memberships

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
    assert "- **Ada Lovelace** (member ID: 3, kind: user), membership ID: 31\n" in text
    assert "- **Optics team** (member ID: 9, kind: group), membership ID: 32\n" in text
    assert text.count("  Project: CS Tasks (ID: 98)\n") == 2
    assert "  Roles: Project admin (ID: 3), Member (ID: 4)\n" in text
    assert "  Roles: Reader (ID: 5)\n" in text
    assert "⚠️" not in text


async def test_list_entry_layout(tool_text):
    fake = FakeClient(response=collection([MEMBER_LINKS]))
    text = await tool_text("list_memberships", fake)
    assert text.endswith(
        "- **Ada Lovelace** (member ID: 3, kind: user), membership ID: 31\n"
        "  Project: CS Tasks (ID: 98)\n"
        "  Roles: Project admin (ID: 3), Member (ID: 4)\n\n"
        "\n📄 **Pagination**: Showing 1-1 of 1 membership total: the whole list\n"
    )


async def test_list_by_project_still_shows_the_project(tool_text):
    """A project's members (formerly list_project_members): filter sent, project kept."""
    fake = FakeClient(response=collection([MEMBER_LINKS, GROUP_MEMBER]))

    text = await tool_text("list_memberships", fake, project_id=98)

    assert fake.calls == [("list", 98, None)]
    assert text.count("Project: CS Tasks (ID: 98)") == 2
    assert "(member ID: 9, kind: group), membership ID: 32\n" in text
    assert "Roles: Project admin (ID: 3), Member (ID: 4)" in text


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


def _without(membership, *path):
    """``membership`` without the key at ``path`` (a key of ``_links``, or a
    top-level one)."""
    copy = {**membership, "_links": dict(membership["_links"])}
    *parents, key = path
    del (copy["_links"] if parents else copy)[key]
    return copy


# Answers without something OpenProject 15-18 always send (#277, Q6 (a)):
# the ID, the member (with an href), the project link (its href is null for a
# global membership, but the link is there), the roles, the timestamps.
UNREADABLE = {
    "no links": {"id": 1},
    "no ID": _without(MEMBER_LINKS, "id"),
    "no principal": _without(MEMBER_LINKS, "_links", "principal"),
    "no principal href": {
        **MEMBER_LINKS,
        "_links": {
            **MEMBER_LINKS["_links"],
            "principal": {"title": "Ghost", "href": None},
        },
    },
    "no project link": _without(MEMBER_LINKS, "_links", "project"),
    "no roles": _without(MEMBER_LINKS, "_links", "roles"),
    "no createdAt": _without(MEMBER_LINKS, "createdAt"),
}


@pytest.mark.parametrize("answer", UNREADABLE.values(), ids=UNREADABLE)
async def test_a_membership_op_mcp_cant_read_is_an_internal_error(tool_text, answer):
    """An answer without what OpenProject always sends is op-mcp's to report,
    not a success built from placeholders ("Unknown", "?") (#277, Q6)."""
    with pytest.raises(ToolError, match=r"^Internal error: "):
        await tool_text("get_membership", FakeClient(response=answer), membership_id=31)
    if answer is not UNREADABLE["no createdAt"]:  # a list item has no timestamps
        with pytest.raises(ToolError, match=r"^Internal error: "):
            await tool_text(
                "list_memberships", FakeClient(response=collection([answer]))
            )


async def test_list_ids_tolerate_trailing_slash(tool_text):
    trailing = member(7, "/api/v3/groups/9/", title="Optics team")
    trailing["_links"]["project"]["href"] = "/api/v3/projects/98/"
    fake = FakeClient(response=collection([trailing]))
    text = await tool_text("list_memberships", fake)
    assert "(member ID: 9, kind: group), membership ID: 7" in text
    assert "Project: CS Tasks (ID: 98)" in text


@pytest.mark.parametrize(
    "href, label",
    [
        ("/api/v3/users/5", "member ID: 5, kind: user"),
        ("/api/v3/groups/5", "member ID: 5, kind: group"),
        ("/api/v3/placeholder_users/5", "member ID: 5, kind: placeholder_user"),
        # An instance served under a path that names another kind.
        ("/groups/op/api/v3/users/5", "member ID: 5, kind: user"),
        (
            "https://host.example/placeholder_users/api/v3/users/5",
            "member ID: 5, kind: user",
        ),
        ("/users/op/api/v3/groups/5", "member ID: 5, kind: group"),
        # An unknown segment keeps the fallback.
        ("/api/v3/principals/5", "member ID: 5, kind: user"),
    ],
)
async def test_list_member_kind_comes_from_the_segment_before_the_id(
    tool_text, href, label
):
    fake = FakeClient(response=collection([member(7, href)]))
    text = await tool_text("list_memberships", fake)
    assert f"- **Someone** ({label}), membership ID: 7\n" in text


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
    assert "**Project**: CS Tasks (ID: 98)" in text
    assert "**Member**: Ada Lovelace (ID: 3, kind: user)" in text
    assert "**Roles**: Project admin (ID: 3), Member (ID: 4)" in text
    assert "**Created**: 2026-10-01T08:00:00.431Z" in text
    assert "**Updated**: 2026-11-02T09:30:00.120Z" in text


async def test_get_a_global_membership(tool_text):
    """A global membership (global roles, outside projects; admins only) has a
    project link with a null href: no project, which the text says, not an
    unknown one (#277 area 4, decision 3 (b))."""
    answer = {
        **MEMBER_LINKS,
        "_links": {**MEMBER_LINKS["_links"], "project": {"href": None}},
    }
    text = await tool_text(
        "get_membership", FakeClient(response=answer), membership_id=31
    )
    assert "**Project**: none (a global membership, outside any project)\n" in text
    assert "Unknown" not in text


async def test_a_name_openproject_did_not_send_prints_as_unknown(tool_text):
    """A link without a title, or the undisclosed URN, has no name: the text
    prints "Unknown", and "?" for an ID it doesn't have (the module
    docstring). The parity check skips null leaves, so this test guards it."""
    answer = {
        **MEMBER_LINKS,
        "_links": {
            **MEMBER_LINKS["_links"],
            "principal": {"href": UNDISCLOSED, "title": "Undisclosed"},
            "project": {"href": "/api/v3/projects/98"},
            "roles": [{"href": "/api/v3/roles/4"}],
        },
    }
    text = await tool_text(
        "get_membership", FakeClient(response=answer), membership_id=31
    )
    assert "**Project**: Unknown (ID: 98)\n" in text
    assert "**Member**: Unknown (ID: ?, kind: user)\n" in text
    assert "**Roles**: Unknown (ID: 4)\n" in text
    text = await tool_text(
        "list_memberships", FakeClient(response=collection([answer]))
    )
    assert "- **Unknown** (member ID: ?, kind: user), membership ID: 31\n" in text
    assert "  Project: Unknown (ID: 98)\n" in text
    assert "  Roles: Unknown (ID: 4)\n" in text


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
    assert "**Project**: CS Tasks (ID: 98)" in text
    assert "**Member**: Ada Lovelace (ID: 3, kind: user)" in text
    assert "**Roles**: Project admin (ID: 3), Member (ID: 4)" in text


async def test_create_sends_role_ids_only(tool_text):
    fake = FakeClient(response=CREATED)
    await tool_text("create_membership", fake, project_id=98, user_id=3, role_ids=[5])
    ((_, data),) = fake.calls
    assert data["role_ids"] == [5]
    assert "role_id" not in data


@pytest.mark.parametrize(
    "answer", [{"id": 41}, _without({**CREATED, "id": 41}, "_links", "roles")]
)
async def test_an_unreadable_create_answer_says_the_member_was_added(tool_text, answer):
    """OpenProject added the member but op-mcp can't read its answer: the
    error says so, so that a retry doesn't add it again (#277, Q6)."""
    fake = FakeClient(response=answer)
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "create_membership", fake, project_id=98, user_id=3, role_ids=[4]
        )
    message = str(caught.value)
    assert message.startswith(
        "Internal error: OpenProject added user #3 to project #98 as membership "
        "#41, but op-mcp couldn't read its answer ("
    )
    assert message.endswith(
        "Check it with get_membership (membership_id=41) before retrying."
    )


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
    assert "**Roles**: Project admin (ID: 3), Member (ID: 4)" in text


@pytest.mark.parametrize("answer", [{"id": 40}, _without(CREATED, "updatedAt")])
async def test_an_unreadable_update_answer_says_the_change_was_made(tool_text, answer):
    fake = FakeClient(response=answer)
    with pytest.raises(ToolError) as caught:
        await tool_text("update_membership", fake, membership_id=40, role_ids=[4])
    message = str(caught.value)
    assert message.startswith(
        "Internal error: OpenProject updated membership #40, but op-mcp "
        "couldn't read its answer ("
    )
    assert message.endswith(
        "Check it with get_membership (membership_id=40) before retrying."
    )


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
    assert "(member ID: 12, kind: placeholder_user), membership ID: 77" in text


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


# --- the result models (ADR 0002, #277) and their text (ADR 0006) -------------------
#
# The text states every fact the structured content gives (#277 area 4's
# parity text pull request): the member's, the project's and the roles' IDs,
# the member's kind as its value, a global membership as global, a write's
# member, project and times, and the list's footer, notices and warning.

# A global membership (global roles, outside projects; admins only): its
# project link has a null href, and a write's answer embeds no project.
GLOBAL_MEMBER = {
    **MEMBER_LINKS,
    "id": 34,
    "_links": {
        **MEMBER_LINKS["_links"],
        "project": {"href": None},
        "roles": [{"href": "/api/v3/roles/11", "title": "Staff manager"}],
    },
}
# Names with a line break: a list prints them on one line (#423).
BROKEN_NAMES = {
    **MEMBER_LINKS,
    "id": 35,
    "_links": {
        **MEMBER_LINKS["_links"],
        "principal": {"href": "/api/v3/users/3", "title": "Ada\nLovelace"},
        "roles": [{"href": "/api/v3/roles/3", "title": "Project\nadmin"}],
    },
}
PLACEHOLDER = member(77, "/api/v3/placeholder_users/12", title="Designer TBD")
GROUP_CREATED = {
    **CREATED,
    "id": 42,
    "_links": {
        **CREATED["_links"],
        "principal": {"href": "/api/v3/groups/9", "title": "Optics team"},
        "roles": [{"href": "/api/v3/roles/5", "title": "Reader"}],
    },
    "_embedded": {
        **CREATED["_embedded"],
        "principal": {"_type": "Group", "id": 9, "name": "Optics team"},
        "roles": [{"_type": "Role", "id": 5, "name": "Reader"}],
    },
}
GLOBAL_CREATED = {
    **GLOBAL_MEMBER,
    "id": 43,
    "_embedded": {
        "principal": CREATED["_embedded"]["principal"],
        "roles": [{"_type": "Role", "id": 11, "name": "Staff manager"}],
    },
}

ADA_ITEM = (
    "- **Ada Lovelace** (member ID: 3, kind: user), membership ID: 31\n"
    "  Project: CS Tasks (ID: 98)\n"
    "  Roles: Project admin (ID: 3), Member (ID: 4)\n\n"
)
GROUP_ITEM = (
    "- **Optics team** (member ID: 9, kind: group), membership ID: 32\n"
    "  Project: CS Tasks (ID: 98)\n"
    "  Roles: Reader (ID: 5)\n\n"
)
PLACEHOLDER_ITEM = (
    "- **Designer TBD** (member ID: 12, kind: placeholder_user), membership ID: 77\n"
    "  Project: CS Tasks (ID: 98)\n"
    "  Roles: Member (ID: 4)\n\n"
)
GLOBAL_ITEM = (
    "- **Ada Lovelace** (member ID: 3, kind: user), membership ID: 34\n"
    "  Project: none (a global membership, outside any project)\n"
    "  Roles: Staff manager (ID: 11)\n\n"
)


@pytest.mark.parametrize(
    "elements, items",
    [
        (
            [MEMBER_LINKS, GROUP_MEMBER, PLACEHOLDER],
            [ADA_ITEM, GROUP_ITEM, PLACEHOLDER_ITEM],
        ),
        ([GLOBAL_MEMBER, MEMBER_LINKS], [GLOBAL_ITEM, ADA_ITEM]),
        (
            [BROKEN_NAMES],
            [
                "- **Ada Lovelace** (member ID: 3, kind: user), membership ID: 35\n"
                "  Project: CS Tasks (ID: 98)\n"
                "  Roles: Project admin (ID: 3)\n\n"
            ],
        ),
    ],
    ids=["users and groups", "global", "line breaks"],
)
async def test_the_list_text_states_every_fact(tool_text, elements, items):
    text = await tool_text(
        "list_memberships", FakeClient(response=collection(elements))
    )
    count = len(elements)
    noun = "membership" if count == 1 else "memberships"
    assert text == (
        f"✅ **Found {count} membership(s):**\n\n"
        + "".join(items)
        + f"\n📄 **Pagination**: Showing 1-{count} of {count} {noun} total: "
        "the whole list\n"
    )


async def test_a_cut_membership_list_gives_the_total(tool_text):
    fake = FakeClient(response=collection([MEMBER_LINKS], total=3455))
    text = await tool_text("list_memberships", fake)
    assert text == (
        "✅ **Found 1 membership(s):**\n\n"
        "⚠️ Showing 1 of 3455 memberships: the list was cut at the safety limit. "
        "Filter by project_id or user_id.\n\n"
        + ADA_ITEM
        + "\n📄 **Pagination**: Showing 1-1 of 3455 memberships total\n"
    )


def _page(**fields):
    """A first page that holds the whole list of one, with ``fields``
    changed."""
    page = {
        "offset": 0,
        "count": 1,
        "total": 1,
        "total_exact": True,
        "next_offset": None,
        "truncated": False,
    }
    return Page(**{**page, **fields})


ITEM = MembershipItem(
    id=31,
    member=Ref(id=3, name="Ada Lovelace"),
    member_kind="user",
    project=Ref(id=98, name="CS Tasks"),
    roles=[Ref(id=3, name="Project admin"), Ref(id=4, name="Member")],
)


def test_a_membership_list_prints_its_notices():
    notice = Notice(code="x", field=None, message="Only some are listed.")
    text = render(MembershipList(items=[ITEM], page=_page(), notices=[notice]))
    assert text == (
        "✅ **Found 1 membership(s):**\n\n"
        + ADA_ITEM
        + "\n📄 **Pagination**: Showing 1-1 of 1 membership total: the whole list\n"
        "\n⚠️ Only some are listed.\n"
    )


def test_a_page_of_memberships_past_the_end_gives_the_total():
    page = _page(offset=40, count=0, total=3)
    assert render(MembershipList(items=[], page=page, notices=[])) == (
        "✅ No memberships on this page.\n"
        "\n📄 **Pagination**: offset 40 is past the end (3 memberships total)\n"
    )


def _lines(project, member, roles, created, updated):
    return (
        f"**Project**: {project}\n**Member**: {member}\n**Roles**: {roles}\n"
        f"**Created**: {created}\n**Updated**: {updated}\n"
    )


ADA_LINES = _lines(
    "CS Tasks (ID: 98)",
    "Ada Lovelace (ID: 3, kind: user)",
    "Project admin (ID: 3), Member (ID: 4)",
    "2026-10-01T08:00:00.431Z",
    "2026-11-02T09:30:00.120Z",
)
CREATED_LINES = _lines(
    "CS Tasks (ID: 98)",
    "Ada Lovelace (ID: 3, kind: user)",
    "Project admin (ID: 3), Member (ID: 4)",
    "2026-12-01T14:02:11.250Z",
    "2026-12-01T14:02:11.253Z",
)
GROUP_CREATED_LINES = _lines(
    "CS Tasks (ID: 98)",
    "Optics team (ID: 9, kind: group)",
    "Reader (ID: 5)",
    "2026-12-01T14:02:11.250Z",
    "2026-12-01T14:02:11.253Z",
)
# A global membership's project is null: the text says it is a global one,
# not an unknown project (#277 area 4, decision 3 (b)). The parity check
# skips null leaves, so this test guards it.
GLOBAL_LINES = _lines(
    "none (a global membership, outside any project)",
    "Ada Lovelace (ID: 3, kind: user)",
    "Staff manager (ID: 11)",
    "2026-10-01T08:00:00.431Z",
    "2026-11-02T09:30:00.120Z",
)


@pytest.mark.parametrize(
    "answer, lines",
    [
        (MEMBER_LINKS, ADA_LINES),
        (
            GROUP_MEMBER,
            _lines(
                "CS Tasks (ID: 98)",
                "Optics team (ID: 9, kind: group)",
                "Reader (ID: 5)",
                "2026-10-03T10:15:42.007Z",
                "2026-10-03T10:15:42.009Z",
            ),
        ),
        (GLOBAL_MEMBER, GLOBAL_LINES),
        (
            BROKEN_NAMES,
            _lines(
                "CS Tasks (ID: 98)",
                "Ada\nLovelace (ID: 3, kind: user)",
                "Project\nadmin (ID: 3)",
                "2026-10-01T08:00:00.431Z",
                "2026-11-02T09:30:00.120Z",
            ),
        ),
        (
            PLACEHOLDER,
            _lines(
                "CS Tasks (ID: 98)",
                "Designer TBD (ID: 12, kind: placeholder_user)",
                "Member (ID: 4)",
                "2026-10-05T07:00:00.000Z",
                "2026-10-05T07:00:00.000Z",
            ),
        ),
        (CREATED, CREATED_LINES),
    ],
    ids=["user", "group", "global", "line breaks", "placeholder user", "embedded"],
)
async def test_the_detail_text_states_every_fact(tool_text, answer, lines):
    fake = FakeClient(response=answer)
    text = await tool_text("get_membership", fake, membership_id=answer["id"])
    assert text == f"✅ **Membership #{answer['id']}**\n\n" + lines


@pytest.mark.parametrize(
    "answer, principal, lines",
    [
        (CREATED, {"user_id": 3}, CREATED_LINES),
        (GROUP_CREATED, {"group_id": 9}, GROUP_CREATED_LINES),
        (GLOBAL_CREATED, {"user_id": 3}, GLOBAL_LINES),
    ],
    ids=["user", "group", "global"],
)
async def test_the_create_text_gives_the_membership(
    tool_text, answer, principal, lines
):
    fake = FakeClient(response=answer)
    text = await tool_text(
        "create_membership", fake, project_id=98, role_ids=[4], **principal
    )
    assert text == (
        f"✅ Membership created successfully!\n\n**ID**: #{answer['id']}\n" + lines
    )


@pytest.mark.parametrize(
    "answer, lines",
    [(CREATED, CREATED_LINES), (GROUP_CREATED, GROUP_CREATED_LINES)],
    ids=["user", "group"],
)
async def test_the_update_text_gives_the_membership(tool_text, answer, lines):
    """The confirmation gives the member, the project and the times too, as
    get_membership does, not the roles' names alone."""
    fake = FakeClient(response=answer)
    text = await tool_text(
        "update_membership", fake, membership_id=answer["id"], role_ids=[4]
    )
    assert text == (f"✅ Membership #{answer['id']} updated successfully!\n\n" + lines)


async def test_the_delete_text_names_the_membership(tool_text):
    text = await tool_text(
        "delete_membership", FakeClient(response=True), membership_id=31
    )
    assert text == "✅ Membership #31 deleted successfully"


MEMBER_LINKS_DATA = {
    "id": 31,
    "member": {"id": 3, "name": "Ada Lovelace"},
    "member_kind": "user",
    "project": {"id": 98, "name": "CS Tasks"},
    "roles": [{"id": 3, "name": "Project admin"}, {"id": 4, "name": "Member"}],
}


async def test_a_list_publishes_each_member_and_its_kind(call_tool):
    fake = FakeClient(response=collection([MEMBER_LINKS, GROUP_MEMBER, GLOBAL_MEMBER]))
    result = await call_tool("list_memberships", {"user_id": 3}, fake)
    data = result.structured_content
    assert data["items"] == [
        MEMBER_LINKS_DATA,
        {
            "id": 32,
            "member": {"id": 9, "name": "Optics team"},
            "member_kind": "group",
            "project": {"id": 98, "name": "CS Tasks"},
            "roles": [{"id": 5, "name": "Reader"}],
        },
        {
            **MEMBER_LINKS_DATA,
            "id": 34,
            "project": None,
            "roles": [{"id": 11, "name": "Staff manager"}],
        },
    ]
    assert data["page"] == {
        "offset": 0,
        "count": 3,
        "total": 3,
        "total_exact": True,
        "next_offset": None,
        "truncated": False,
    }
    assert data["notices"] == []


async def test_a_cut_list_says_so(call_tool):
    fake = FakeClient(response=collection([MEMBER_LINKS], total=3455))
    result = await call_tool("list_memberships", {}, fake)
    page = result.structured_content["page"]
    assert (page["count"], page["total"], page["truncated"]) == (1, 3455, True)


async def test_a_placeholder_user_is_published_as_one(call_tool):
    fake = FakeClient(response=collection([PLACEHOLDER]))
    result = await call_tool("list_memberships", {}, fake)
    (item,) = result.structured_content["items"]
    assert (item["member"], item["member_kind"]) == (
        {"id": 12, "name": "Designer TBD"},
        "placeholder_user",
    )


TIMES = {
    "created_at": "2026-10-01T08:00:00.431000Z",
    "updated_at": "2026-11-02T09:30:00.120000Z",
}


async def test_get_publishes_the_membership(call_tool):
    fake = FakeClient(response=MEMBER_LINKS)
    result = await call_tool("get_membership", {"membership_id": 31}, fake)
    assert result.structured_content == {**MEMBER_LINKS_DATA, **TIMES}


async def test_create_and_update_publish_the_stored_membership(call_tool):
    stored = {
        **MEMBER_LINKS_DATA,
        "id": 40,
        "created_at": "2026-12-01T14:02:11.250000Z",
        "updated_at": "2026-12-01T14:02:11.253000Z",
    }
    created = await call_tool(
        "create_membership",
        {"project_id": 98, "user_id": 3, "role_ids": [3, 4]},
        FakeClient(response=CREATED),
    )
    assert created.structured_content == stored
    updated = await call_tool(
        "update_membership",
        {"membership_id": 40, "role_ids": [3, 4]},
        FakeClient(response=CREATED),
    )
    assert updated.structured_content == stored


async def test_delete_publishes_the_id(call_tool):
    result = await call_tool(
        "delete_membership", {"membership_id": 31}, FakeClient(response=True)
    )
    assert result.structured_content == {"id": 31}
