"""The Markdown of the users and roles results (tools/users.py).

The text carries every fact the structured content carries (ADR 0006, #277
area 4):

- whether a user is an administrator, in the list as in get_user: "Admin:
  Yes", "Admin: No", or, for null, "not shown to this API key" (OpenProject
  tells admins only), so a user who isn't one and one the API key may not
  know about read differently;
- a role's kind as the published value, and what it means for a role that
  isn't a project role: "(ID: 7, kind: builtin) (built-in: can't be given in
  a project)" in list_roles, "**Kind**: builtin (built-in: ...)" in get_role;
- in a list, the notices (list_roles' role_kinds_unknown among them), the
  safety limit's warning and the footer, which says when the list is whole
  ("Showing 1-3 of 3 users total: the whole list"; "1 user" for one, #418)
  and gives an empty page past the end its total, although both lists are
  read whole today and list_users sends no notice.

Another value OpenProject didn't send (null) prints as "N/A", as when the
key was missing; createdAt and updatedAt are printed from the timestamps in
the form OpenProject sends them (``sent_time``; #277, Q2). A list prints a
user's or a role's name on one line (#423); a detail prints it as sent.
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    notices_block,
    one_line,
    pagination_footer,
    sent_time,
    truncation_warning,
    yes_no,
)
from openproject_mcp.results.users import Role, RoleList, User, UserItem, UserList

USERS = "users"
USER = "user"
ROLES = "roles"
ROLE = "role"
# Whether a user is an administrator when OpenProject doesn't tell the API
# key (admin null): it tells admins only.
ADMIN_NOT_SHOWN = "not shown to this API key"

# Why a role can or can't be given in a project, by its kind (#196), shown
# next to it.
KIND_NOTES = {
    "project": "project role: use it in create_membership and update_membership",
    "global": "global role: not for project memberships",
    "builtin": "built-in: can't be given in a project",
    "other": "not a project role: can't be given in a project",
}


def _or_na(value: str | None) -> str:
    return "N/A" if value is None else value


def _admin(admin: bool | None) -> str:
    """Whether the user is an administrator: "Yes", "No", or that the API key
    isn't told (null)."""
    return ADMIN_NOT_SHOWN if admin is None else yes_no(admin)


def _user(user: UserItem) -> str:
    """A user as a list item."""
    text = f"- **{one_line(user.name)}** (ID: {user.id})\n"
    text += f"  Email: {_or_na(user.email)}\n"
    text += f"  Login: {_or_na(user.login)}\n"
    text += f"  Status: {_or_na(user.status)}\n"
    text += f"  Admin: {_admin(user.admin)}\n"
    return text + "\n"


@render.register
def _(result: UserList) -> str:
    footer = pagination_footer(result.page, USERS, say_complete=True, singular=USER)
    if not result.items:
        # An empty list, or an empty page of a longer one: the footer says
        # where the page is and how many users the list holds in all.
        head = "✅ No users on this page.\n" if footer else "No users found."
        return head + footer + notices_block(result.notices)
    text = f"✅ **Found {len(result.items)} user(s):**\n\n"
    text += truncation_warning(
        result.page, USERS, "Narrow the list with the status or name filters."
    )
    text += "".join(_user(user) for user in result.items)
    return text + footer + notices_block(result.notices)


@render.register
def _(result: User) -> str:
    text = f"✅ **User #{result.id}**\n\n"
    text += f"**Name**: {result.name}\n"
    text += f"**Email**: {_or_na(result.email)}\n"
    text += f"**Login**: {_or_na(result.login)}\n"
    text += f"**Status**: {_or_na(result.status)}\n"
    text += f"**Admin**: {_admin(result.admin)}\n"
    if result.created_at is not None:
        text += f"**Created**: {sent_time(result.created_at)}\n"
    if result.updated_at is not None:
        text += f"**Updated**: {sent_time(result.updated_at)}\n"
    return text


def _role_line(role: Role) -> str:
    """A role in the list, its name on one line (#423), with its ID and kind,
    and for a role that isn't a project role what its kind means. A role
    whose kind couldn't be found out (null) gets its ID alone: the notice
    says why."""
    line = f"- **{one_line(role.name)}** (ID: {role.id}"
    if role.kind is None:
        return f"{line})\n"
    line += f", kind: {role.kind})"
    if role.kind == "project":
        return f"{line}\n"
    return f"{line} ({KIND_NOTES[role.kind]})\n"


@render.register
def _(result: RoleList) -> str:
    footer = pagination_footer(result.page, ROLES, say_complete=True, singular=ROLE)
    if not result.items:
        # An empty list, or an empty page of a longer one, as for users.
        head = "✅ No roles on this page.\n" if footer else "No roles found."
        return head + footer + notices_block(result.notices)
    text = "✅ **Available Roles:**\n\n"
    text += truncation_warning(result.page, ROLES)
    if all(role.kind is None for role in result.items):
        text += "".join(_role_line(role) for role in result.items)
        return text + footer + notices_block(result.notices)
    project = [role for role in result.items if role.kind == "project"]
    others = [role for role in result.items if role.kind != "project"]
    text += (
        "**Project roles** (for role_ids in create_membership and update_membership):\n"
    )
    text += "".join(_role_line(role) for role in project)
    if not project:
        text += "- none visible to this API key\n"
    if others:
        text += "\n**Other roles** (can't be given in a project membership):\n"
        text += "".join(_role_line(role) for role in others)
    return text + footer + notices_block(result.notices)


@render.register
def _(result: Role) -> str:
    text = f"✅ **Role #{result.id}**\n\n"
    text += f"**Name**: {result.name}\n"
    if result.kind is not None:
        text += f"**Kind**: {result.kind} ({KIND_NOTES[result.kind]})\n"
    return text
