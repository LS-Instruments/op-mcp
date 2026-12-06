"""Registering tools with Area.tool, and the client dependency (#274)."""

import asyncio
import gc
import inspect
import logging
import warnings
from contextlib import asynccontextmanager
from typing import Annotated

import pytest
from fastmcp import Client, FastMCP
from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from pydantic import Field

import openproject_mcp.server as server
from openproject_mcp import deps
from openproject_mcp.api.errors import (
    FeatureUnavailable,
    OpenProjectAPIError,
    TransportError,
)
from openproject_mcp.client_factory import ClientFactory
from openproject_mcp.params import DESTRUCTIVE, READ_ONLY
from openproject_mcp.registry import Area, default_title
from openproject_mcp.tool_errors import ErrorCategories, OpError, failure


def _area() -> Area:
    """A test area with a few tools."""
    area = Area("samples", "Samples")

    @area.tool(annotations=READ_ONLY)
    async def get_sample(
        sample_id: Annotated[int, Field(gt=0, description="Sample ID")],
    ) -> str:
        """Get one sample.

        Example:
            {"sample_id": 1}
        """
        if sample_id == 404:
            raise OpenProjectAPIError(404, "no such sample")
        if sample_id == 408:
            try:
                raise TimeoutError()
            except TimeoutError as e:
                raise TransportError("Network error: TimeoutError") from e
        if sample_id == 409:
            raise failure("Conflict", "already taken")
        return f"sample {sample_id}"

    @area.tool(
        annotations=DESTRUCTIVE,
        title="Remove a sample",
        experimental=True,
        failing="delete sample #{sample_id}",
    )
    async def delete_sample(sample_id: int, force: bool = False) -> str:
        """Experimental: delete a sample."""
        raise KeyError("bug")

    @area.tool(annotations=None)
    async def whoami(client=deps.CLIENT) -> str:
        """The client's name."""
        return client.name

    return area


AREA = _area()


async def _listing(area: Area) -> dict:
    async with Client(FastMCP("t", providers=[area.provider()])) as client:
        return {tool.name: tool for tool in await client.list_tools()}


async def test_the_listing_is_what_the_helper_was_given():
    tools = await _listing(AREA)
    assert list(tools) == ["get_sample", "delete_sample", "whoami"]
    get, delete, whoami = tools.values()
    # The whole docstring: fastmcp alone would stop at "Example:" (#262).
    assert get.description == inspect.getdoc(AREA.tools[0])
    assert "Example:" in get.description
    assert (get.title, delete.title) == ("Get Sample", "Remove a sample")
    assert get.annotations.read_only_hint is True
    assert delete.annotations.destructive_hint is True
    assert whoami.annotations is None
    assert get.output_schema is None
    assert get.meta == {"fastmcp": {"tags": []}}
    assert delete.meta == {"fastmcp": {"tags": ["experimental"]}}
    assert list(get.input_schema["properties"]) == ["sample_id"]
    # The injected client is not a parameter the caller sees.
    assert whoami.input_schema["properties"] == {}


def test_default_title():
    assert default_title("list_work_packages") == "List Work Packages"


def test_annotations_must_be_given():
    with pytest.raises(TypeError, match="annotations"):
        Area("x", "X").tool()  # type: ignore[call-arg]


def test_a_tool_must_be_async():
    def sync() -> str:
        """Sync."""
        return ""

    with pytest.raises(TypeError, match="async"):
        Area("x", "X").tool(annotations=None)(sync)  # type: ignore[arg-type]


def test_failing_may_name_only_parameters():
    async def tool(sample_id: int) -> str:
        """Doc."""
        return ""

    with pytest.raises(TypeError, match="project_id"):
        Area("x", "X").tool(annotations=None, failing="get #{project_id}")(tool)


def test_the_wrapper_keeps_what_tools_and_docs_read():
    get = AREA.tools[0]
    assert get.__name__ == "get_sample"
    assert get.__module__ == __name__
    assert list(inspect.signature(get).parameters) == ["sample_id"]
    assert inspect.iscoroutinefunction(get)


async def test_a_direct_call_runs_the_tool():
    assert await AREA.tools[0](sample_id=3) == "sample 3"
    assert await AREA.tools[0](3) == "sample 3"


