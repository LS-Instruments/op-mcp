"""Validate tool arguments against the tool function's signature (issue #36).

Tool parameters are flat ``Annotated[type, Field(...)]`` arguments, so their
constraints live in the signature. FastMCP validates calls with Pydantic from
that signature; this helper builds the same Pydantic model, so tests can check
the rules without calling the tool. The client a tool takes
(``client: OpenProjectClient = CLIENT``, #274) is not an argument: FastMCP
passes it, and it is not in the input schema.
"""

import inspect

from pydantic import create_model

from openproject_mcp.deps import CLIENT


def args_model(tool):
    fields = {}
    for name, param in inspect.signature(tool).parameters.items():
        if param.default is CLIENT:
            continue
        default = ... if param.default is inspect.Parameter.empty else param.default
        fields[name] = (param.annotation, default)
    return create_model(f"{tool.__name__}_arguments", **fields)


def validate_args(tool, **arguments):
    """Validated arguments (a Pydantic model instance); raises ValidationError."""
    return args_model(tool).model_validate(arguments)
