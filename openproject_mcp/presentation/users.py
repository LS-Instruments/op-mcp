"""The Markdown of the users and roles results (tools/users.py).

The text carries every fact the structured content carries (ADR 0006, #277
area 4):

- whether a user is an administrator, in the list as in get_user: "Admin:
  Yes", "Admin: No", or, for null, "not shown to this API key" (OpenProject
  tells admins only), so a user who isn't one and one the API key may not
  know about read differently;
- a login, status, createdAt or updatedAt OpenProject doesn't show the API
  key (null: it shows them to some keys only, results/users.py) the same
  way, "not shown to this API key", in the list as in get_user; get_user
  prints its Created and Updated lines either way;
- a role's kind as the published value, and what it means for a role that
  isn't a project role: "(ID: 7, kind: builtin) (OpenProject applies it
  itself)" in list_roles, under a heading that says these roles can't be
  given in a project membership, and "**Kind**: builtin (can't be given in
  a project membership; OpenProject applies it itself)" in get_role. A
  kind op-mcp couldn't find out (null) gets list_roles' role_kinds_unknown
  notice, and in get_role, which has no notices, "**Kind**: not found out
  (...)";
- in a list, the notices (list_roles' role_kinds_unknown among them), the
  safety limit's warning and the footer, which says when the list is whole
  ("Showing 1-3 of 3 users total: the whole list"; "1 user" for one, #418)
  and gives an empty page past the end its total, although both lists are
  read whole today and list_users sends no notice.

A null email prints as "N/A", as check_permissions prints it (#277 area 1,
decision 4): for another user it means hidden from the key, or none.
createdAt and updatedAt are printed from the timestamps in the form
OpenProject sends them (``sent_time``; #277, Q2). A list prints a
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
# A user's value OpenProject doesn't show the API key (null): whether they
# are an administrator (admins only), their login and status, and when the
# account was created and last changed (results/users.py).
NOT_SHOWN = "not shown to this API key"

# What a role's kind means (#196), shown next to the kind, which the text
# gives as its value: a note explains the kind rather than naming it again,
# in the words of Role.kind's description.
KIND_NOTES = {
    "project": "use it in role_ids of create_membership and update_membership",
    "global": "given outside any project",
    "builtin": "OpenProject applies it itself",
    "other": "for example a role for sharing one work package or a project query",
}
# What a role of any kind but project is: list_roles says it once, in the
# heading over those roles; get_role, which has no heading, next to the kind.
NOT_FOR_PROJECTS = "can't be given in a project membership"
# A role's kind when op-mcp couldn't find it out (kind null: the roles
# filters failed). list_roles says so in its role_kinds_unknown notice;
# get_role has no notices, so its Kind line does. Not a bare "unknown",
# which could read as a kind value.
KIND_NOT_FOUND_OUT = (
    "not found out (op-mcp couldn't tell whether it can be given in a "
    "project membership)"
)


def _or_na(value: str | None) -> str:
    return "N/A" if value is None else value


def _shown(value: str | None) -> str:
    """A value OpenProject shows some API keys only, or that this one isn't
    shown it (null)."""
    return NOT_SHOWN if value is None else value


def _admin(admin: bool | None) -> str:
    """Whether the user is an administrator: "Yes", "No", or that the API key
    isn't told (null)."""
    return NOT_SHOWN if admin is None else yes_no(admin)


def _user(user: UserItem) -> str:
    """A user as a list item."""
    text = f"- **{one_line(user.name)}** (ID: {user.id})\n"
    text += f"  Email: {_or_na(user.email)}\n"
    text += f"  Login: {_shown(user.login)}\n"
    text += f"  Status: {_shown(user.status)}\n"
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
    count = len(result.items)
    text = f"✅ **Found {count} {USER if count == 1 else USERS}:**\n\n"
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
    text += f"**Login**: {_shown(result.login)}\n"
    text += f"**Status**: {_shown(result.status)}\n"
    text += f"**Admin**: {_admin(result.admin)}\n"
    created, updated = result.created_at, result.updated_at
    text += f"**Created**: {NOT_SHOWN if created is None else sent_time(created)}\n"
    text += f"**Updated**: {NOT_SHOWN if updated is None else sent_time(updated)}\n"
    return text


def _kind_note(kind: str) -> str:
    """What a role's kind means, as get_role gives it: for a kind other than
    project, first that the role can't be given in a project membership."""
    if kind == "project":
        return KIND_NOTES[kind]
    return f"{NOT_FOR_PROJECTS}; {KIND_NOTES[kind]}"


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
        text += f"\n**Other roles** ({NOT_FOR_PROJECTS}):\n"
        text += "".join(_role_line(role) for role in others)
    return text + footer + notices_block(result.notices)


@render.register
def _(result: Role) -> str:
    text = f"✅ **Role #{result.id}**\n\n"
    text += f"**Name**: {result.name}\n"
    if result.kind is None:
        text += f"**Kind**: {KIND_NOT_FOUND_OUT}\n"
    else:
        text += f"**Kind**: {result.kind} ({_kind_note(result.kind)})\n"
    return text
