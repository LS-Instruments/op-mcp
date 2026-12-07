"""The results of the membership tools (tools/memberships.py).

No hidden fields: the text prints only what the payload carries. A
membership's createdAt and updatedAt are printed from the timestamps in the
form OpenProject sends them (#277, Q2).

What OpenProject 15-18 send of a membership (membership_representer.rb):
its member (a user, a group or a placeholder user) and its roles always,
with their names; its project, except for a global membership (global
roles, given outside any project), which only admins see; and when it was
created and last changed.

list_memberships leaves out the shares of a single work package, as
OpenProject's collection does (it filters on entity: nil). A share's ID
still resolves in get_membership, update_membership and delete_membership:
on 15-18 OpenProject looks the ID up among all the memberships the key may
see (Member.visible), shares included. The answer is then the share, with
the work package's project and its share role (for example "Work package
editor", kind "other" in list_roles), and nothing in it says that it covers
a single work package.
"""

from datetime import datetime

from pydantic import Field

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel


class MembershipItem(ResultModel):
    """A membership, as list_memberships shows it."""

    id: int = Field(
        description="Membership ID: what get_membership, update_membership and "
        "delete_membership take."
    )
    member: Ref = Field(
        description="The member: a user, a group or a placeholder user "
        "(member_kind says which). Its ID is what list_memberships takes as "
        "user_id."
    )
    member_kind: str = Field(
        description="What the member is: user, group or placeholder_user. New "
        "kinds may be added."
    )
    project: Ref | None = Field(
        description="The project; null for a global membership (global roles, "
        "given outside any project), which only admins see."
    )
    roles: list[Ref] = Field(
        description="The roles the member has through this membership (see list_roles)."
    )


class MembershipList(ResultModel):
    """The memberships list_memberships found."""

    items: list[MembershipItem] = Field(description="The memberships.")
    page: Page = Field(description="Where these memberships sit in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class Membership(MembershipItem):
    """A membership, as get_membership shows it: a list's fields and when it
    was created and last changed."""

    created_at: datetime = Field(description="When the membership was created.")
    updated_at: datetime = Field(
        description="When the membership last changed: its roles, for example."
    )


class CreatedMembership(Membership):
    """The membership create_membership added, as OpenProject stored it."""


class UpdatedMembership(Membership):
    """The membership update_membership changed, as OpenProject stored it."""


class DeletedMembership(ResultModel):
    """The membership delete_membership deleted."""

    id: int = Field(description="The deleted membership's ID.")
