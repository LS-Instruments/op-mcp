"""Work package relation management tools (follows, blocks, relates, etc.)."""

import logging
from collections.abc import Mapping
from typing import Annotated, Any, Literal, cast

from pydantic import Field

from openproject_mcp.api.errors import ValidationError
from openproject_mcp.api.types import Collection, WorkPackage
from openproject_mcp.arguments import InvalidArgument, nothing_to_update
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import relations as relations_mapping
from openproject_mcp.params import ADDITIVE, DESTRUCTIVE, READ_ONLY, WorkPackageRef
from openproject_mcp.registry import Area
from openproject_mcp.results.relations import (
    CreatedRelation,
    DeletedRelation,
    Relation,
    RelationCandidateList,
    RelationList,
    UpdatedRelation,
)
from openproject_mcp.services import relations as relation_queries
from openproject_mcp.services import rescheduling, work_package_refs
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    after_write,
    failure,
    require_created,
    require_updated,
    tool_error,
)
from openproject_mcp.utils.paging import MAX_PAGE_SIZE, check_paging, fetch_window

AREA = Area("relations", "Relations")

logger = logging.getLogger(__name__)

# The relation types of the OpenProject API v3 (the same on 15-18). Each pair
# names one relation from both ends: "A blocks B" is "B blocked A".
RelationType = Literal[
    "relates",
    "duplicates",
    "duplicated",
    "blocks",
    "blocked",
    "precedes",
    "follows",
    "includes",
    "partof",
    "requires",
    "required",
]


def _stored_as(relation: Mapping[str, Any]) -> str:
    """A relation as OpenProject stored it: "relation #66: #484 follows #483"."""
    from_id = relation_queries.end(relation, "from")[0]
    to_id = relation_queries.end(relation, "to")[0]
    kind = relation.get("type", "unknown type")
    return f"relation #{relation.get('id', '?')}: #{from_id} {kind} #{to_id}"


async def _already_related(client: Any, from_id: int, to_id: int) -> str:
    """Why creating a relation failed with a 422, when the two work packages
    are already related (#238).

    OpenProject allows one relation per pair of work packages, of any type and
    in either direction, and rejects a second one with a message that doesn't
    say so (e.g. "This relation would create a circular dependency"). Rather
    than match that (localizable) text, look for a relation that joins the two
    directly. A real cycle through other work packages has none, and keeps the
    plain error. "" when there is none, or the relations can't be read.
    """
    try:
        result = await client.list_work_package_relations(
            encode(relation_queries.involving(from_id))
        )
        elements = (result.get("_embedded") or {}).get("elements") or []
        existing = relation_queries.between(elements, from_id, to_id)
        if not existing:
            return ""
        # OpenProject stores the reverse types the other way round ("A
        # precedes B" as "B follows A", #172): show each as stored, so its
        # ID and direction match list_work_package_relations.
        stored = "; ".join(_stored_as(rel) for rel in existing)
    except Exception as exc:
        logger.warning(
            "could not read the relations between #%s and #%s: %s", from_id, to_id, exc
        )
        return ""
    return (
        f"\n\n#{from_id} and #{to_id} are already related ({stored}). "
        "OpenProject allows one relation per pair of work packages: change that "
        "relation's lag or description with update_work_package_relation, or "
        "delete it with delete_work_package_relation and then create the new one."
    )


