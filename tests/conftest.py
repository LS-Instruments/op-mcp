"""Shared test setup.

Importing the tool modules pulls in ``src.server``, which requires OpenProject
credentials to construct its client. Unit tests never hit the network, so we
set dummy credentials before anything imports the server.

Integration tests (marked ``integration``) use the ``openproject_target``
fixture, which needs one of:

- ``OPENPROJECT_DOCKER=1``: a disposable OpenProject container
  (tests/openproject_container.py). Optional: ``OPENPROJECT_DOCKER_IMAGE``,
  ``OPENPROJECT_DOCKER_KEEP=1`` to keep and reuse the container between runs.
- ``OPENPROJECT_SMOKE=1`` + ``OPENPROJECT_TEST_PROJECT_ID`` (+ optional
  ``OPENPROJECT_TEST_TYPE_ID``) and real credentials: a live instance.

Without either they are skipped, so the default run stays network-free.
"""

import os
from dataclasses import dataclass
from typing import Optional

import pytest

os.environ.setdefault("OPENPROJECT_URL", "https://openproject.test")
os.environ.setdefault("OPENPROJECT_API_KEY", "dummy-key-for-tests")

DOCKER = os.getenv("OPENPROJECT_DOCKER") == "1"
LIVE = os.getenv("OPENPROJECT_SMOKE") == "1" and bool(os.getenv("OPENPROJECT_TEST_PROJECT_ID"))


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
    core_version: Optional[str] = None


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
        import src.server as server
        from src.client import OpenProjectClient

        client = OpenProjectClient(openproject_instance.url, openproject_instance.api_key)
        monkeypatch.setattr(server, "_client", client)
        project_id, type_id = openproject_scratch
        yield OpenProjectTarget(
            project_id, type_id, "docker", openproject_instance.core_version
        )
        await client.aclose()
        return
    if LIVE:
        yield OpenProjectTarget(
            int(os.environ["OPENPROJECT_TEST_PROJECT_ID"]),
            int(os.getenv("OPENPROJECT_TEST_TYPE_ID", "1")),
            "live",
        )
        return
    pytest.skip(
        "integration test: set OPENPROJECT_DOCKER=1 (disposable container) or "
        "OPENPROJECT_SMOKE=1 + OPENPROJECT_TEST_PROJECT_ID and real credentials"
    )
