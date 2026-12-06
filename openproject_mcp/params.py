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

A work package is named by its numeric ID or, on OpenProject 17.4 and later,
by a project-based one such as "PROJ-42" (WorkPackageRef, #283).
"""

import re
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


# --- work package IDs (#283) --------------------------------------------------
#
# OpenProject 17.4+ names a work package by its project's identifier and a
# number per project ("PROJ-42"; semantic identifiers, which an administrator
# can switch on from 17.5), and keeps the old ones as aliases, including the
# classic lowercase project identifiers ("my-project-7"). Matching is
# case-sensitive, so the case is kept. A string that pydantic reads as an
# integer is the numeric ID, as when the parameter was an int ("042", "+42",
# "42.0", "4_2"): OpenProject reads "042" as a semantic identifier and finds
# nothing.

# A project-based work package ID: a project identifier (letters, digits,
# "_" and "-"; classic ones are up to 100 characters), "-" and a number.
WORK_PACKAGE_REF_PATTERN = r"^[A-Za-z0-9_][A-Za-z0-9_-]*-[0-9]+$"
WORK_PACKAGE_REF_MAX_LENGTH = 120
_WORK_PACKAGE_REF = re.compile(WORK_PACKAGE_REF_PATTERN)
_WORK_PACKAGE_REF_HINT = (
    "pass a work package ID: a number such as 42, or a project-based ID such "
    "as 'PROJ-42' (OpenProject 17.4+)"
)


def _shown(value: Any) -> str:
    shown = repr(value)
    return shown if len(shown) <= 40 else shown[:37] + "..."


def work_package_ref(value: Any) -> int | str | None:
    """``value`` as a work package ID, or None if it isn't one.

    An int (not a bool) above 0 stays as it is, and so does a whole float
    (42.0 -> 42). A string loses surrounding whitespace and one leading "#";
    then a string pydantic's integer rules take is the numeric ID, as it was
    when the parameter was ``int`` in 1.x ("042", "+42", "42.0" and "4_2" are
    42), and a project-based ID ("PROJ-42") stays a string, in its case. No
    string is both.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int):
        return value if value > 0 else None
    if not isinstance(value, str):
        return None
    text = value.strip().removeprefix("#").strip()
    try:
        number = _INT.validate_python(text)
    except PydanticValidationError:
        pass
    else:
        return number if number > 0 else None
    if len(text) <= WORK_PACKAGE_REF_MAX_LENGTH and _WORK_PACKAGE_REF.fullmatch(text):
        return text
    return None


def not_a_work_package_ref(value: Any) -> str:
    """The explanation for a value that isn't a work package ID."""
    return f"{_WORK_PACKAGE_REF_HINT} (got {_shown(value)})"


def as_work_package_ref(value: Any) -> Any:
    """The schema validation of a work package ID (see work_package_ref):
    one plain message for the parameter, not pydantic's error per branch of
    the union. None passes, for the optional parameters."""
    if value is None:
        return None
    ref = work_package_ref(value)
    if ref is None:
        raise PydanticCustomError(
            "work_package_ref",
            _WORK_PACKAGE_REF_HINT + " (got {value})",
            {"value": _shown(value)},
        )
    return ref


_WORK_PACKAGE_ID = Annotated[int, Field(gt=0)]
_PROJECT_BASED_ID = Annotated[
    str,
    Field(pattern=WORK_PACKAGE_REF_PATTERN, max_length=WORK_PACKAGE_REF_MAX_LENGTH),
]

# A work package: its numeric ID, or a project-based ID such as "PROJ-42"
# (OpenProject 17.4+). The schema is "integer or string"; the tools resolve a
# string to the numeric ID (services/work_package_refs.py).
WorkPackageRef = Annotated[
    _WORK_PACKAGE_ID | _PROJECT_BASED_ID, BeforeValidator(as_work_package_ref)
]

# The same, for an optional parameter (None: omitted).
OptionalWorkPackageRef = Annotated[
    _WORK_PACKAGE_ID | _PROJECT_BASED_ID | None, BeforeValidator(as_work_package_ref)
]


# Names (e.g. API field names); None or [] means "the default".
NameList = Annotated[list[str] | None, BeforeValidator(as_list)]


# Tool annotations (#148): hints for MCP hosts, e.g. to skip a confirmation
# for a read-only tool or to ask before a destructive one. Per the MCP spec a
# tool without hints is treated as possibly destructive, so update_* tools
# (which overwrite fields) carry none.
READ_ONLY = ToolAnnotations(read_only_hint=True)
ADDITIVE = ToolAnnotations(read_only_hint=False, destructive_hint=False)
DESTRUCTIVE = ToolAnnotations(read_only_hint=False, destructive_hint=True)
