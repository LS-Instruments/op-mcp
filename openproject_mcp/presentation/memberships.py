"""The Markdown of the membership results (tools/memberships.py).

The text carries every fact the structured content carries (ADR 0006, #277
area 4):

- the member by name, ID and kind, as the published value ("**Member**:
  Ada Lovelace (ID: 5, kind: user)"; group, placeholder_user), the project
  by name and ID, and each role by name and ID ("Developer (ID: 4)"), in the
  list, in get_membership and in both write confirmations. A list item
  leads with the member and labels its ID ("**Ada Lovelace** (member ID:
  5, kind: user), membership ID: 31"), so that it doesn't read as the
  membership's own ID, the one get, update and delete_membership take;
- a global membership (global roles, given outside any project; its
  project is null) as one: "none (a global membership, outside any
  project)", not as an unknown project;
- when the membership was created and last changed, in get_membership and
  in both write confirmations;
- in a list, the notices, the safety limit's warning and the footer, which
  says when the list is whole ("Showing 1-3 of 3 memberships total: the
  whole list"; "1 membership" for one, #418) and gives an empty page past
  the end its total, although list_memberships reads the whole list today
  and sends no notice.

A name OpenProject didn't send prints as "Unknown", and an ID as "?".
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

from collections.abc import Callable

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    notices_block,
    one_line,
    pagination_footer,
    sent_time,
    truncation_warning,
)
from openproject_mcp.results import Ref
from openproject_mcp.results.memberships import (
    CreatedMembership,
    DeletedMembership,
    Membership,
    MembershipItem,
    MembershipList,
    UpdatedMembership,
)

NOUN = "memberships"
SINGULAR = "membership"
# A global membership's project, which is null: its roles are global roles,
# given outside any project (#277 area 4, decision 3 (b)).
GLOBAL = "none (a global membership, outside any project)"


def _name(ref: Ref | None) -> str:
    return "Unknown" if ref is None or ref.name is None else ref.name


def _id(ref: Ref | None) -> str:
    return "?" if ref is None or ref.id is None else str(ref.id)


def _member(membership: MembershipItem) -> str:
    """The member, by name, ID and kind, as a detail gives it: "Ada Lovelace
    (ID: 5, kind: user)"."""
    member = membership.member
    return f"{_name(member)} (ID: {_id(member)}, kind: {membership.member_kind})"


def _project(project: Ref | None, flat: Callable[[str], str]) -> str:
    """The project by name and ID, or that the membership is global."""
    if project is None:
        return GLOBAL
    return f"{flat(_name(project))} (ID: {_id(project)})"


def _roles(roles: list[Ref], flat: Callable[[str], str]) -> str:
    """Each role by name and ID: "Developer (ID: 4), Reviewer (ID: 5)"."""
    return ", ".join(f"{flat(_name(role))} (ID: {_id(role)})" for role in roles)


def _item(membership: MembershipItem) -> str:
    """A membership as a list item, its names on one line (#423). The member's
    ID is labelled as one: a bare "(ID: n)" after the bold name gives the
    item's own ID in every other list, and member and membership IDs
    overlap."""
    text = (
        f"- **{one_line(_name(membership.member))}** "
        f"(member ID: {_id(membership.member)}, kind: {membership.member_kind}), "
        f"membership ID: {membership.id}\n"
        f"  Project: {_project(membership.project, one_line)}\n"
    )
    if membership.roles:
        text += f"  Roles: {_roles(membership.roles, one_line)}\n"
    return text + "\n"


@render.register
def _(result: MembershipList) -> str:
    footer = pagination_footer(result.page, NOUN, say_complete=True, singular=SINGULAR)
    if not result.items:
        # An empty list, or an empty page of a longer one: the footer says
        # where the page is and how many memberships the list holds in all.
        head = (
            "✅ No memberships on this page.\n" if footer else "No memberships found."
        )
        return head + footer + notices_block(result.notices)
    count = len(result.items)
    text = f"✅ **Found {count} {SINGULAR if count == 1 else NOUN}:**\n\n"
    text += truncation_warning(result.page, NOUN, "Filter by project_id or user_id.")
    text += "".join(_item(membership) for membership in result.items)
    return text + footer + notices_block(result.notices)


def _membership(membership: Membership) -> str:
    """A membership's lines, as get_membership and the write confirmations
    give them, the names as OpenProject sent them."""
    text = f"**Project**: {_project(membership.project, str)}\n"
    text += f"**Member**: {_member(membership)}\n"
    if membership.roles:
        text += f"**Roles**: {_roles(membership.roles, str)}\n"
    text += f"**Created**: {sent_time(membership.created_at)}\n"
    text += f"**Updated**: {sent_time(membership.updated_at)}\n"
    return text


@render.register
def _(result: Membership) -> str:
    return f"✅ **Membership #{result.id}**\n\n" + _membership(result)


@render.register
def _(result: CreatedMembership) -> str:
    text = "✅ Membership created successfully!\n\n"
    text += f"**ID**: #{result.id}\n"
    return text + _membership(result)


@render.register
def _(result: UpdatedMembership) -> str:
    text = f"✅ Membership #{result.id} updated successfully!\n\n"
    return text + _membership(result)


@render.register
def _(result: DeletedMembership) -> str:
    return f"✅ Membership #{result.id} deleted successfully"