@pytest.mark.parametrize(
    ("arguments", "message", "level"),
    [
        (
            {"sample_id": 404},
            "Not found: Failed to get sample: no such sample",
            logging.DEBUG,
        ),
        (
            {"sample_id": 408},
            "Connection failed: Failed to get sample: Network error: TimeoutError",
            logging.DEBUG,
        ),
        ({"sample_id": 409}, "Conflict: already taken", logging.DEBUG),
    ],
)
async def test_what_a_tool_raises_becomes_an_op_error(arguments, message, level):
    with pytest.raises(OpError) as caught:
        await AREA.tools[0](**arguments)
    assert str(caught.value).startswith(message), str(caught.value)
    assert caught.value.log_level == level


async def test_an_op_error_passes_unchanged():
    with pytest.raises(OpError) as caught:
        await AREA.tools[0](sample_id=409)
    assert caught.value.__cause__ is None


async def test_failing_names_what_the_tool_was_doing():
    with pytest.raises(OpError) as caught:
        await AREA.tools[1](7)
    assert str(caught.value) == "Internal error: Failed to delete sample #7: 'bug'"
    assert caught.value.log_level == logging.ERROR
    assert isinstance(caught.value.__cause__, KeyError)


async def test_cancellation_is_not_an_error():
    area = Area("x", "X")

    @area.tool(annotations=None)
    async def wait() -> str:
        """Doc."""
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await wait()


def test_each_provider_is_new():
    assert AREA.provider() is not AREA.provider()


class _Client:
    """A fake OpenProject client; like the real one, an async context manager."""

    def __init__(self, name: str):
        self.name = name
        self.closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        self.closed = True

    async def aclose(self):
        self.closed = True


def _app(client, *areas: Area, **options) -> FastMCP:
    @asynccontextmanager
    async def lifespan(app):
        yield {"clients": ClientFactory.serving(client)}

    return FastMCP(
        "t",
        providers=[area.provider() for area in areas],
        middleware=[ErrorCategories()],
        lifespan=lifespan,
        **options,
    )


async def test_the_client_comes_from_the_servers_lifespan():
    first, second = _Client("first"), _Client("second")
    for client in (first, second):
        async with Client(_app(client, AREA)) as session:
            for _ in range(2):
                result = await session.call_tool("whoami", {})
                assert result.content[0].text == client.name
    # Lent for each call, never entered: the lifespan owns the client.
    assert not first.closed and not second.closed


async def test_a_caller_cannot_pass_the_client():
    async with Client(_app(_Client("real"), AREA)) as session:
        result = await session.call_tool(
            "whoami", {"client": "forged"}, raise_on_error=False
        )
    assert result.is_error
    assert result.content[0].text.startswith("Invalid input: client: ")


async def test_get_client_outside_a_request_is_the_process_wide_client(monkeypatch):
    fake = _Client("process")
    monkeypatch.setattr(server, "_client", fake)
    assert deps.get_client() is fake
    # In a request of a server whose lifespan has no client, the same.
    async with Client(FastMCP("t", providers=[AREA.provider()])) as session:
        result = await session.call_tool("whoami", {})
    assert result.content[0].text == "process"


def _broken():
    raise RuntimeError("no database")


BROKEN = Depends(_broken)


@pytest.mark.parametrize("mask_error_details", [False, True])
async def test_a_failed_dependency_is_an_internal_error(mask_error_details):
    area = Area("x", "X")

    @area.tool(annotations=None)
    async def needs(value=BROKEN) -> str:
        """Doc."""
        return value

    app = _app(_Client("c"), area, mask_error_details=mask_error_details)
    async with Client(app) as session:
        result = await session.call_tool("needs", {}, raise_on_error=False)
    assert result.is_error
    assert result.content[0].text == (
        "Internal error: Failed to resolve dependency 'value' for needs"
    )


@pytest.mark.parametrize("mask_error_details", [False, True])
async def test_errors_reach_the_client_with_their_category(mask_error_details):
    app = _app(_Client("c"), AREA, mask_error_details=mask_error_details)
    async with Client(app) as session:
        result = await session.call_tool(
            "delete_sample", {"sample_id": 3}, raise_on_error=False
        )
    assert result.is_error
    assert result.content[0].text == "Internal error: Failed to delete sample #3: 'bug'"


def test_op_error_is_a_tool_error():
    assert issubclass(OpError, ToolError)


