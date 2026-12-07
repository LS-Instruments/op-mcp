"""The Markdown of the membership results (tools/memberships.py).

The text is the one the tools wrote before they returned result models,
byte for byte (ADR 0002, part 6): ``tests/test_cov_memberships.py`` and
``tests/contract/test_contract.py`` compare it with ``utils.formatting``'s
membership formatters. What it doesn't say yet that the structured content
carries, the parity check lists in ``tests/parity_lists.py`` (GAPS), for the
area's parity text pull request (ADR 0006, Q7, as amended by ADR 0008).

A name OpenProject didn't send prints as "Unknown", and a global
membership's project (none) as "Unknown" with the ID "?", as before.
createdAt and updatedAt are printed from the timestamps in the form
OpenProject sends them (``sent_time``; #277, Q2).

A list prints the member's, the project's and each role's name on one line:
a user's, group's or placeholder user's name can hold a line break
(OpenProject 15-18), and so can a role's (only an administrator can set it,
outside the API), which would start a line that reads as another membership
(#423). Project names can't (OpenProject 15-18 squish them); the list joins
the project's anyway, as it joins the other names on the entry. A detail
and a confirmation print them as sent.
"""

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import one_line, sent_time, truncation_warning
from openproject_mcp.results import Ref
from openproject_mcp.results.memberships import (
    CreatedMembership,
    DeletedMembership,
    Membership,
    MembershipItem,
    MembershipList,
    UpdatedMembership,
)

# How the list names each kind of member (MembershipItem.member_kind).
KIND_LABELS = {
    "user": "User",
    "group": "Group",
    "placeholder_user": "Placeholder user",
}


def _name(ref: Ref | None) -> str:
    return "Unknown" if ref is None or ref.name is None else ref.name


def _id(ref: Ref | None) -> str:
    return "?" if ref is None or ref.id is None else str(ref.id)


def _roles(roles: list[Ref]) -> str:
    return ", ".join(_name(role) for role in roles)


def _item(membership: MembershipItem) -> str:
    """A membership as a list item, its names on one line (#423)."""
    member, project = membership.member, membership.project
    kind = KIND_LABELS[membership.member_kind]
    text = (
        f"- **{one_line(_name(member))}** ({kind} ID: {_id(member)}), "
        f"membership ID: {membership.id}\n"
        f"  Project: {one_line(_name(project))} (ID: {_id(project)})\n"
    )
    if membership.roles:
        roles = ", ".join(one_line(_name(role)) for role in membership.roles)
        text += f"  Roles: {roles}\n"
    return text + "\n"


@render.register
def _(result: MembershipList) -> str:
    if not result.items:
        return "No memberships found."
    text = f"✅ **Found {len(result.items)} membership(s):**\n\n"
    text += truncation_warning(
        result.page, "memberships", "Filter by project_id or user_id."
    )
    return text + "".join(_item(membership) for membership in result.items)


@render.register
def _(result: Membership) -> str:
    text = f"✅ **Membership #{result.id}**\n\n"
    text += f"**Project**: {_name(result.project)}\n"
    text += f"**User/Group**: {_name(result.member)}\n"
    if result.roles:
        text += f"**Roles**: {_roles(result.roles)}\n"
    text += f"**Created**: {sent_time(result.created_at)}\n"
    text += f"**Updated**: {sent_time(result.updated_at)}\n"
    return text


@render.register
def _(result: CreatedMembership) -> str:
    text = "✅ Membership created successfully!\n\n"
    text += f"**ID**: #{result.id}\n"
    if result.project is not None:
        text += f"**Project**: {_name(result.project)}\n"
    text += f"**User/Group**: {_name(result.member)}\n"
    text += f"**Roles**: {_roles(result.roles)}\n"
    return text


@render.register
def _(result: UpdatedMembership) -> str:
    text = f"✅ Membership #{result.id} updated successfully!\n\n"
    text += f"**Roles**: {_roles(result.roles)}\n"
    return text


@render.register
def _(result: DeletedMembership) -> str:
    return f"✅ Membership #{result.id} deleted successfully"
