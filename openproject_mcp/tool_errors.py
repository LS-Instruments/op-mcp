"""How tools report failure (issue #139).

A tool that cannot do what it was asked raises a ``ToolError``. MCP clients
receive it as an error result (``isError: true``), not as text that merely
looks like one. The first line starts with a fixed category, so a client or
agent can tell kinds of failure apart; the rest is a readable explanation:

    Not found: Failed to get work package #42: The requested resource could not be found.

The categories are part of the interface (see the stability contract, #138);
the explanation after the colon is not. "Invalid input" means the request
itself is wrong: arguments the schema rejects, a value a tool or the code it
calls checked (``InvalidArgument``), or a request OpenProject refused as
invalid (400/422). A fault of op-mcp, or a response from
OpenProject it can't handle, is "Internal error", whatever exception class it
is (#275): a stray ``ValueError`` or a result model that can't hold what
OpenProject sent doesn't blame the caller. When that happens after
OpenProject applied a write, the message says so (``after_write``); when a
create's or an update's success answer holds nothing, that the item may have
been created or changed (``require_created``, ``require_updated``).

Each tool's registration (registry.py) turns whatever its body raises into an
``OpError``, before fastmcp logs it; ``ErrorCategories`` does the same for the
failures that happen outside a tool's body (arguments the schema rejects, a
dependency that can't be resolved).
"""

import logging
from collections.abc import Mapping

from fastmcp.exceptions import NotFoundError, ToolError
from fastmcp.exceptions import ValidationError as FastMCPValidationError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import ToolResult
from fastmcp.tools.function_tool import _ToolBodyError
from mcp.shared.exceptions import MCPError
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
from openproject_mcp.arguments import InvalidArgument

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


class SetupUnavailable(RuntimeError):
    """Something of the server's own setup that a call needs is missing right
    now, such as the directory OP_MCP_FILES_DIR names (#472): "Unavailable".
    The server's operator can fix it, not the caller."""


class CallersFault:
    """Mixed into an exception that stays an "Internal error", since moving it
    to another category would be breaking (docs/versioning.md), although the
    call caused it and another call avoids it: a symbolic link loop in a path
    the caller gave (#472). Its ``OpError`` is logged at DEBUG, not as a
    fault of the server."""


def category_of(exc: BaseException) -> str:
    """The category for an exception a tool could not handle.

    Only the caller's own mistakes are "Invalid input": a value op-mcp checked
    (``InvalidArgument``) or one OpenProject refused (``ValidationError``,
    400/422). Any other ``ValueError``, pydantic's ``ValidationError`` from
    building a result model included, is op-mcp's fault: "Internal error"
    (#275; arguments are validated before a tool's body runs).
    """
    if isinstance(exc, InvalidArgument | ValidationError):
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
    if isinstance(exc, FeatureUnavailable | SetupUnavailable):
        return UNAVAILABLE
    if isinstance(exc, TransportError):
        return CONNECTION_FAILED
    if isinstance(exc, ServerError):
        return SERVER_ERROR
    if isinstance(exc, OpenProjectAPIError):
        return OPENPROJECT_ERROR
    return INTERNAL_ERROR


class OpError(ToolError):
    """A failure as op-mcp reports it: the first line starts with ``category``.

    fastmcp 4 logs each failed call at the error's ``log_level``. Only an
    internal error is a fault of the server; the others are answers the client
    handles (an unknown ID, a refused request), so they are logged at DEBUG
    and don't read as faults in the operator's log (#262). ``server_fault``
    False logs an internal error the call caused at DEBUG too
    (``CallersFault``, #472).
    """

    def __init__(
        self, category: str, message: str, *, server_fault: bool | None = None
    ) -> None:
        if server_fault is None:
            server_fault = category == INTERNAL_ERROR
        level = logging.ERROR if server_fault else logging.DEBUG
        super().__init__(f"{category}: {message}", log_level=level)
        self.category = category


