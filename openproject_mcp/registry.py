"""How tools are registered (#274).

Each tool module defines one ``Area`` and registers its tools on it:

    AREA = Area("versions", "Versions")

    @AREA.tool(annotations=READ_ONLY)
    async def list_versions(...) -> str:
        \"\"\"The description clients see: the whole docstring.\"\"\"

``openproject_mcp.tools.AREAS`` lists the areas in the order clients list the
tools; ``create_server`` (server.py) gives each server a fresh provider per
area. The decorator returns a wrapper around the function: called over MCP or
directly, a tool fails with an ``OpError`` whose first line starts with its
category (tool_errors.py).
"""

import functools
import inspect
import string
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, NoReturn

from fastmcp.server.providers import LocalProvider
from fastmcp.tools import tool as fastmcp_tool
from fastmcp.utilities.types import NotSet
from mcp.types import ToolAnnotations

from openproject_mcp.tool_errors import raised_by_tool, to_tool_error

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
    ) -> Callable[[ToolFunction], ToolFunction]:
        """Register the decorated async function as a tool of this area.

        - The description is the whole docstring (fastmcp would end it at the
          first section, such as ``Example:``, #262).
        - ``annotations`` is required, so leaving it out is a decision:
          ``READ_ONLY``, ``ADDITIVE``, ``DESTRUCTIVE`` (params.py) or None.
        - ``title`` defaults to the name in title case (``default_title``).
        - ``experimental`` tags a tool outside semantic versioning; its
          description must start with "Experimental".
        - A tool returning ``str`` publishes no output schema: its text is
          meant to be read, not parsed.
        - ``failing`` says what the tool was doing, for an error its body
          doesn't map itself: "get work package #{work_package_id}" gives
          "Not found: Failed to get work package #42: ...". It may name the
          tool's parameters; the default is the tool's name in words.
        """

        def register(fn: ToolFunction) -> ToolFunction:
            if not inspect.iscoroutinefunction(fn):
                raise TypeError(f"{fn.__name__}: a tool must be an async function")
            returns = inspect.signature(fn, eval_str=True).return_annotation
            failing_text = _failing(fn, failing)

            @functools.wraps(fn)
            async def call(*args: Any, **kwargs: Any) -> Any:
                # Outside the try: arguments the function doesn't take (a
                # direct call; over MCP the schema rejects them first) are the
                # caller's mistake, a TypeError, not a failure of the tool.
                running = fn(*args, **kwargs)
                try:
                    return await running
                except Exception as exc:
                    _reraise(exc, f"Failed to {failing_text(*args, **kwargs)}")

            fastmcp_tool(
                name=fn.__name__,
                title=title or default_title(fn.__name__),
                description=inspect.getdoc(fn),
                tags={EXPERIMENTAL} if experimental else set(),
                annotations=annotations,
                output_schema=None if returns is str else NotSet,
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
