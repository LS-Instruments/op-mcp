"""How tools report failure (issue #139).

A tool that cannot do what it was asked raises a ``ToolError``. MCP clients
receive it as an error result (``isError: true``), not as text that merely
looks like one. The first line starts with a fixed category, so a client or
agent can tell kinds of failure apart; the rest is a readable explanation:

    Not found: Failed to get work package #42: The requested resource could not be found.

The categories are part of the interface (see the stability contract, #138);
the explanation after the colon is not.
"""

import logging

from fastmcp.exceptions import ToolError
from fastmcp.exceptions import ValidationError as FastMCPValidationError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import ToolResult
from mcp.types import CallToolRequestParams
from pydantic import ValidationError as PydanticValidationError

from openproject_mcp.api.errors import (
    AuthError,
    Conflict,
    FeatureUnavailable,
    NotFound,
    OpenProjectAPIError,
    ServerError,
    TransportError,
    ValidationError,
)

INVALID_INPUT = "Invalid input"
NOT_FOUND = "Not found"
ACCESS_DENIED = "Access denied"
CONFLICT = "Conflict"
UNAVAILABLE = "Unavailable"
CONNECTION_FAILED = "Connection failed"
SERVER_ERROR = "OpenProject server error"
OPENPROJECT_ERROR = "OpenProject error"
INTERNAL_ERROR = "Internal error"

CATEGORIES = (
    INVALID_INPUT,
    NOT_FOUND,
    ACCESS_DENIED,
    CONFLICT,
    UNAVAILABLE,
    CONNECTION_FAILED,
    SERVER_ERROR,
    OPENPROJECT_ERROR,
    INTERNAL_ERROR,
)


def category_of(exc: BaseException) -> str:
    """The category for an exception a tool could not handle."""
    if isinstance(exc, ValidationError | ValueError):
        return INVALID_INPUT
    # Local files, from a path the caller gave (attachments). Only these
    # subclasses: connection errors are OSErrors too.
    if isinstance(exc, FileNotFoundError):
        return NOT_FOUND
    if isinstance(exc, PermissionError):
        return ACCESS_DENIED
    if isinstance(exc, IsADirectoryError | NotADirectoryError):
        return INVALID_INPUT
    if isinstance(exc, NotFound):
        return NOT_FOUND
    if isinstance(exc, AuthError):
        return ACCESS_DENIED
    if isinstance(exc, Conflict):
        return CONFLICT
    if isinstance(exc, FeatureUnavailable):
        return UNAVAILABLE
    if isinstance(exc, TransportError):
        return CONNECTION_FAILED
    if isinstance(exc, ServerError):
        return SERVER_ERROR
    if isinstance(exc, OpenProjectAPIError):
        return OPENPROJECT_ERROR
    return INTERNAL_ERROR


def failure(category: str, message: str) -> ToolError:
    """A ToolError whose first line starts with ``category``.

    fastmcp 4 logs each failed call at the error's ``log_level`` (ERROR by
    default). Only an internal error is a fault of the server; the others are
    answers the client handles (an unknown ID, a refused request), so they are
    logged at DEBUG and don't read as faults in the operator's log (#262).
    """
    level = logging.ERROR if category == INTERNAL_ERROR else logging.DEBUG
    return ToolError(f"{category}: {message}", log_level=level)


def invalid_input(message: str) -> ToolError:
    """The request itself is wrong (a bad value, a missing argument)."""
    return failure(INVALID_INPUT, message)


def tool_error(exc: BaseException, message: str | None = None) -> ToolError:
    """The ToolError for an exception caught in a tool; ``message`` (default:
    the exception's text) is the explanation. A ToolError passes unchanged."""
    if isinstance(exc, ToolError):
        return exc
    return failure(category_of(exc), message or str(exc) or type(exc).__name__)


class SchemaErrors(Middleware):
    """Arguments the tool's schema rejects (a wrong type, a value out of range,
    an unknown parameter) fail before the tool runs, with pydantic's own text.
    Report them like every other failure: "Invalid input: <parameter>: <why>"."""

    async def on_call_tool(
        self,
        context: MiddlewareContext[CallToolRequestParams],
        call_next: CallNext[CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        try:
            return await call_next(context)
        except FastMCPValidationError as exc:
            # fastmcp wraps pydantic's error for the arguments; anything else
            # it reports this way is not about the tool's schema.
            cause = exc.__cause__
            if isinstance(cause, PydanticValidationError):
                raise invalid_input(_schema_problems(cause)) from exc
            raise


def _schema_problems(exc: PydanticValidationError) -> str:
    problems = []
    for error in exc.errors():
        location = [str(part) for part in error.get("loc", ())]
        name = ".".join(location) or "arguments"
        reason = (
            "unknown parameter"
            if error.get("type") == "unexpected_keyword_argument"
            else error.get("msg", "invalid")
        )
        problems.append(f"{name}: {reason}")
    return "; ".join(problems)
