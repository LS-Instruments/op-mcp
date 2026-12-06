"""Unit tests for the version tools (openproject_mcp/tools/versions.py) and the versions
gateway (openproject_mcp/api/versions.py). Network-free."""

import pytest
from aioresponses import aioresponses
from fastmcp.exceptions import ToolError
from fixtures.hal import VERSIONS, collection
from pydantic import ValidationError
from tool_args import validate_args

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.server import mcp
from openproject_mcp.tools import versions

BASE = "https://op.test"
API = f"{BASE}/api/v3"

VERSION_EMBEDDED = {
    "id": 182,
    "name": "Version 2",
    "status": "locked",
    "description": {"raw": ""},
    "_embedded": {"definingProject": {"id": 98, "name": "CS Tasks"}},
}


# A version as OpenProject answers a create with no description and no
# dates: it always sends the status, the description (empty) and the defining
# project.
HOTFIX = {
    "id": 183,
    "name": "Hotfix",
    "status": "open",
    "description": {"format": "plain", "raw": "", "html": ""},
    "startDate": None,
    "endDate": None,
    "_links": {"definingProject": {"href": "/api/v3/projects/98", "title": "CS Tasks"}},
}


class FakeClient:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    async def _answer(self, *call):
        self.calls.append(call)
        if self.error:
            raise self.error
        return self.response

    async def get_versions(self, project_id=None, scope="projects"):
        return await self._answer("list", project_id)

    async def create_version(self, project_id, data):
        return await self._answer("create", project_id, data)


# --- list --------------------------------------------------------------------------


async def test_list_versions(tool_text):
    fake = FakeClient(response=collection(VERSIONS + [VERSION_EMBEDDED]))

    text = await tool_text("list_versions", fake, project_id=98)

    assert fake.calls == [("list", 98)]
    assert text.startswith("✅ **Versions for Project #98 (2):**")
    assert "**Version 1** (ID: 181)" in text
    assert "Description: First release" in text
    assert "Start: 2026-01-01" in text and "End: 2026-12-31" in text
    assert "**Version 2** (ID: 182)" in text
    assert "Status: locked" in text
    assert "Project: CS Tasks" in text
    assert text.count("Description:") == 1  # empty description is skipped


@pytest.mark.parametrize("response", [{}, collection([])])
async def test_list_versions_empty(tool_text, response):
    fake = FakeClient(response=response)
    assert (
        await tool_text("list_versions", fake, project_id=5)
        == "No versions found for project #5."
    )


# --- create ------------------------------------------------------------------------


async def test_create_version_all_fields(tool_text):
    fake = FakeClient(response=VERSIONS[0])

    text = await tool_text(
        "create_version",
        fake,
        project_id=98,
        name="Version 1",
        description="First release",
        start_date="2026-01-01",
        due_date="2026-12-31",
        status="open",
    )

    assert fake.calls == [
        (
            "create",
            98,
            {
                "name": "Version 1",
                "description": "First release",
                "start_date": "2026-01-01",
                "end_date": "2026-12-31",
                "status": "open",
            },
        )
    ]
    assert text.startswith("✅")
    assert "**Name**: Version 1" in text
    assert "**ID**: #181" in text
    assert "**Description**: First release" in text
    assert "**Start Date**: 2026-01-01" in text
    assert "**End Date**: 2026-12-31" in text
    assert "**Status**: open" in text


async def test_create_version_minimal(tool_text):
    fake = FakeClient(response=HOTFIX)

    text = await tool_text("create_version", fake, project_id=98, name="Hotfix")

    assert fake.calls == [("create", 98, {"name": "Hotfix"})]
    assert "**ID**: #183" in text
    assert "**Description**" not in text
    assert "**Start Date**" not in text and "**End Date**" not in text


@pytest.mark.parametrize("status", ["open", "locked", "closed", None])
def test_create_version_accepts_openprojects_statuses(status):
    model = validate_args(
        versions.create_version, project_id=1, name="V", status=status
    )
    assert model.status == status


@pytest.mark.parametrize("status", ["Open", "done", ""])
def test_create_version_rejects_other_statuses(status):
    """OpenProject answers 422 to any other status: the schema says so (#148)."""
    with pytest.raises(ValidationError):
        validate_args(versions.create_version, project_id=1, name="V", status=status)


async def test_create_version_publishes_the_statuses():
    tool = await mcp.get_tool("create_version")
    status = tool.parameters["properties"]["status"]
    assert {"enum": ["open", "locked", "closed"], "type": "string"} in status["anyOf"]


@pytest.mark.parametrize(
    "tool,arguments,message",
    [
        ("list_versions", {"project_id": 1}, "Failed to list versions"),
        (
            "create_version",
            {"project_id": 1, "name": "X"},
            "Failed to create version",
        ),
    ],
)
async def test_client_errors_become_error_messages(tool_text, tool, arguments, message):
    fake = FakeClient(error=OpenProjectAPIError(422, "Name has already been taken"))
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text(tool, fake, **arguments)
    text = str(caught.value)
    assert message in text
    assert "Name has already been taken" in text


# --- gateway (openproject_mcp/api/versions.py) -------------------------------------------------


@pytest.fixture
async def client():
    async with OpenProjectClient(BASE, "k") as c:
        yield c


@pytest.fixture
def http():
    with aioresponses() as mocked:
        yield mocked


def _calls(http):
    return [
        (m, str(url), call.kwargs)
        for (m, url), calls in http.requests.items()
        for call in calls
    ]


@pytest.mark.parametrize(
    "project_id,path", [(98, "/projects/98/versions"), (None, "/versions")]
)
async def test_gateway_get_versions(client, http, project_id, path):
    http.get(f"{API}{path}", payload={"_type": "Collection", "total": 0})
    result = await client.get_versions(project_id)
    assert result["_embedded"]["elements"] == []
    ((_, url, _),) = _calls(http)
    assert url == f"{API}{path}"


async def test_gateway_create_version_payload(client, http):
    http.post(f"{API}/versions", payload=VERSIONS[0], status=201)

    result = await client.create_version(
        98,
        {
            "name": "Version 1",
            "description": "First release",
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "status": "open",
        },
    )

    assert result == VERSIONS[0]
    ((method, _, kwargs),) = _calls(http)
    assert method == "POST"
    assert kwargs["json"] == {
        "_links": {"definingProject": {"href": "/api/v3/projects/98"}},
        "name": "Version 1",
        "description": {"raw": "First release"},
        "startDate": "2026-01-01",
        "endDate": "2026-12-31",
        "status": "open",
    }


async def test_gateway_create_version_minimal_payload(client, http):
    http.post(f"{API}/versions", payload={"id": 1}, status=201)
    await client.create_version(5, {})
    ((_, _, kwargs),) = _calls(http)
    assert kwargs["json"] == {
        "_links": {"definingProject": {"href": "/api/v3/projects/5"}}
    }


async def test_create_version_tool_sends_due_date_as_end_date(client, http, tool_text):
    """The due date reaches OpenProject as endDate instead of being dropped (#88)."""
    created = {"id": 1, "name": "V", "status": "open", "endDate": "2026-12-31"}
    http.post(f"{API}/versions", payload=created, status=201)

    text = await tool_text(
        "create_version", client, project_id=98, name="V", due_date="2026-12-31"
    )

    assert text.startswith("✅")
    assert "**End Date**: 2026-12-31\n" in text
    ((_, _, kwargs),) = _calls(http)
    assert kwargs["json"].get("endDate") == "2026-12-31"
