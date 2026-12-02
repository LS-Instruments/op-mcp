"""Unit tests for the membership tools (openproject_mcp/tools/memberships.py). Network-free."""

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.tools import memberships

MEMBER_LINKS = {
    "id": 31,
    "createdAt": "2026-10-01T08:00:00Z",
    "updatedAt": "2026-11-02T09:30:00Z",
    "_links": {
        "principal": {"href": "/api/v3/users/3", "title": "Ada Lovelace"},
        "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
        "roles": [
            {"href": "/api/v3/roles/3", "title": "Project admin"},
            {"href": "/api/v3/roles/4", "title": "Member"},
        ],
    },
}

GROUP_MEMBER = {
    "id": 32,
    "_links": {
        "principal": {"href": "/api/v3/groups/9", "title": "Optics team"},
        "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
        "roles": [],
    },
}

CREATED = {
    "id": 40,
    "_embedded": {
        "project": {"id": 98, "name": "CS Tasks"},
        "principal": {"id": 3, "name": "Ada Lovelace"},
        "roles": [{"id": 3, "name": "Project admin"}, {"id": 4, "name": "Member"}],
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


@pytest.fixture
def use(monkeypatch):
    def install(**kwargs):
        fake = FakeClient(**kwargs)
        monkeypatch.setattr(memberships, "get_client", lambda: fake)
        return fake

    return install


def collection(elements, total=None):
    return {
        "total": len(elements) if total is None else total,
        "count": len(elements),
        "_embedded": {"elements": elements},
    }


# --- list --------------------------------------------------------------------------


async def test_list_all_shows_principal_project_and_roles(use):
    fake = use(response=collection([MEMBER_LINKS, GROUP_MEMBER]))

    text = await memberships.list_memberships.fn()

    assert fake.calls == [("list", None, None)]
    assert text.startswith("✅ **Found 2 membership(s):**")
    assert "- **Ada Lovelace** (User ID: 3)" in text
    assert "- **Optics team** (User ID: 9)" in text
    assert text.count("Project: CS Tasks") == 2
    assert "Roles: Project admin, Member" in text
    assert text.count("Roles:") == 1  # the group has no roles listed
    assert "⚠️" not in text


async def test_list_by_project_omits_project_line(use):
    fake = use(response=collection([MEMBER_LINKS]))

    text = await memberships.list_memberships.fn(project_id=98, user_id=3)

    assert fake.calls == [("list", 98, 3)]
    assert "Project:" not in text
    assert "Roles: Project admin, Member" in text


async def test_list_member_without_links(use):
    use(response=collection([{"id": 1}]))
    text = await memberships.list_memberships.fn()
    assert "- **Unknown** (User ID: N/A)" in text
    assert "Project: Unknown" in text


@pytest.mark.parametrize("response", [{}, collection([])])
async def test_list_empty(use, response):
    use(response=response)
    assert (
        await memberships.list_memberships.fn(project_id=1) == "No memberships found."
    )


async def test_list_warns_when_truncated(use):
    use(response=collection([MEMBER_LINKS], total=3455))
    text = await memberships.list_memberships.fn()
    assert "⚠️ Showing 1 of 3455 memberships" in text
    assert "Filter by project_id or user_id." in text


# --- get ---------------------------------------------------------------------------


async def test_get_shows_all_details(use):
    fake = use(response=MEMBER_LINKS)

    text = await memberships.get_membership.fn(membership_id=31)

    assert fake.calls == [("get", 31)]
    assert text.startswith("✅ **Membership #31**")
    assert "**Project**: CS Tasks" in text
    assert "**User/Group**: Ada Lovelace" in text
    assert "**Roles**: Project admin, Member" in text
    assert "**Created**: 2026-10-01T08:00:00Z" in text
    assert "**Updated**: 2026-11-02T09:30:00Z" in text


async def test_get_minimal(use):
    use(response={"id": 5})
    text = await memberships.get_membership.fn(membership_id=5)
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
            {"group_id": 9, "role_id": 4},
            {"project_id": 98, "group_id": 9, "role_id": 4},
        ),
        # user wins over group, role_ids over role_id
        (
            {"user_id": 3, "group_id": 9, "role_ids": [3], "role_id": 4},
            {"project_id": 98, "user_id": 3, "role_ids": [3]},
        ),
        (
            {"user_id": 3, "role_id": 4, "notification_message": "Welcome!"},
            {
                "project_id": 98,
                "user_id": 3,
                "role_id": 4,
                "notification_message": "Welcome!",
            },
        ),
    ],
)
async def test_create_builds_data(use, kwargs, sent):
    fake = use(response=CREATED)

    text = await memberships.create_membership.fn(project_id=98, **kwargs)

    assert fake.calls == [("create", sent)]
    assert text.startswith("✅")
    assert "**ID**: #40" in text
    assert "**Project**: CS Tasks" in text
    assert "**User/Group**: Ada Lovelace" in text
    assert "**Roles**: Project admin, Member" in text


