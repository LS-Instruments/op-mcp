"""The Markdown of the users and roles results (tools/users.py).

The text is the one the tools wrote before they returned result models,
byte for byte (ADR 0002, part 6): ``tests/test_cov_users.py`` and
``tests/contract/test_contract.py`` compare it with ``utils.formatting``'s
users and roles formatters. What it doesn't say yet that the structured
content carries, the parity check lists in ``tests/parity_lists.py``
(GAPS), for the area's parity text pull request (ADR 0006, Q7, as amended
by ADR 0008).

A value OpenProject didn't send (null) prints as "N/A", as when the key was
missing; createdAt and updatedAt are printed from the timestamps in the form
OpenProject sends them (``sent_time``; #277, Q2). A list prints a user's or
a role's name on one line (#423); a detail prints it as sent.
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    one_line,
    sent_time,
    truncation_warning,
    yes_no,
)
from openproject_mcp.results.users import Role, RoleList, User, UserItem, UserList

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


def _user(user: UserItem) -> str:
    """A user as a list item."""
    text = f"- **{one_line(user.name)}** (ID: {user.id})\n"
    text += f"  Email: {_or_na(user.email)}\n"
    text += f"  Login: {_or_na(user.login)}\n"
    text += f"  Status: {_or_na(user.status)}\n"
    if user.admin:
        text += "  ✓ Administrator\n"
    return text + "\n"


@render.register
def _(result: UserList) -> str:
    if not result.items:
        return "No users found."
    text = f"✅ **Found {len(result.items)} user(s):**\n\n"
    text += truncation_warning(
        result.page, "users", "Narrow the list with the status or name filters."
    )
    return text + "".join(_user(user) for user in result.items)


@render.register
def _(result: User) -> str:
    text = f"✅ **User #{result.id}**\n\n"
    text += f"**Name**: {result.name}\n"
    text += f"**Email**: {_or_na(result.email)}\n"
    text += f"**Login**: {_or_na(result.login)}\n"
    text += f"**Status**: {_or_na(result.status)}\n"
    text += f"**Admin**: {yes_no(result.admin)}\n"
    if result.created_at is not None:
        text += f"**Created**: {sent_time(result.created_at)}\n"
    if result.updated_at is not None:
        text += f"**Updated**: {sent_time(result.updated_at)}\n"
    return text


def _role_line(role: Role, note: str | None = None) -> str:
    """A role in the list, its name on one line (#423)."""
    line = f"- **{one_line(role.name)}** (ID: {role.id})"
    return f"{line} ({note})\n" if note else f"{line}\n"


@render.register
def _(result: RoleList) -> str:
    if not result.items:
        return "No roles found."
    text = "✅ **Available Roles:**\n\n"
    text += "".join(f"({notice.message})\n\n" for notice in result.notices)
    if all(role.kind is None for role in result.items):
        return text + "".join(_role_line(role) for role in result.items)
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
        for role in others:
            text += _role_line(role, KIND_NOTES[role.kind or "other"])
    return text


@render.register
def _(result: Role) -> str:
    text = f"✅ **Role #{result.id}**\n\n"
    text += f"**Name**: {result.name}\n"
    if result.kind is not None:
        text += f"**Kind**: {KIND_NOTES[result.kind]}\n"
    return text
