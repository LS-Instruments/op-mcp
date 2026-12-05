"""What tools are given rather than look up (#274).

``CLIENT`` is the OpenProject client as a FastMCP dependency: a tool declares
``client: OpenProjectClient = CLIENT`` and FastMCP passes the client of the
server handling the call, which its lifespan created (server.py). The
parameter stays out of the tool's input schema.

``get_client()`` is the same lookup for code that calls it: inside an MCP
request it returns the server's client; outside one (a tool function called
directly, as most unit tests do) it returns the process-wide client that
``server.set_client`` sets, or creates it from the settings. That fallback is
the bridge while the tool modules still call ``get_client()``; the tests that
fake the client by replacing ``<tool module>.get_client`` keep working.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastmcp.dependencies import Depends
from fastmcp.server.dependencies import get_context

from openproject_mcp.client import OpenProjectClient


def get_client() -> OpenProjectClient:
    """The OpenProject client for the current call."""
    try:
        context = get_context()
    except RuntimeError:  # not in an MCP request
        context = None
    # What the server's lifespan yielded: None for a lifespan that yields nothing.
    lifespan = context.lifespan_context if context is not None else None
    if isinstance(lifespan, dict) and lifespan.get("client") is not None:
        return lifespan["client"]  # type: ignore[no-any-return]
    from openproject_mcp import server  # imports the tools, which import this

    return server.get_client()


@asynccontextmanager
async def _lend_client() -> AsyncIterator[OpenProjectClient]:
    """The client, lent for one call.

    Not ``Depends(get_client)``: the client is an async context manager, and
    FastMCP enters a dependency that is one and exits it after the call,
    which would close the server's pooled HTTP session after every tool call.
    The server's lifespan closes it, once.
    """
    yield get_client()


CLIENT: OpenProjectClient = Depends(_lend_client)