def failure(
    category: str, message: str, *, server_fault: bool | None = None
) -> OpError:
    """The error for a failure of kind ``category``, explained by ``message``;
    ``server_fault`` as ``OpError`` takes it."""
    return OpError(category, message, server_fault=server_fault)


def after_write(exc: BaseException, done: str, check: str) -> OpError:
    """The error for a failure after OpenProject applied a write (#277, Q6).

    OpenProject did what the call asked, but op-mcp couldn't read its answer:
    a result model that can't hold what came back, a key that is missing.
    That is op-mcp's fault, "Internal error" like any other (#275); the
    message says that the write happened and how to see it, so that the
    caller checks before retrying instead of creating a duplicate or failing
    on an item it already deleted. A failure of the request itself is not
    one of these: leave it to the tool's registration (``Area.tool`` in
    registry.py), which reports it as "Failed to <what the tool does>: ..."
    with its category (see ``failing=``).

    ``done`` is what OpenProject did ("created news entry #12"); ``check`` is
    how to see it ("Check it with get_news"), finished by "before retrying.":

        Internal error: OpenProject created news entry #12, but op-mcp
        couldn't read its answer (title: Field required). Check it with
        get_news before retrying.
    """
    return failure(
        INTERNAL_ERROR,
        f"OpenProject {done}, but op-mcp couldn't read its answer "
        f"({_reason(exc)}). {check} before retrying.",
    )


def require_created(answer: object, done: str, check: str) -> int:
    """The ID of the item a create's answer holds, or the error for a create
    whose success answer holds none (#424, decided on the issue).

    OpenProject answers every create with the item it created. A success
    answer with no body (``{}``), or an object without an ID, is a response
    op-mcp can't handle: "Internal error", never a success such as "Work
    package #None created successfully". OpenProject may have created the
    item all the same, so, as with ``after_write``, the message says so and
    how to see it, so that the caller checks before creating it twice.

    ``done`` is what OpenProject may have done ("created a work package in
    project #5"); ``check`` is how to see it ("Look for it with
    list_work_packages (project_id=5)"), finished by "before retrying.":

        Internal error: OpenProject may have created a work package in
        project #5, but its answer was empty. Look for it with
        list_work_packages (project_id=5) before retrying.
    """
    return _require_item(answer, done, check)


def require_updated(answer: object, done: str, check: str) -> int:
    """The ID of the item an update's answer holds, or the error for an
    update whose success answer holds none (#431).

    OpenProject answers every update (PATCH) with the item as it stored it,
    as it answers a create (``require_created``). A success answer with no
    body, or an object without an ID, is "Internal error", never a success
    built from nothing ("Work package #None updated successfully!", "Name:
    N/A"). OpenProject may have applied the change all the same, so the
    message says so and how to see it, so that the caller checks before
    retrying. Only updates: a delete's ``204 No Content`` is its success.

    ``done`` is what OpenProject may have done ("updated work package #5");
    ``check`` is how to see it ("Check it with get_work_package
    (work_package_id=5)"), finished by "before retrying.":

        Internal error: OpenProject may have updated work package #5, but
        its answer was empty. Check it with get_work_package
        (work_package_id=5) before retrying.
    """
    return _require_item(answer, done, check)


def answer_id(answer: object) -> int | None:
    """The ID of the item a write's answer holds (an int, never a bool), or
    None: the one rule for "the answer holds the item" (``require_created``,
    ``require_updated``, and the answers a tool only warns about)."""
    item_id = answer.get("id") if isinstance(answer, Mapping) else None
    # bool is an int in Python.
    if isinstance(item_id, int) and not isinstance(item_id, bool):
        return item_id
    return None


def missing_item(answer: object) -> str:
    """What is wrong with an answer ``answer_id`` finds no item in."""
    return "was empty" if not answer else "has no ID"


