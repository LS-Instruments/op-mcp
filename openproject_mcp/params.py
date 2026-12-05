"""Parameter types shared by the tools (issue #145).

A set of IDs is a JSON array of integers in the tool's schema. Earlier
versions documented a comma-separated string ("3,4"); that is still
accepted, so prompts written for it keep working, but the schema shows only
the array.

Models don't always send that string cleanly: quoted again ('"3,4"', or
'"\\"3,4\\""' with escaped quotes), as JSON text ('[3, 4]') or in
parentheses. Quotes, backslashes and brackets around the whole string and
around each element are dropped before the IDs are read (#195). An element
that still isn't an integer fails with one plain message for the parameter
("status_ids: pass a list of integer IDs, e.g. [1, 7]"), not with pydantic's
per-element errors.

A one-element array holding such a string (["3,4"], ['"3,4"']) is read as
the string (#231).

ID lists that must not be empty (NonEmptyIdList, RequiredIdList, e.g. the
membership tools' role_ids) take the same forms (#231).
"""

from typing import Annotated, Any

from mcp.types import ToolAnnotations
from pydantic import BeforeValidator, Field, TypeAdapter
from pydantic import ValidationError as PydanticValidationError
from pydantic_core import PydanticCustomError

# Wrapping a model may put around a list or its elements: quotes (escaped or
# not) and brackets, besides whitespace. None of these occurs in an ID or in
# an API field name, so they are safe to drop.
_WRAPPING = "\"'`\\[]()"


def _unwrap(text: str) -> str:
    # Plain strip() for whitespace: it covers all of Unicode's (no-break
    # space, \x0b, \x1c, ...), as the comma-separated reading always did.
    # Repeat until nothing changes, as whitespace and wrapping may alternate.
    while (stripped := text.strip().strip(_WRAPPING)) != text:
        text = stripped
    return text


def as_list(value: Any) -> Any:
    """Also accept "3,4" (and a single number) for a list, including the
    wrapped forms '"3,4"', '[3, 4]' and '"\\"3,4\\""', and any of these
    alone in a list (["3,4"]). Used by the schema validation and by code
    called directly (other tools, tests)."""
    if isinstance(value, str):
        return [part for part in map(_unwrap, value.split(",")) if part]
    if isinstance(value, int) and not isinstance(value, bool):
        return [value]
    if isinstance(value, list | tuple):
        if len(value) == 1 and isinstance(value[0], str):
            return as_list(value[0])
        return [_unwrap(v) if isinstance(v, str) else v for v in value]
    return value


_INT: TypeAdapter[int] = TypeAdapter(int)
_ID_LIST_HINT = "pass a list of integer IDs, e.g. [1, 7]"


def _not_ids(value: Any) -> PydanticCustomError:
    shown = repr(value)
    if len(shown) > 40:
        shown = shown[:37] + "..."
    # The location (the parameter's name) is added by the caller of the
    # validation: "Invalid input: status_ids: pass a list ..." (tool_errors).
    return PydanticCustomError(
        "id_list", _ID_LIST_HINT + " (got {value})", {"value": shown}
    )


def as_id_list(value: Any) -> list[int] | None:
    """The IDs in ``value`` (see as_list) as integers, or None for None.
    Anything that isn't one is reported for the parameter as a whole."""
    if value is None:
        return None
    items = as_list(value)
    if not isinstance(items, list):
        raise _not_ids(value)
    ids = []
    for item in items:
        try:
            # pydantic's own integer rules, as before: " 3", "3.0", 3.0 pass.
            ids.append(_INT.validate_python(item))
        except PydanticValidationError:
            raise _not_ids(item) from None
    return ids


def as_non_empty_id_list(value: Any) -> list[int] | None:
    """as_id_list for a list that, when given, holds at least one ID: None
    stays None (the parameter was omitted), an empty list fails."""
    ids = as_id_list(value)
    if ids == []:
        raise PydanticCustomError(
            "id_list", "pass at least one integer ID, e.g. [1, 7]"
        )
    return ids


def as_required_id_list(value: Any) -> list[int]:
    """as_non_empty_id_list for a required parameter: None fails too."""
    ids = as_non_empty_id_list(value)
    if ids is None:
        raise _not_ids(value)
    return ids


_IDS = list[Annotated[int, Field(gt=0)]]
_NON_EMPTY_IDS = Annotated[_IDS, Field(min_length=1)]

# Positive integer IDs; None or [] means "no filter".
IdList = Annotated[_IDS | None, BeforeValidator(as_id_list)]

# Positive integer IDs, at least one when given; None means "omitted" (e.g.
# update_membership's role_ids: None keeps the roles).
NonEmptyIdList = Annotated[_NON_EMPTY_IDS | None, BeforeValidator(as_non_empty_id_list)]

# Positive integer IDs, at least one, for a required parameter (e.g.
# create_membership's role_ids).
RequiredIdList = Annotated[_NON_EMPTY_IDS, BeforeValidator(as_required_id_list)]


# Names (e.g. API field names); None or [] means "the default".
NameList = Annotated[list[str] | None, BeforeValidator(as_list)]


# Tool annotations (#148): hints for MCP hosts, e.g. to skip a confirmation
# for a read-only tool or to ask before a destructive one. Per the MCP spec a
# tool without hints is treated as possibly destructive, so update_* tools
# (which overwrite fields) carry none.
READ_ONLY = ToolAnnotations(read_only_hint=True)
ADDITIVE = ToolAnnotations(read_only_hint=False, destructive_hint=False)
DESTRUCTIVE = ToolAnnotations(read_only_hint=False, destructive_hint=True)
