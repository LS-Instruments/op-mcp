"""Memberships (``api.types.Membership``) as the membership tools' results.

Everything is read from the membership's links, the same in a list and in a
single membership: OpenProject 15-18 link its member and its roles always,
with their names as titles, and its project, with a null href for a global
membership (results/memberships.py). A create's or an update's answer also
embeds them, under the same names. What OpenProject always sends is required
(#277, Q5 (a), Q6 (a)): an answer without it is op-mcp's error to report.
"""

from typing import Any

from openproject_mcp.api.types import Collection, Membership
from openproject_mcp.mapping.base import (
    page_of_fetch_all,
    principal_kind_of_href,
    ref_of_link,
    timestamp_of,
)
from openproject_mcp.results.memberships import (
    CreatedMembership,
    DeletedMembership,
    MembershipItem,
    MembershipList,
    UpdatedMembership,
)
from openproject_mcp.results.memberships import Membership as MembershipResult


def _item_fields(membership: Membership) -> dict[str, Any]:
    """The fields of ``MembershipItem``."""
    links = membership["_links"]
    principal = links["principal"]
    return {
        "id": membership["id"],
        # Never None for what OpenProject sends: the model refuses None.
        "member": ref_of_link(principal),
        "member_kind": principal_kind_of_href(principal.get("href")),
        # A global membership's project link has a null href: no project.
        "project": ref_of_link(links["project"]),
        "roles": [ref_of_link(role) for role in links["roles"]],
    }


def _fields(membership: Membership) -> dict[str, Any]:
    """The fields of ``Membership``."""
    return {
        **_item_fields(membership),
        "created_at": timestamp_of(membership["createdAt"]),
        "updated_at": timestamp_of(membership["updatedAt"]),
    }


def membership_item(membership: Membership) -> MembershipItem:
    """A membership as list_memberships shows it."""
    return MembershipItem(**_item_fields(membership))


def membership_list(result: Collection[Membership]) -> MembershipList:
    """The memberships list_memberships read: every page, up to the gateway's
    safety limit (``page_of_fetch_all``)."""
    elements = (result.get("_embedded") or {}).get("elements") or []
    return MembershipList(
        items=[membership_item(element) for element in elements],
        page=page_of_fetch_all(result),
        notices=[],
    )


def membership(membership: Membership) -> MembershipResult:
    """A membership as get_membership shows it."""
    return MembershipResult(**_fields(membership))


def created_membership(membership: Membership) -> CreatedMembership:
    """The membership create_membership added, from OpenProject's answer."""
    return CreatedMembership(**_fields(membership))


def updated_membership(membership: Membership) -> UpdatedMembership:
    """The membership update_membership changed, from OpenProject's answer."""
    return UpdatedMembership(**_fields(membership))


def deleted_membership(membership_id: int) -> DeletedMembership:
    """The membership delete_membership deleted."""
    return DeletedMembership(id=membership_id)
