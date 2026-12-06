"""``InvalidArgument``: a value the caller passed is wrong (#275).

Code below the tools (services, paging) checks some of the values a tool
passes on from its arguments. When one is wrong, it raises
``InvalidArgument``, and the tool reports "Invalid input"
(``tool_errors.category_of``). Any other ``ValueError`` is a fault of op-mcp,
or of what OpenProject sent, and reads "Internal error": changing the call
won't fix it.

Tools reject bad input themselves with ``tool_errors.invalid_input``; this
exception is for the layers that know nothing of the tools.
"""


class InvalidArgument(ValueError):
    """A value the caller passed is wrong: out of range, not one of the
    allowed choices, or in conflict with another. The message says which, for
    the caller to fix the call."""