@AREA.tool(annotations=ADDITIVE, failing="create relation")
async def create_work_package_relation(
    from_id: Annotated[
        WorkPackageRef,
        Field(
            description="The work package the relation starts from (A in "
            "\"A <type> B\"): its ID, or a project-based ID such as 'PROJ-42' "
            "(OpenProject 17.4+)",
        ),
    ],
    to_id: Annotated[
        WorkPackageRef,
        Field(
            description='The work package the relation points to (B in "A <type> '
            "B\"): its ID, or a project-based ID such as 'PROJ-42' (OpenProject "
            "17.4+). list_relation_candidates lists the ones OpenProject "
            "accepts",
        ),
    ],
    type: Annotated[
        RelationType,
        Field(
            description='How from_id relates to to_id, read as "from_id <type> '
            'to_id"; e.g. "follows": from_id starts after to_id finishes. The '
            "tool description lists every type."
        ),
    ],
    lag: Annotated[
        int | None,
        Field(
            description="Working days between the predecessor's finish and the "
            "successor's start; only meaningful for precedes/follows. Omitted: "
            "OpenProject's default (no lag)."
        ),
    ] = None,
    description: Annotated[
        str | None,
        Field(description="Free-text note on the relation. Omitted or empty: none."),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> CreatedRelation:
    """Create a relation between two work packages (A = from_id, B = to_id).

    Relation types, read as "A <type> B":
    - relates: A and B are related (no scheduling effect)
    - duplicates / duplicated: A duplicates B / A is duplicated by B
    - blocks / blocked: A blocks B / A is blocked by B
    - precedes / follows: A finishes before B starts / A starts after B finishes
      (lag adds working days in between)
    - includes / partof: A includes B / A is part of B
    - requires / required: A requires B / A is required by B

    Parent/child hierarchy is not a relation: set it with parent_id on
    create_work_package or update_work_package.

    OpenProject stores each reverse type (duplicated, blocked, precedes,
    partof, required) as its counterpart with the two ends swapped: "A
    precedes B" is read back as "B follows A", "A blocked B" as "B blocks A".

    A precedes/follows relation makes OpenProject move the successor and the
    work packages after it; the answer lists them. From OpenProject 15 on, a
    successor that had dates and was scheduled manually switches to automatic
    scheduling and moves too (14 leaves it alone). To pin the successor's
    dates, call update_work_package(schedule_manually=true) after adding its
    relations.

    OpenProject allows one relation per pair of work packages, whatever its
    type or direction. If the two are already related, the error names that
    relation: update or delete it instead. To find a to_id OpenProject
    accepts, call list_relation_candidates with the same from_id and type.

    Example:
        {
            "from_id": 123,
            "to_id": 456,
            "type": "follows",
            "lag": 2,
            "description": "Wait 2 days after completion"
        }
    """
    # OpenProject doesn't resolve a project-based ID in the "to" link, nor
    # in the filter that finds an existing relation.
    from_wp = await work_package_refs.resolve(client, from_id)
    to_wp = (
        from_wp if to_id == from_id else await work_package_refs.resolve(client, to_id)
    )

    data: dict[str, Any] = {
        "from_id": from_wp,
        "to_id": to_wp,
        "type": type,
    }

    if lag is not None:
        data["lag"] = lag
    if description:
        data["description"] = description

    knock_on = await rescheduling.watch_relation(client, type, from_wp, to_wp)
    try:
        result = await client.create_work_package_relation(data)
    except ValidationError as e:
        if e.status != 422:
            raise
        hint = await _already_related(client, from_wp, to_wp)
        raise tool_error(e, f"Failed to create relation: {e}{hint}") from e
    check = f"Look for it with list_work_package_relations (work_package_id={from_wp})"
    relation_id = require_created(
        result,
        f"created the relation between work packages #{from_wp} and #{to_wp}",
        check,
    )

    # OpenProject keeps "follows" as given but stores the reverse types
    # the other way round: "A precedes B" becomes "B follows A" (#172;
    # relation.rb's reverse_if_needed, the same on 15.5.1, 16.6.10, 17.9.10
    # and 18.0.1). The result is what it stored, with its own IDs.
    rescheduled = await rescheduling.outcome(client, knock_on)
    # A failure of the request is the registry's to report; one reading its
    # answer is not: OpenProject has created the relation by then.
    try:
        return relations_mapping.created_relation(result, rescheduled)
    except Exception as e:
        # Say that it was created, so that a retry doesn't fail on it.
        raise after_write(
            e,
            f"created relation #{relation_id} between work packages #{from_wp} "
            f"and #{to_wp}",
            check,
        ) from e


@AREA.tool(annotations=READ_ONLY, failing="list relations")
async def list_work_package_relations(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="Work package ID, or a project-based ID such as "
            "'PROJ-42' (OpenProject 17.4+); relations from and to it are listed",
        ),
    ],
    client: OpenProjectClient = CLIENT,
) -> RelationList:
    """List the relations of a work package, in both directions.

    Shows each relation's ID, type, both work packages, lag and description.
    Parent/child hierarchy is not a relation: see list_work_package_children.
    """
    # OpenProject doesn't resolve a project-based ID in the filter.
    wp_id = await work_package_refs.resolve(client, work_package_id)
    filters = encode(relation_queries.involving(wp_id))
    result = await client.list_work_package_relations(filters)
    return relations_mapping.relation_list(result, wp_id)


