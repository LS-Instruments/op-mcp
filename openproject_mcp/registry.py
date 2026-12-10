"""How tools are registered (#274).

Each tool module defines one ``Area`` and registers its tools on it:

    AREA = Area("versions", "Versions")

    @AREA.tool(annotations=READ_ONLY)
    async def list_versions(...) -> VersionList:
        \"\"\"The description clients see: the whole docstring.\"\"\"

``openproject_mcp.tools.AREAS`` lists the areas in the order clients list the
tools; ``create_server`` (server.py) gives each server a fresh provider per
area. The decorator returns a wrapper around the function: called over MCP or
directly, a tool fails with an ``OpError`` whose first line starts with its
category (tool_errors.py).

A tool returns a result model (``openproject_mcp.results``, ADR 0002): the
wrapper renders it (``openproject_mcp.presentation``) and returns a
``ToolResult`` with the Markdown as its one text block and the model's JSON
dump as ``structuredContent``, described by the output schema fastmcp infers
from the function's return annotation. A tool returning ``str`` would send
its text alone, with no output schema: none does since #277, and
``PENDING`` in tests/test_tool_contract.py, which would list it, stays
empty.

A tool that needs a feature newer than the oldest supported OpenProject
(``compat.FEATURES``) says so with ``requires=``: the wrapper checks the
server before the body runs and explains a 404 that means the feature is
missing, so the body handles neither.
"""

import functools
import inspect
import string
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, NoReturn

from fastmcp.server.providers import LocalProvider
from fastmcp.tools import ToolResult
from fastmcp.tools import tool as fastmcp_tool
from fastmcp.utilities.types import NotSet
from mcp.types import TextContent, ToolAnnotations

from openproject_mcp import compat
from openproject_mcp.presentation import has_renderer, render
from openproject_mcp.results import ResultModel
from openproject_mcp.tool_errors import (
    UNAVAILABLE,
    failure,
    raised_by_tool,
    to_tool_error,
)

# FastMCP tag marking a tool outside semantic versioning (docs/versioning.md, #138).
EXPERIMENTAL = "experimental"

ToolFunction = Callable[..., Awaitable[Any]]


def default_title(name: str) -> str:
    """The title clients show for a tool: its name in title case, the one
    fastmcp derives when a tool has none ("list_versions" -> "List Versions").
    Set explicitly, so a change in fastmcp can't change tools/list."""
    return name.replace("_", " ").replace("-", " ").title()


def _reraise(exc: Exception, context: str) -> NoReturn:
    """Raise ``exc`` as the OpError that reports it (an OpError as it is)."""
    error = to_tool_error(exc, context)
    if error is raised_by_tool(exc):
        raise error
    raise error from exc


def _failing(fn: ToolFunction, template: str | None) -> Callable[..., str]:
    """What the tool was doing, from ``template`` and the call's arguments,
    for the explanation of an error the tool body didn't map itself:
    "Failed to <that>: <the error>"."""
    name = fn.__name__
    default = name.replace("_", " ")
    if template is None:
        return lambda *args, **kwargs: default
    signature = inspect.signature(fn)
    fields = {f for _, f, _, _ in string.Formatter().parse(template) if f}
    unknown = fields - set(signature.parameters)
    if unknown:
        raise TypeError(f"{name}: failing= names no parameter {sorted(unknown)}")

    def failing(*args: Any, **kwargs: Any) -> str:
        try:
            bound = signature.bind_partial(*args, **kwargs)
            bound.apply_defaults()
            return template.format_map(bound.arguments)
        except TypeError, ValueError, KeyError:  # a direct call with bad arguments
            return default

    return failing


def _client_of(fn: ToolFunction, feature: str | None) -> Callable[..., Any]:
    """The OpenProject client a call of ``fn`` was given, for the ``requires=``
    gate: over MCP fastmcp passes it as the keyword ``client``, a direct call
    as an argument. Raises TypeError at registration for a gated tool that
    doesn't take one, or a feature compat doesn't know."""
    name = fn.__name__
    if feature is None:
        return lambda *args, **kwargs: None
    if feature not in compat.FEATURES:
        raise TypeError(f"{name}: requires= names no feature of compat.FEATURES")
    signature = inspect.signature(fn)
    if "client" not in signature.parameters:
        raise TypeError(
            f"{name}: requires= needs the client parameter "
            "(client: OpenProjectClient = CLIENT)"
        )

    def client(*args: Any, **kwargs: Any) -> Any:
        return signature.bind_partial(*args, **kwargs).arguments.get("client")

    return client


async def _require(running: Awaitable[Any], client: Any, feature: str) -> None:
    """Refuse the call, before the tool's body runs, on a server known not to
    offer ``feature`` (compat.require): "Unavailable: <why>"."""
    try:
        await compat.require(client, feature)
    except BaseException as exc:
        if inspect.iscoroutine(running):
            running.close()  # never started: don't leave it un-awaited
        if isinstance(exc, compat.FeatureUnavailable):
            raise to_tool_error(exc) from exc
        raise


async def _explain_unavailable(client: Any, feature: str, exc: Exception) -> None:
    """Report a 404 that likely means ``feature`` is missing as such, when the
    server's version couldn't be checked first (compat.explain_unavailable)."""
    if explained := await compat.explain_unavailable(client, feature, exc):
        raise failure(UNAVAILABLE, explained) from exc


