"""Parameter types shared by the tools (issue #145).

A set of IDs is a JSON array of integers in the tool's schema. Earlier
versions documented a comma-separated string ("3,4"); that is still
accepted, so prompts written for it keep working, but the schema shows only
the array.
"""

from typing import Annotated, Any

from mcp.types import ToolAnnotations
from pydantic import BeforeValidator, Field


def as_list(value: Any) -> Any:
    """Also accept "3,4" (and a single number) for a list. Used by the schema
    validation and by code called directly (other tools, tests)."""
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, int) and not isinstance(value, bool):
        return [value]
    return value


# Positive integer IDs; None or [] means "no filter".
IdList = Annotated[list[Annotated[int, Field(gt=0)]] | None, BeforeValidator(as_list)]

# Names (e.g. API field names); None or [] means "the default".
NameList = Annotated[list[str] | None, BeforeValidator(as_list)]


# Tool annotations (#148): hints for MCP hosts, e.g. to skip a confirmation
# for a read-only tool or to ask before a destructive one. Per the MCP spec a
# tool without hints is treated as possibly destructive, so update_* tools
# (which overwrite fields) carry none.
READ_ONLY = ToolAnnotations(readOnlyHint=True)
ADDITIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=False)
DESTRUCTIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True)