def _require_item(answer: object, done: str, check: str) -> int:
    """The ID of the item a write's answer holds, or the Internal error that
    says the write may have been applied (``require_created``,
    ``require_updated``)."""
    item_id = answer_id(answer)
    if item_id is not None:
        return item_id
    what = missing_item(answer)
    raise failure(
        INTERNAL_ERROR,
        f"OpenProject may have {done}, but its answer {what}. {check} before retrying.",
    )


def _reason(exc: BaseException) -> str:
    """Why an answer couldn't be read, on one line: each field a result model
    refused, or the exception's type and text."""
    if isinstance(exc, PydanticValidationError):
        return _schema_problems(exc)
    text = str(exc)
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


def tool_error(exc: BaseException, message: str | None = None) -> ToolError:
    """The ToolError for an exception caught in a tool; ``message`` (default:
    the exception's text) is the explanation. A ToolError passes unchanged."""
    if isinstance(exc, ToolError):
        return exc
    return failure(
        category_of(exc),
        message or str(exc) or type(exc).__name__,
        server_fault=False if isinstance(exc, CallersFault) else None,
    )


def raised_by_tool(exc: BaseException) -> BaseException:
    """The exception a tool raised, under the ones fastmcp wraps it in.

    fastmcp reports an exception from a tool as a plain ``ToolError`` ("Error
    calling tool ...") and a pydantic error from its body as a
    ``_ToolBodyError``, each raised from the original. Only those wrappers are
    skipped: the category is the one of the exception the tool raised, never
    of its deepest cause. A ``TransportError`` raised from a ``TimeoutError``
    is "Connection failed", not an internal error.
    """
    while exc.__cause__ is not None and (
        type(exc) is ToolError or isinstance(exc, _ToolBodyError)
    ):
        exc = exc.__cause__
    return exc


def to_tool_error(exc: BaseException, context: str | None = None) -> OpError:
    """The ``OpError`` reporting ``exc``: an ``OpError`` as it is, anything
    else with the category of the exception the tool raised and its text,
    after ``context`` ("Failed to get work package") when given."""
    raised = raised_by_tool(exc)
    if isinstance(raised, OpError):
        return raised
    text = str(raised) or type(raised).__name__
    return failure(
        category_of(raised),
        f"{context}: {text}" if context else text,
        server_fault=False if isinstance(raised, CallersFault) else None,
    )


class ErrorCategories(Middleware):
    """Every failed call reaches the client as an ``OpError``.

    Tools already raise one (registry.py maps what their bodies raise); this
    is the backstop for what fails around them:

    - arguments the tool's schema rejects (a wrong type, a value out of range,
      an unknown parameter) fail before the tool runs, with pydantic's own
      text: "Invalid input: <parameter>: <why>" (#148). fastmcp validates
      the arguments before the body runs and raises its ``ValidationError``
      from pydantic's only for them; a pydantic error from a tool's body
      comes as a ``_ToolBodyError`` instead, which is "Internal error" (#275);
    - anything else, such as a dependency that can't be resolved, gets the
      category of the exception the tool raised (``to_tool_error``).

    An unknown tool (fastmcp's ``NotFoundError``) and MCP protocol errors pass
    unchanged: they are not failures of a tool.
    """

    async def on_call_tool(
        self,
        context: MiddlewareContext[CallToolRequestParams],
        call_next: CallNext[CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        try:
            return await call_next(context)
        except OpError, NotFoundError, MCPError:
            raise
        except FastMCPValidationError as exc:
            # fastmcp wraps pydantic's error for the arguments, and only
            # for them (a body's is a _ToolBodyError, below).
            cause = exc.__cause__
            if isinstance(cause, PydanticValidationError):
                raise failure(INVALID_INPUT, _schema_problems(cause)) from exc
            raise to_tool_error(exc) from exc
        except Exception as exc:
            raise to_tool_error(exc) from exc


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