def _result_model(fn: ToolFunction) -> type[ResultModel] | None:
    """The result model ``fn`` returns, or None for a tool returning ``str``.

    Raises TypeError for any other return annotation, and for a result model
    without a renderer: the error shows at import, not on the first call.
    """
    returns = inspect.signature(fn, eval_str=True).return_annotation
    if returns is str:
        return None
    if not (isinstance(returns, type) and issubclass(returns, ResultModel)):
        given = "nothing" if returns is inspect.Signature.empty else repr(returns)
        raise TypeError(
            f"{fn.__name__}: a tool returns a result model "
            f"(openproject_mcp/results/) or str; its annotation says {given}"
        )
    if not has_renderer(returns):
        raise TypeError(
            f"{fn.__name__}: {returns.__name__} has no renderer; register one "
            "with @render.register in openproject_mcp/presentation/"
        )
    return returns


def _respond(fn: ToolFunction, model: type[ResultModel], result: Any) -> ToolResult:
    """What a tool returning ``model`` sends: the Markdown rendered from the
    result as its one text block, and the result's JSON dump as
    ``structuredContent`` (ADR 0002, D1 (a) and D8)."""
    if not isinstance(result, model):
        raise TypeError(
            f"{fn.__name__} returned {type(result).__name__}, not {model.__name__}"
        )
    return ToolResult(
        content=[TextContent(type="text", text=render(result))],
        structured_content=result.model_dump(mode="json"),
    )


@dataclass(eq=False)
class Area:
    """The tools of one module, in the order they are registered.

    ``name`` is the module's name (``"work_packages"``); ``section`` is the
    title of its section in docs/tools.md.
    """

    name: str
    section: str
    tools: list[ToolFunction] = field(default_factory=list, init=False, repr=False)

    def tool(
        self,
        *,
        annotations: ToolAnnotations | None,
        title: str | None = None,
        experimental: bool = False,
        failing: str | None = None,
        requires: str | None = None,
    ) -> Callable[[ToolFunction], ToolFunction]:
        """Register the decorated async function as a tool of this area.

        - The description is the whole docstring (fastmcp would end it at the
          first section, such as ``Example:``, #262).
        - ``annotations`` is required, so leaving it out is a decision:
          ``READ_ONLY``, ``ADDITIVE``, ``DESTRUCTIVE`` (params.py) or None.
        - ``title`` defaults to the name in title case (``default_title``).
        - ``experimental`` tags a tool outside semantic versioning; its
          description must start with "Experimental".
        - The function returns a result model with a renderer: the tool
          publishes the output schema fastmcp infers from the return
          annotation, and the wrapper returns the rendered Markdown and the
          model's JSON dump (``structuredContent``). Rendering is inside the
          error mapping below. A function returning ``str`` (none since
          #277) publishes no output schema. Any other return annotation is
          refused at registration.
        - ``failing`` says what the tool was doing, for an error its body
          doesn't map itself: "get work package #{work_package_id}" gives
          "Not found: Failed to get work package #42: ...". It may name the
          tool's parameters; the default is the tool's name in words.
        - ``requires`` names a feature of ``compat.FEATURES`` the tool needs
          ("sprints"); the tool must take ``client``. Before the body runs,
          a server known not to offer it refuses the call ("Unavailable:
          Sprints and backlogs need OpenProject 17.3 or later; ..."), and a
          404 from a server whose version this API key can't see is
          explained as the feature missing (compat.explain_unavailable).
          docs/compatibility.md reads it for the tool's minimum version.
        """

        def register(fn: ToolFunction) -> ToolFunction:
            if not inspect.iscoroutinefunction(fn):
                raise TypeError(f"{fn.__name__}: a tool must be an async function")
            model = _result_model(fn)
            failing_text = _failing(fn, failing)
            client_of = _client_of(fn, requires)

            # fastmcp reads the signature through functools.wraps'
            # __wrapped__: the parameters, and the return annotation it infers
            # the output schema from, are the function's own.
            @functools.wraps(fn)
            async def call(*args: Any, **kwargs: Any) -> Any:
                # Outside the try: arguments the function doesn't take (a
                # direct call; over MCP the schema rejects them first) are the
                # caller's mistake, a TypeError, not a failure of the tool.
                running = fn(*args, **kwargs)
                try:
                    if requires is not None:
                        await _require(running, client_of(*args, **kwargs), requires)
                    result = await running
                    if model is None:
                        return result
                    return _respond(fn, model, result)
                except Exception as exc:
                    if requires is not None:
                        client = client_of(*args, **kwargs)
                        await _explain_unavailable(client, requires, exc)
                    _reraise(exc, f"Failed to {failing_text(*args, **kwargs)}")

            fastmcp_tool(
                name=fn.__name__,
                title=title or default_title(fn.__name__),
                description=inspect.getdoc(fn),
                tags={EXPERIMENTAL} if experimental else set(),
                annotations=annotations,
                # None: fastmcp would publish {"result": string} for str.
                output_schema=None if model is None else NotSet,
            )(call)
            self.tools.append(call)
            return call

        return register

    def provider(self) -> LocalProvider:
        """A new provider with this area's tools, for one server."""
        provider = LocalProvider()
        for fn in self.tools:
            provider.add_tool(fn)
        return provider
