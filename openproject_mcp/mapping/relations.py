"""Relations (``api.types.Relation``) as the relation tools' results.

OpenProject 15-18 send every relation's ID and type, and link both its work
packages, each titled with its subject (relation_representer.rb: ``from``
and ``to`` are associated resources with the subject as the link's title;
every recorded response). A relation is visible only when both its work
packages are (Relations::Scopes::Visible, 15.5.1 and 18.0.1), so an end is
never one the API key can't see. The mapping is strict (#277, Q5 (a) and
Q6 (a)): a relation without its ID, its type or one of its ends is an
"Internal error". The lag is sent only for follows and precedes, null when
unset; the description always, null or "" for none (both render_nil).

A single relation and a write's answer also embed both work packages; the
relation list only links them (#172). As 1.x's text did, an end is read
from the embedded work package when there is one with an ID, else from the
link.

The candidates of a new relation (list_relation_candidates, #241) come as a
work package collection whose work packages embed nothing and link their
type, status and project, each titled with its name (15-18; every recorded
response). They are read as strictly: a candidate without its ID, subject,
type, status or project is an "Internal error".
"""

from collections.abc import Mapping
from typing import Any, Literal

from openproject_mcp.api.types import Collection, Relation, WorkPackage
from openproject_mcp.mapping.base import page_of_fetch_all, page_of_window, ref_of_link
from openproject_mcp.mapping.work_packages import display_id
from openproject_mcp.results import Ref
from openproject_mcp.results.relations import (
    CreatedRelation,
    DeletedRelation,
    RelationCandidate,
    RelationCandidateList,
    RelationList,
    UpdatedRelation,
)
from openproject_mcp.results.relations import Relation as RelationResult
from openproject_mcp.results.rescheduling import Rescheduling

Side = Literal["from", "to"]


def _embedded_id(value: Any) -> int | None:
    """An embedded work package's ``id`` as an ID, ASCII digits only (#358),
    as ``services.links.ascii_id`` reads it; None for anything else."""
    text = str(value)
    if not (text.isascii() and text.isdigit()):
        return None
    try:
        return int(text)
    except ValueError:  # over sys.int_max_str_digits: int() raises
        return None


def end(relation: Relation, side: Side) -> Ref:
    """The work package at one end of ``relation``: the embedded one when it
    has an ID, else the link's. Raises ValueError for neither (OpenProject
    15-18 always link both)."""
    embedded = (relation.get("_embedded") or {}).get(side)
    if isinstance(embedded, Mapping):
        wp_id = _embedded_id(embedded.get("id"))
        if wp_id is not None:
            return Ref(id=wp_id, name=embedded.get("subject") or None)
    link = (relation.get("_links") or {}).get(side)
    ref = ref_of_link(link) if isinstance(link, Mapping) else None
    if ref is None:
        raise ValueError(f"the relation has no '{side}' work package")
    return ref


def _fields(relation: Relation) -> dict[str, Any]:
    """The fields of ``Relation``. "" for no description is null here."""
    return {
        "id": relation["id"],
        "type": relation["type"],
        "from_work_package": end(relation, "from"),
        "to_work_package": end(relation, "to"),
        "lag": relation.get("lag"),
        "description": relation.get("description") or None,
    }


def relation(relation: Relation) -> RelationResult:
    """A relation, as get_work_package_relation and the list show it."""
    return RelationResult(**_fields(relation))


def relation_list(result: Collection[Relation], work_package_id: int) -> RelationList:
    """The relations of work package ``work_package_id``, read whole up to
    the client's safety limit."""
    elements = (result.get("_embedded") or {}).get("elements") or []
    return RelationList(
        work_package_id=work_package_id,
        items=[relation(element) for element in elements],
        page=page_of_fetch_all(result),
        notices=[],
    )


def created_relation(
    relation: Relation, rescheduled: Rescheduling | None
) -> CreatedRelation:
    """The relation create_work_package_relation created, and what
    OpenProject rescheduled."""
    return CreatedRelation(**_fields(relation), rescheduled=rescheduled)


def updated_relation(
    relation: Relation, rescheduled: Rescheduling | None
) -> UpdatedRelation:
    """The relation update_work_package_relation changed, and what
    OpenProject rescheduled."""
    return UpdatedRelation(**_fields(relation), rescheduled=rescheduled)


def deleted_relation(
    relation_id: int, rescheduled: Rescheduling | None
) -> DeletedRelation:
    """The relation delete_work_package_relation deleted, and what
    OpenProject rescheduled."""
    return DeletedRelation(id=relation_id, rescheduled=rescheduled)


def _linked(wp: WorkPackage, name: str) -> Ref:
    """A candidate's type, status or project, from its link. Raises
    ValueError for none (OpenProject 15-18 always link them)."""
    ref = ref_of_link((wp.get("_links") or {}).get(name))
    if ref is None:
        raise ValueError(f"the work package has no '{name}'")
    return ref


def relation_candidate(wp: WorkPackage) -> RelationCandidate:
    """A work package a new relation may point to."""
    return RelationCandidate(
        id=wp["id"],
        display_id=display_id(wp),
        subject=wp["subject"],
        type=_linked(wp, "type"),
        status=_linked(wp, "status"),
        project=_linked(wp, "project"),
    )


def relation_candidate_list(
    result: Collection[WorkPackage],
    offset: int,
    *,
    work_package_id: int,
    relation_type: str,
    query: str | None,
) -> RelationCandidateList:
    """The page of candidates list_relation_candidates read from ``offset``
    (``fetch_window``), with the call's work package, type and query."""
    elements = (result.get("_embedded") or {}).get("elements") or []
    return RelationCandidateList(
        work_package_id=work_package_id,
        type=relation_type,
        query=query,
        items=[relation_candidate(wp) for wp in elements],
        page=page_of_window(result, offset),
        notices=[],
    )