async def test_a_direct_call_with_unknown_arguments_is_a_type_error():
    """Over MCP the schema rejects them; called directly, it's the caller's bug."""
    with pytest.raises(TypeError, match="sample_ids"):
        await AREA.tools[0](sample_ids=[1])


async def test_get_client_in_a_server_whose_lifespan_yields_nothing(monkeypatch):
    @asynccontextmanager
    async def lifespan(app):
        yield

    fake = _Client("process")
    monkeypatch.setattr(server, "_client", fake)
    app = FastMCP("t", providers=[AREA.provider()], lifespan=lifespan)
    async with Client(app) as session:
        result = await session.call_tool("whoami", {})
    assert result.content[0].text == "process"


# --- requires=: a tool that needs a newer OpenProject ------------------------


class _Server:
    """A fake OpenProject client: its version (None: hidden from this key)
    and what get_sprint does."""

    def __init__(self, version: str | None, error: Exception | None = None):
        self.version, self.error, self.sprint_calls = version, error, 0

    async def test_connection(self):
        return {"coreVersion": self.version} if self.version else {}

    async def get_sprint(self, sprint_id):
        self.sprint_calls += 1
        if self.error:
            raise self.error
        return {"id": sprint_id}


def _gated_area() -> Area:
    area = Area("gated", "Gated")

    @area.tool(annotations=READ_ONLY, requires="sprints", failing="get #{sprint_id}")
    async def get_gated(sprint_id: int, client=deps.CLIENT) -> str:
        """Doc."""
        return f"sprint {(await client.get_sprint(sprint_id))['id']}"

    return area


GATED = _gated_area()


async def test_requires_refuses_before_the_body_runs():
    old = _Server("16.6.10")
    with pytest.raises(OpError) as caught:
        await GATED.tools[0](1, client=old)
    assert str(caught.value) == (
        "Unavailable: Sprints and backlogs need OpenProject 17.3 or later; "
        "this server runs 16.6.10."
    )
    assert isinstance(caught.value.__cause__, FeatureUnavailable)
    assert old.sprint_calls == 0


async def test_a_refused_call_leaves_no_coroutine_unawaited():
    # The wrapper creates the body's coroutine before the gate refuses the
    # call; left unawaited, Python warns when it is collected.
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(OpError):
            await GATED.tools[0](1, client=_Server("16.6.10"))
        gc.collect()
    assert not [w for w in caught if issubclass(w.category, RuntimeWarning)], [
        str(w.message) for w in caught
    ]


async def test_requires_lets_a_new_enough_server_through():
    assert await GATED.tools[0](7, client=_Server("17.9.8")) == "sprint 7"
    # A 404 there is about the resource, not the feature.
    with pytest.raises(OpError) as caught:
        await GATED.tools[0](
            7, client=_Server("17.9.8", OpenProjectAPIError(404, "no such sprint"))
        )
    assert str(caught.value) == "Not found: Failed to get #7: no such sprint"


async def test_requires_explains_a_404_when_the_version_is_hidden():
    hidden = _Server(None, OpenProjectAPIError(404, "x"))
    with pytest.raises(OpError) as caught:
        await GATED.tools[0](sprint_id=1, client=hidden)
    assert str(caught.value).startswith(
        "Unavailable: Sprints and backlogs are not available here: they need "
        "OpenProject 17.3 or later"
    )
    assert hidden.sprint_calls == 1


async def test_requires_gates_with_the_servers_client():
    async with Client(_app(_Server("15.5.1"), GATED)) as session:
        result = await session.call_tool(
            "get_gated", {"sprint_id": 1}, raise_on_error=False
        )
    assert result.is_error
    assert result.content[0].text.startswith("Unavailable: Sprints and backlogs need")
    async with Client(_app(_Server("17.9.8"), GATED)) as session:
        result = await session.call_tool("get_gated", {"sprint_id": 3})
    assert result.content[0].text == "sprint 3"


def test_requires_names_a_known_feature_and_needs_the_client():
    async def no_client(sprint_id: int) -> str:
        """Doc."""
        return ""

    async def with_client(client=deps.CLIENT) -> str:
        """Doc."""
        return ""

    with pytest.raises(TypeError, match="client parameter"):
        Area("x", "X").tool(annotations=None, requires="sprints")(no_client)
    with pytest.raises(TypeError, match="compat.FEATURES"):
        Area("x", "X").tool(annotations=None, requires="wikis")(with_client)
