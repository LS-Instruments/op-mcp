"""``InvalidArgument``: a value the caller passed is wrong (#275).

Whatever checks a value a tool was given -- the tool itself, or the code it
calls (services, paging, local files) -- raises ``InvalidArgument`` when it
is wrong, and the tool reports "Invalid input" (``tool_errors.category_of``).
The tool's registration adds what the tool was doing, so every argument error
a tool raises reads the same way (#440):

    Invalid input: Failed to update project: no field to update: pass at
    least one of name, identifier, description, public, parent_id

Only the arguments the input schema rejects read otherwise, before the tool
runs: "Invalid input: <parameter>: <why>". Any other ``ValueError`` is a fault
of op-mcp, or of what OpenProject sent, and reads "Internal error": changing
the call won't fix it.
"""


class InvalidArgument(ValueError):
    """A value the caller passed is wrong: out of range, not one of the
    allowed choices, or in conflict with another. The message says which, and
    how to fix the call."""


def nothing_to_update(*fields: str) -> InvalidArgument:
    """The error for an update call that names no field to change: it lists
    the parameters the call can pass."""
    return InvalidArgument(
        f"no field to update: pass at least one of {', '.join(fields)}"
    )