@AREA.tool(
    annotations=READ_ONLY,
    failing="list relation candidates of work package #{work_package_id}",
)
async def list_relation_candidates(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="The work package the new relation would start from "
            "(from_id of create_work_package_relation): its ID, or a "
            "project-based ID such as 'PROJ-42' (OpenProject 17.4+)",
        ),
    ],
    type: Annotated[
        RelationType,
        Field(
            description='The type of the new relation, read as "work_package_id '
            '<type> candidate", as create_work_package_relation takes it; e.g. '
            '"follows": the work packages work_package_id could follow.'
        ),
    ],
    query: Annotated[
        str | None,
        Field(
            min_length=1,
            description="Only candidates that match every word of this text, "
            "ignoring case. A word matches the subject or the project's name "
            "(from OpenProject 17 on, also the type's or status's name); '#' "
            "and a number match the IDs that contain it (#42 also finds #142). "
            "Omitted: every candidate.",
        ),
    ] = None,
    offset: Annotated[
        int,
        Field(
            ge=0,
            description="0-based index of the first candidate to show; each "
            "answer gives the offset of the next page when there is one",
        ),
    ] = 0,
    page_size: Annotated[
        int,
        Field(ge=1, le=100, description="Number of candidates to show (1-100)"),
    ] = 20,
    client: OpenProjectClient = CLIENT,
) -> RelationCandidateList:
    """List the work packages a new relation from a work package can point to,
    a page at a time, ordered by ID: the to_id values
    create_work_package_relation would accept for that from_id and type.

    OpenProject leaves out the work package itself, those already related to
    it (one relation per pair, of any type), its ancestors and descendants
    (for relates, its parent and children), and those the relation would
    close a cycle with (e.g. for "follows", the
    work packages that already follow it, directly or through others). It
    includes work packages of other projects where the instance allows
    relations across projects (its default), among those the API key can
    see. Each candidate comes with its subject, type, status and project.

    Parent/child hierarchy is not a relation: for a parent's candidates, see
    get_work_package_allowed_values(fields=['parent']).
    """
    if query is not None and not query.strip():
        raise InvalidArgument(
            "query is blank: give text to match, or omit it to list every candidate"
        )
    check_paging(offset=offset, page_size=page_size, most=MAX_PAGE_SIZE)
    # A project-based ID works in the path, but the answer names the
    # numeric one, as list_work_package_relations does.
    wp_id = await work_package_refs.resolve(client, work_package_id)
    result = await fetch_window(
        lambda page, size: client.list_relation_candidates(
            wp_id, type, query=query, offset=page, page_size=size
        ),
        offset,
        page_size,
    )
    # fetch_window keeps the collection's shape: a window of work packages.
    return relations_mapping.relation_candidate_list(
        cast(Collection[WorkPackage], result),
        offset,
        work_package_id=wp_id,
        relation_type=type,
        query=query,
    )


@AREA.tool(annotations=READ_ONLY, failing="get relation")
async def get_work_package_relation(
    relation_id: Annotated[
        int,
        Field(description="Relation ID (see list_work_package_relations)", gt=0),
    ],
    client: OpenProjectClient = CLIENT,
) -> Relation:
    """Get one relation: its type, both work packages, lag and description."""
    rel = await client.get_work_package_relation(relation_id)
    return relations_mapping.relation(rel)


@AREA.tool(annotations=None, failing="update relation")
async def update_work_package_relation(
    relation_id: Annotated[
        int,
        Field(description="Relation ID (see list_work_package_relations)", gt=0),
    ],
    lag: Annotated[
        int | None,
        Field(
            description="New lag in working days (precedes/follows only); 0: no "
            "lag (read back as 0, not null). Omitted: unchanged."
        ),
    ] = None,
    description: Annotated[
        str | None,
        Field(description='New description; "" clears it. Omitted: unchanged.'),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> UpdatedRelation:
    """Update the lag or description of a work package relation.

    At least one of lag and description is required. The type and the two work
    packages cannot be changed: delete the relation and create a new one. A new
    lag can make OpenProject reschedule the successor; the answer lists the
    work packages it moved.
    """
    update_data: dict[str, Any] = {}

    if lag is not None:
        update_data["lag"] = lag
    if description is not None:
        update_data["description"] = description

    if not update_data:
        raise nothing_to_update("lag", "description")

    knock_on = (
        await rescheduling.watch_existing_relation(client, relation_id)
        if lag is not None
        else None
    )
    result = await client.update_work_package_relation(relation_id, update_data)
    # An answer with no relation: the change may be made all the same (#431).
    check = f"Check it with get_work_package_relation (relation_id={relation_id})"
    require_updated(result, f"updated relation #{relation_id}", check)

    rescheduled = await rescheduling.outcome(client, knock_on)
    try:
        return relations_mapping.updated_relation(result, rescheduled)
    except Exception as e:
        raise after_write(e, f"updated relation #{relation_id}", check) from e


@AREA.tool(annotations=DESTRUCTIVE, failing="delete relation")
async def delete_work_package_relation(
    relation_id: Annotated[
        int,
        Field(description="Relation ID (see list_work_package_relations)", gt=0),
    ],
    client: OpenProjectClient = CLIENT,
) -> DeletedRelation:
    """Delete a work package relation. The two work packages are kept.

    Deleting a precedes/follows relation can make OpenProject reschedule the
    successor (e.g. back to manual scheduling); the answer lists such changes.
    """
    knock_on = await rescheduling.watch_existing_relation(client, relation_id)
    success = await client.delete_work_package_relation(relation_id)

    if success:
        rescheduled = await rescheduling.outcome(client, knock_on)
        return relations_mapping.deleted_relation(relation_id, rescheduled)
    else:
        raise failure(OPENPROJECT_ERROR, f"Failed to delete relation #{relation_id}")
