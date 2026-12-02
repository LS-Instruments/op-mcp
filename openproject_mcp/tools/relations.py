"""Work package relation management tools (follows, blocks, relates, etc.)."""

from typing import Annotated, Any

from pydantic import Field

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


@mcp.tool(output_schema=None)
async def create_work_package_relation(
    from_id: Annotated[int, Field(description="Source work package ID", gt=0)],
    to_id: Annotated[int, Field(description="Target work package ID", gt=0)],
    type: Annotated[
        str,
        Field(
            description="Relation type (relates, duplicates, blocks, precedes, follows, includes, requires, partof)"
        ),
    ],
    lag: Annotated[
        int | None, Field(description="Lag in working days (for precedes/follows)")
    ] = None,
    description: Annotated[
        str | None, Field(description="Relation description")
    ] = None,
) -> str:
    """Create a relation between two work packages.

    Relation types:
    - relates: General association
    - duplicates: Work package A duplicates B
    - blocks: Work package A blocks B
    - precedes: Work package A precedes B (A must finish before B starts)
    - follows: Work package A follows B (B must finish before A starts)
    - includes: Work package A includes B (part-of relationship)
    - requires: Work package A requires B
    - partof: Work package A is part of B

    Returns:
        Success message with created relation details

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

        data = {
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
        if "from" in embedded:
            text += (
                f"**From**: {embedded['from'].get('subject', 'Unknown')} (#{from_id})\n"
            )
        if "to" in embedded:
            text += f"**To**: {embedded['to'].get('subject', 'Unknown')} (#{to_id})\n"

        if result.get("lag"):
            text += f"**Lag**: {result['lag']} days\n"
        if result.get("description"):
            text += f"**Description**: {result['description']}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to create relation: {str(e)}") from e


@mcp.tool(output_schema=None)
async def list_work_package_relations(work_package_id: int) -> str:
    """List all relations for a work package.

    Args:
        work_package_id: The work package ID

    Returns:
        List of all relations involving this work package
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


@mcp.tool(output_schema=None)
async def get_work_package_relation(relation_id: int) -> str:
    """Get detailed information about a specific relation.

    Args:
        relation_id: The relation ID

    Returns:
        Detailed relation information
    """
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
    relation_id: Annotated[int, Field(description="Relation ID to update", gt=0)],
    lag: Annotated[int | None, Field(description="New lag in working days")] = None,
    description: Annotated[str | None, Field(description="New description")] = None,
) -> str:
    """Update a work package relation (modify lag or description).

    Returns:
        Success message with updated relation details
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


@mcp.tool(output_schema=None)
async def delete_work_package_relation(relation_id: int) -> str:
    """Delete a work package relation.

    Args:
        relation_id: ID of the relation to delete

    Returns:
        Success or error message
    """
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
