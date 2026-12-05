"""Shared test setup.

Unit tests never use the real OpenProject client: a guard client is installed
for the whole run (see _NoNetworkClient), so a test that forgets to fake the
client fails loudly instead of possibly reaching a server configured in .env.
No credentials or environment variables are needed to import the server.

Integration tests (marked ``integration``) use the ``openproject_target``
fixture, which needs one of:

- ``OPENPROJECT_DOCKER=1``: a disposable OpenProject container
  (tests/openproject_container.py). Optional: ``OPENPROJECT_DOCKER_IMAGE``,
  ``OPENPROJECT_DOCKER_KEEP=1`` to keep and reuse the container between runs.
- ``OPENPROJECT_SMOKE=1`` + ``OPENPROJECT_TEST_PROJECT_ID`` (+ optional
  ``OPENPROJECT_TEST_TYPE_ID``) and real credentials: a live instance.

Without either they are skipped, so the default run stays network-free.
"""

import contextlib
import inspect
import os
import types
from dataclasses import dataclass

import aiohttp
import aioresponses.core
import pytest

import openproject_mcp.server as server


def _patch_aioresponses_for_aiohttp_3_14() -> None:
    """Let aioresponses 0.7.9 build responses on aiohttp 3.14 (#229).

    aiohttp 3.14 added a required keyword argument, ``stream_writer``, to
    ``ClientResponse.__init__``. aioresponses 0.7.9, the newest release, doesn't
    pass it, so every mocked request fails with a TypeError. A fresh
    ``uvx op-mcp`` install gets aiohttp 3.14, so the tests must run on it.

    Only when aiohttp requires the argument, aioresponses gets a ClientResponse
    subclass that supplies it. aioresponses builds its responses as already
    sent (``writer=None``), and then aiohttp only reads
    ``stream_writer.output_size``. On aiohttp 3.13 and older nothing changes.

    TODO(#229): remove this once an aioresponses release supports aiohttp 3.14
    (then require that release in pyproject.toml's dev extra).
    """
    parameter = inspect.signature(aiohttp.ClientResponse.__init__).parameters.get(
        "stream_writer"
    )
    if parameter is None or parameter.default is not inspect.Parameter.empty:
        return

    class _ClientResponse(aiohttp.ClientResponse):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("stream_writer", types.SimpleNamespace(output_size=0))
            super().__init__(*args, **kwargs)

    aioresponses.core.ClientResponse = _ClientResponse


_patch_aioresponses_for_aiohttp_3_14()


def _rerun_the_lifespan_for_each_in_process_session() -> None:
    """Run the server lifespan for every in-process ``Client(server.mcp)`` (#229).

    fastmcp's ``FastMCP._lifespan_manager`` marks the lifespan as running
    (``_lifespan_result_set``) and clears the mark only when the lifespan exits
    without an exception. Its in-process transport cancels the session's task
    group before it leaves the lifespan, and since fastmcp 2.14 the lifespan
    also exits a Docket, which awaits and so gets the CancelledError. The mark
    then stays set, and every later in-process session of the run skips the
    lifespan: op-mcp's startup (create the client from the settings) and
    shutdown (close it) silently stop running, and tests that check them fail
    depending on which tests ran before.

    Servers that op-mcp runs (stdio, HTTP) enter the lifespan once per process,
    so only the tests are affected. This wrapper clears the mark however the
    lifespan exits, as fastmcp 2.13 effectively did; a nested entry (lifespan
    already running) is left alone.

    TODO(#229): remove this once fastmcp clears the mark in a ``finally``.
    """
    mcp = server.mcp
    if not hasattr(mcp, "_lifespan_result_set"):
        return
    lifespan_manager = mcp._lifespan_manager

    @contextlib.asynccontextmanager
    async def _lifespan_manager():
        entered = not mcp._lifespan_result_set
        try:
            async with lifespan_manager():
                yield
        finally:
            if entered:
                mcp._lifespan_result_set = False
                mcp._lifespan_result = None

    mcp._lifespan_manager = _lifespan_manager


_rerun_the_lifespan_for_each_in_process_session()


class _NoNetworkClient:
    """Stands in for the real client during unit tests; any use is a test bug."""

    async def aclose(self):
        pass

    def __getattr__(self, name):
        raise RuntimeError(
            f"a unit test used the real OpenProject client (.{name}); fake it by "
            "monkeypatching the tool module's get_client, or use openproject_target"
        )


server.set_client(_NoNetworkClient())

DOCKER = os.getenv("OPENPROJECT_DOCKER") == "1"
LIVE = os.getenv("OPENPROJECT_SMOKE") == "1" and bool(
    os.getenv("OPENPROJECT_TEST_PROJECT_ID")
)


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "integration: needs a real OpenProject (OPENPROJECT_DOCKER=1 or OPENPROJECT_SMOKE=1)",
    )


@dataclass
class OpenProjectTarget:
    """Where an integration test may create and delete things."""

    project_id: int
    type_id: int
    source: str  # "docker" or "live"
    core_version: str | None = None


@pytest.fixture(scope="session")
def openproject_instance(request):
    """A disposable OpenProject container for the session (OPENPROJECT_DOCKER=1), else None."""
    if not DOCKER:
        yield None
        return
    import openproject_container as oc

    reporter = request.config.pluginmanager.get_plugin("terminalreporter")

    def progress(message: str) -> None:
        if reporter:
            reporter.write_line(f"[openproject] {message}")

    instance = oc.start(progress=progress)
    try:
        yield instance
    finally:
        instance.cleanup()
        oc.stop(instance)


@pytest.fixture(scope="session")
def openproject_scratch(openproject_instance):
    """(project_id, type_id) of a scratch project in the container, created once."""
    if openproject_instance is None:
        return None
    project = openproject_instance.create_scratch_project()
    return project["id"], openproject_instance.type_id(project["id"])


@pytest.fixture
async def openproject_target(openproject_instance, openproject_scratch, monkeypatch):
    """Point the server's client at a real OpenProject and return a scratch target."""
    if openproject_instance is not None:
        from openproject_mcp.client import OpenProjectClient

        client = OpenProjectClient(
            openproject_instance.url, openproject_instance.api_key
        )
        monkeypatch.setattr(server, "_client", client)
        project_id, type_id = openproject_scratch
        yield OpenProjectTarget(
            project_id, type_id, "docker", openproject_instance.core_version
        )
        await client.aclose()
        return
    if LIVE:
        client = server.create_client()  # real settings: environment / .env
        monkeypatch.setattr(server, "_client", client)
        yield OpenProjectTarget(
            int(os.environ["OPENPROJECT_TEST_PROJECT_ID"]),
            int(os.getenv("OPENPROJECT_TEST_TYPE_ID", "1")),
            "live",
        )
        await client.aclose()
        return
    pytest.skip(
        "integration test: set OPENPROJECT_DOCKER=1 (disposable container) or "
        "OPENPROJECT_SMOKE=1 + OPENPROJECT_TEST_PROJECT_ID and real credentials"
    )