async def test_create_minimal_response(use):
    use(response={"id": 41})
    text = await memberships.create_membership.fn(project_id=98, user_id=3, role_id=4)
    assert "**ID**: #41" in text
    assert "**Project**" not in text and "**Roles**" not in text


@pytest.mark.parametrize(
    "kwargs,message",
    [
        ({"role_id": 4}, "Either user_id or group_id is required"),
        ({"user_id": 3}, "Either role_ids or role_id is required"),
        ({"group_id": 9, "role_ids": []}, "Either role_ids or role_id is required"),
    ],
)
async def test_create_rejects_missing_principal_or_role(use, kwargs, message):
    fake = use(response=CREATED)
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await memberships.create_membership.fn(project_id=98, **kwargs)
    assert message in str(caught.value)
    assert fake.calls == []


# --- update ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs,sent",
    [
        ({"role_ids": [3, 4]}, {"role_ids": [3, 4]}),
        ({"role_id": 4}, {"role_id": 4}),
        ({"role_ids": [3], "role_id": 4}, {"role_ids": [3]}),
        ({"notification_message": "Hi"}, {"notification_message": "Hi"}),
    ],
)
async def test_update_builds_data(use, kwargs, sent):
    fake = use(response=CREATED)

    text = await memberships.update_membership.fn(membership_id=40, **kwargs)

    assert fake.calls == [("update", 40, sent)]
    assert text.startswith("✅")
    assert "Membership #40 updated" in text
    assert "**Roles**: Project admin, Member" in text


async def test_update_response_without_roles(use):
    use(response={"id": 40})
    text = await memberships.update_membership.fn(membership_id=40, role_id=4)
    assert "**Roles**" not in text


async def test_update_without_fields_is_rejected(use):
    fake = use(response=CREATED)
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await memberships.update_membership.fn(membership_id=40)
    assert "No fields provided" in str(caught.value)
    assert fake.calls == []


# --- delete ------------------------------------------------------------------------


async def test_delete(use):
    fake = use(response=True)
    text = await memberships.delete_membership.fn(membership_id=31)
    assert fake.calls == [("delete", 31)]
    assert text.startswith("✅")
    assert "#31" in text


async def test_delete_not_confirmed(use):
    fake = use(response=False)
    with pytest.raises(ToolError, match=r"^OpenProject error: ") as caught:
        await memberships.delete_membership.fn(membership_id=31)
    assert fake.calls == [("delete", 31)]
    assert "#31" in str(caught.value)


# --- errors ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "call,message",
    [
        (lambda: memberships.list_memberships.fn(), "Failed to list memberships"),
        (
            lambda: memberships.get_membership.fn(membership_id=1),
            "Failed to get membership",
        ),
        (
            lambda: memberships.create_membership.fn(
                project_id=1, user_id=3, role_id=4
            ),
            "Failed to create membership",
        ),
        (
            lambda: memberships.update_membership.fn(membership_id=1, role_id=4),
            "Failed to update membership",
        ),
    ],
)
async def test_client_errors_become_error_messages(use, call, message):
    use(error=OpenProjectAPIError(403, "denied"))
    with pytest.raises(ToolError, match=r"^Access denied: ") as caught:
        await call()
    assert message in str(caught.value)
    assert "denied" in str(caught.value)


async def test_delete_client_error_keeps_its_category(use):
    # KNOWN FAILURE (production, #139): delete_membership's catch-all raises
    # failure(OPENPROJECT_ERROR, ...) for every exception instead of
    # tool_error(e, ...), so a 403 comes out as "OpenProject error" rather than
    # "Access denied" (likewise 404 -> not "Not found", transport -> not
    # "Connection failed"). Left failing on purpose; do not relax the category.
    use(error=OpenProjectAPIError(403, "denied"))
    with pytest.raises(ToolError, match=r"^Access denied: ") as caught:
        await memberships.delete_membership.fn(membership_id=1)
    assert "Failed to delete membership" in str(caught.value)
    assert "denied" in str(caught.value)
