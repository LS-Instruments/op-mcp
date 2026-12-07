"""Work package relation management tools (follows, blocks, relates, etc.)."""

import logging
from collections.abc import Mapping
from typing import Annotated, Any, Literal

from pydantic import Field

from openproject_mcp.api.errors import ValidationError
from openproject_mcp.arguments import nothing_to_update
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.params import ADDITIVE, DESTRUCTIVE, READ_ONLY, WorkPackageRef
from openproject_mcp.registry import Area
from openproject_mcp.services import relations as relation_queries
from openproject_mcp.services import rescheduling, work_package_refs
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    failure,
    require_created,
    require_updated,
    tool_error,
)
from openproject_mcp.utils.formatting import format_success, one_line
from openproject_mcp.utils.paging import truncation_warning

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


def _ends(
    relation: Mapping[str, Any], from_label: str, to_label: str, *, listed: bool = False
) -> str:
    """The "From"/"To" lines of a relation: subject and ID of each work package.

    Read from the embedded work packages or, where the relation only links
    them (the relation list does), from the links (#172). ``listed``, in the
    relation list, prints each subject on one line (#423).
    """
    lines = ""
    sides: tuple[tuple[relation_queries.Side, str], ...] = (
        ("from", from_label),
        ("to", to_label),
    )
    for side, label in sides:
        wp_id, subject = relation_queries.end(relation, side)
        if wp_id is not None:
            if listed and subject:
                subject = one_line(subject)
            lines += f"{label}: {subject or 'Unknown'} (#{wp_id})\n"
    return lines


def _lag(relation: Mapping[str, Any], label: str) -> str:
    """The "Lag" line of a relation, also for a lag of 0 (#193).

    OpenProject (checked on 17.9) leaves ``lag`` out of relations that don't
    schedule (relates, blocks, ...) and returns null for a precedes/follows
    relation created without one; neither gets a line. A lag that was set,
    0 included, is shown, so 0 can be told apart from "not reported".
    """
    lag = relation.get("lag")
    if lag is None:
        return ""
    return f"{label}: {lag} days\n"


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
            "17.4+)",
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
) -> str:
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

    OpenProject stores precedes as follows with the two ends swapped: "A
    precedes B" is read back as "B follows A".

    A precedes/follows relation makes OpenProject move the successor and the
    work packages after it; the answer lists them. From OpenProject 15 on, a
    successor that had dates and was scheduled manually switches to automatic
    scheduling and moves too (14 leaves it alone). To pin the successor's
    dates, call update_work_package(schedule_manually=true) after adding its
    relations.

    OpenProject allows one relation per pair of work packages, whatever its
    type or direction. If the two are already related, the error names that
    relation: update or delete it instead.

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
    relation_id = require_created(
        result,
        f"created the relation between work packages #{from_wp} and #{to_wp}",
        f"Look for it with list_work_package_relations (work_package_id={from_wp})",
    )

    text = format_success("Relation created successfully!\n\n")
    text += f"**ID**: #{relation_id}\n"
    text += f"**Type**: {result.get('type', 'Unknown')}\n"

    # OpenProject keeps "follows" as given but stores the reverse types
    # the other way round: "A precedes B" becomes "B follows A" (checked
    # on 17.9, #172). Show what it stored, with its own IDs.
    text += _ends(result, "**From**", "**To**")

    text += _lag(result, "**Lag**")
    if result.get("description"):
        text += f"**Description**: {result['description']}\n"

    return text + await rescheduling.report(client, knock_on)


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
) -> str:
    """List the relations of a work package, in both directions.

    Shows each relation's ID, type, both work packages, lag and description.
    Parent/child hierarchy is not a relation: see list_work_package_children.
    """
    # OpenProject doesn't resolve a project-based ID in the filter.
    wp_id = await work_package_refs.resolve(client, work_package_id)
    filters = encode(relation_queries.involving(wp_id))
    result = await client.list_work_package_relations(filters)
    relations = result.get("_embedded", {}).get("elements", [])

    if not relations:
        return f"Work package #{wp_id} has no relations."

    text = f"✅ **Relations for Work Package #{wp_id} ({len(relations)}):**\n\n"
    text += truncation_warning(result, "relations")
    for rel in relations:
        text += f"**Relation #{rel.get('id', 'N/A')}**\n"
        text += f"  Type: {rel.get('type', 'Unknown')}\n"

        # A subject or a description can hold a line break (OpenProject
        # 15-18): each is printed on one line, so its next line can't read as
        # another relation (#423).
        text += _ends(rel, "  From", "  To", listed=True)

        text += _lag(rel, "  Lag")
        description = one_line(str(rel.get("description") or ""))
        if description:
            text += f"  Description: {description}\n"

        text += "\n"

    return text


@AREA.tool(annotations=READ_ONLY, failing="get relation")
async def get_work_package_relation(
    relation_id: Annotated[
        int,
        Field(description="Relation ID (see list_work_package_relations)", gt=0),
    ],
    client: OpenProjectClient = CLIENT,
) -> str:
    """Get one relation: its type, both work packages, lag and description."""
    rel = await client.get_work_package_relation(relation_id)

    text = f"✅ **Relation #{rel.get('id')}**\n\n"
    text += f"**Type**: {rel.get('type', 'Unknown')}\n"

    text += _ends(rel, "**From**", "**To**")

    text += _lag(rel, "**Lag**")
    if rel.get("description"):
        text += f"**Description**: {rel['description']}\n"

    return text


@AREA.tool(annotations=None, failing="update relation")
async def update_work_package_relation(
    relation_id: Annotated[
        int,
        Field(description="Relation ID (see list_work_package_relations)", gt=0),
    ],
    lag: Annotated[
        int | None,
        Field(
            description="New lag in working days (precedes/follows only); 0 removes "
            "the lag. Omitted: unchanged."
        ),
    ] = None,
    description: Annotated[
        str | None,
        Field(description='New description; "" clears it. Omitted: unchanged.'),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> str:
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
    require_updated(
        result,
        f"updated relation #{relation_id}",
        f"Check it with get_work_package_relation (relation_id={relation_id})",
    )

    text = format_success(f"Relation #{relation_id} updated successfully!\n\n")
    text += f"**Type**: {result.get('type', 'Unknown')}\n"

    text += _lag(result, "**Lag**")
    if result.get("description"):
        text += f"**Description**: {result['description']}\n"

    return text + await rescheduling.report(client, knock_on)


@AREA.tool(annotations=DESTRUCTIVE, failing="delete relation")
async def delete_work_package_relation(
    relation_id: Annotated[
        int,
        Field(description="Relation ID (see list_work_package_relations)", gt=0),
    ],
    client: OpenProjectClient = CLIENT,
) -> str:
    """Delete a work package relation. The two work packages are kept.

    Deleting a precedes/follows relation can make OpenProject reschedule the
    successor (e.g. back to manual scheduling); the answer lists such changes.
    """
    knock_on = await rescheduling.watch_existing_relation(client, relation_id)
    success = await client.delete_work_package_relation(relation_id)

    if success:
        return format_success(
            f"Relation #{relation_id} deleted successfully\n"
        ) + await rescheduling.report(client, knock_on)
    else:
        raise failure(OPENPROJECT_ERROR, f"Failed to delete relation #{relation_id}")
