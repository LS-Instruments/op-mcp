"""The results of the users and roles tools (tools/users.py).

No hidden fields: the text prints only what the payload carries. A user's
createdAt and updatedAt are printed from the timestamps in the form
OpenProject sends them (#277, Q2).

What OpenProject shows of another user depends on the API key
(user_representer.rb and principal_representer.rb, the same on 15-18): the
ID and the name always; the login and the status to admins, to users who
may manage or create users, and to the user themself; the email address to
those who see the login and to users who may view email addresses; when the
account was created and last changed to admins and the user themself only;
whether the user is an administrator to admins only. What it doesn't show is null. The field names
are those of check_permissions' CurrentUser, which reports the API key's own
user with login, status and admin never null (#277, Q8 (a)).
"""

from datetime import datetime

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, ResultModel


class UserItem(ResultModel):
    """A user, as list_users shows them."""

    id: int = Field(
        description="User ID: what assignee_id, user_id and the other user "
        "parameters take."
    )
    name: str = Field(description="The user's name, as OpenProject shows it.")
    email: str | None = Field(
        description="Email address; null when the API key may not see it, or "
        "the user has none."
    )
    login: str | None = Field(
        description="Login name; null when the API key may not see it (only "
        "admins, users who may manage or create users, and the user themself "
        "do); empty for OpenProject's built-in System user."
    )
    status: str | None = Field(
        description="Account status: active, registered, locked or invited; "
        "null when the API key may not see it (as for login)."
    )
    admin: bool | None = Field(
        description="Whether the user is an administrator; null when the API "
        "key isn't an admin's: OpenProject tells only admins."
    )


class UserList(ResultModel):
    """The users list_users found."""

    items: list[UserItem] = Field(description="The users.")
    page: Page = Field(description="Where these users sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class User(UserItem):
    """A user, as get_user shows them: a list's fields and when the account
    was created and last changed."""

    created_at: datetime | None = Field(
        description="When the account was created; null when the API key may "
        "not see it (only admins and the user themself do)."
    )
    updated_at: datetime | None = Field(
        description="When the account last changed; null when the API key may "
        "not see it (as for created_at)."
    )


class Role(ResultModel):
    """A role, and whether it can be given in a project membership."""

    id: int = Field(
        description="Role ID: what create_membership and update_membership "
        "take in role_ids, for a project role."
    )
    name: str = Field(description="The role's name.")
    kind: str | None = Field(
        description="Whether it can be given in a project membership: project "
        "(it can), global (a global role, given outside projects), builtin "
        '(OpenProject applies it itself: "Non member", "Anonymous") or other '
        "(not a project role, such as a role for sharing one work package); "
        "null when op-mcp couldn't find out. New kinds may be added."
    )


class RoleList(ResultModel):
    """The roles defined in OpenProject: the project roles first, then the
    others."""

    items: list[Role] = Field(
        description="The roles: those of kind project first, then the others."
    )
    page: Page = Field(description="Where these roles sit in the whole list.")
    notices: list[Notice] = Field(
        description="What to know about this answer. Codes: role_kinds_unknown "
        "(op-mcp couldn't find out which roles are project roles: every kind "
        "is null)."
    )
