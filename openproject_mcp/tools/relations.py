"""Work package relation management tools (follows, blocks, relates, etc.)."""

from typing import Annotated, Any, Literal

from pydantic import Field

from openproject_mcp.params import ADDITIVE, DESTRUCTIVE, READ_ONLY
from openproject_mcp.server import get_client, mcp
from openproject_mcp.services import relations as relation_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    failure,
    invalid_input,
    tool_error,
)
from openproject_mcp.utils.formatting import format_success
from openproject_mcp.utils.paging import truncation_warning

# The relation types of the OpenProject API v3 (the same on 14-17). Each pair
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


@mcp.tool(output_schema=None, annotations=ADDITIVE)
async def create_work_package_relation(
    from_id: Annotated[
        int,
        Field(
            description="ID of the work package the relation starts from (A in "
            '"A <type> B")',
            gt=0,
        ),
    ],
    to_id: Annotated[
        int,
        Field(
            description='ID of the work package the relation points to (B in "A <type> B")',
            gt=0,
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

    Example:
        {
            "from_id": 123,
            "to_id": 456,
            "type": "follows",
            "lag": 2,
            "description": "Wait 2 days after completion"
        }
    """
    try:
        client = get_client()

        data: dict[str, Any] = {
            "from_id": from_id,
            "to_id": to_id,
            "type": type,
        }

        if lag is not None:
            data["lag"] = lag
        if description:
            data["description"] = description

        result = await client.create_work_package_relation(data)

        text = format_success("Relation created successfully!\n\n")
        text += f"**ID**: #{result.get('id', 'N/A')}\n"
        text += f"**Type**: {result.get('type', 'Unknown')}\n"

        embedded = result.get("_embedded", {})
        # OpenProject stores reverse types the other way round ("A follows B"
        # becomes "B precedes A"): show what it stored, with its own IDs.
        if "from" in embedded:
            text += (
                f"**From**: {embedded['from'].get('subject', 'Unknown')} "
                f"(#{embedded['from'].get('id', from_id)})\n"
            )
        if "to" in embedded:
            text += (
                f"**To**: {embedded['to'].get('subject', 'Unknown')} "
                f"(#{embedded['to'].get('id', to_id)})\n"
            )

        if result.get("lag"):
            text += f"**Lag**: {result['lag']} days\n"
        if result.get("description"):
            text += f"**Description**: {result['description']}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to create relation: {str(e)}") from e


@mcp.tool(output_schema=None, annotations=READ_ONLY)
async def list_work_package_relations(
    work_package_id: Annotated[
        int,
        Field(
            description="Work package ID; relations from and to it are listed",
            gt=0,
        ),
    ],
) -> str:
    """List the relations of a work package, in both directions.

    Shows each relation's ID, type, both work packages, lag and description.
    Parent/child hierarchy is not a relation: see list_work_package_children.
    """
    try:
        client = get_client()

        # Get relations for a specific work package
        filters = encode(relation_queries.involving(work_package_id))
        result = await client.list_work_package_relations(filters)
        relations = result.get("_embedded", {}).get("elements", [])

        if not relations:
            return f"Work package #{work_package_id} has no relations."

        text = f"✅ **Relations for Work Package #{work_package_id} ({len(relations)}):**\n\n"
        text += truncation_warning(result, "relations")
        for rel in relations:
            text += f"**Relation #{rel.get('id', 'N/A')}**\n"
            text += f"  Type: {rel.get('type', 'Unknown')}\n"

            embedded = rel.get("_embedded", {})
            if "from" in embedded:
                text += f"  From: {embedded['from'].get('subject', 'Unknown')} (#{embedded['from'].get('id', 'N/A')})\n"
            if "to" in embedded:
                text += f"  To: {embedded['to'].get('subject', 'Unknown')} (#{embedded['to'].get('id', 'N/A')})\n"

            if rel.get("lag"):
                text += f"  Lag: {rel['lag']} days\n"
            if rel.get("description"):
                text += f"  Description: {rel['description']}\n"

            text += "\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list relations: {str(e)}") from e


@mcp.tool(output_schema=None, annotations=READ_ONLY)
async def get_work_package_relation(
    relation_id: Annotated[
        int,
        Field(description="Relation ID (see list_work_package_relations)", gt=0),
    ],
) -> str:
    """Get one relation: its type, both work packages, lag and description."""
    try:
        client = get_client()
        rel = await client.get_work_package_relation(relation_id)

        text = f"✅ **Relation #{rel.get('id')}**\n\n"
        text += f"**Type**: {rel.get('type', 'Unknown')}\n"

        embedded = rel.get("_embedded", {})
        if "from" in embedded:
            text += f"**From**: {embedded['from'].get('subject', 'Unknown')} (#{embedded['from'].get('id', 'N/A')})\n"
        if "to" in embedded:
            text += f"**To**: {embedded['to'].get('subject', 'Unknown')} (#{embedded['to'].get('id', 'N/A')})\n"

        if rel.get("lag"):
            text += f"**Lag**: {rel['lag']} days\n"
        if rel.get("description"):
            text += f"**Description**: {rel['description']}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to get relation: {str(e)}") from e


@mcp.tool(output_schema=None)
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
) -> str:
    """Update the lag or description of a work package relation.

    At least one of lag and description is required. The type and the two work
    packages cannot be changed: delete the relation and create a new one.
    """
    try:
        client = get_client()

        update_data: dict[str, Any] = {}

        if lag is not None:
            update_data["lag"] = lag
        if description is not None:
            update_data["description"] = description

        if not update_data:
            raise invalid_input("No fields provided to update")

        result = await client.update_work_package_relation(relation_id, update_data)

        text = format_success(f"Relation #{relation_id} updated successfully!\n\n")
        text += f"**Type**: {result.get('type', 'Unknown')}\n"

        if result.get("lag"):
            text += f"**Lag**: {result['lag']} days\n"
        if result.get("description"):
            text += f"**Description**: {result['description']}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to update relation: {str(e)}") from e


@mcp.tool(output_schema=None, annotations=DESTRUCTIVE)
async def delete_work_package_relation(
    relation_id: Annotated[
        int,
        Field(description="Relation ID (see list_work_package_relations)", gt=0),
    ],
) -> str:
    """Delete a work package relation. The two work packages are kept."""
    try:
        client = get_client()

        success = await client.delete_work_package_relation(relation_id)

        if success:
            return format_success(f"Relation #{relation_id} deleted successfully")
        else:
            raise failure(
                OPENPROJECT_ERROR, f"Failed to delete relation #{relation_id}"
            )

    except Exception as e:
        raise tool_error(e, f"Failed to delete relation: {str(e)}") from e
