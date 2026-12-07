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
from openproject_mcp.presentation import render
from openproject_mcp.results import Notice, Page
from openproject_mcp.results.versions import Version, VersionList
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
    assert text.count("  Project: CS Tasks (ID: 98)\n") == 2
    assert text.count("Description:") == 1  # empty description is skipped
    assert text.endswith(
        "\n📄 **Pagination**: Showing 1-2 of 2 versions total: the whole list\n"
    )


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
    assert "**Project**: CS Tasks (ID: 98)\n" in text


async def test_create_version_minimal(tool_text):
    fake = FakeClient(response=HOTFIX)

    text = await tool_text("create_version", fake, project_id=98, name="Hotfix")

    assert fake.calls == [("create", 98, {"name": "Hotfix"})]
    assert "**ID**: #183" in text
    assert "**Description**" not in text
    assert "**Start Date**" not in text and "**End Date**" not in text


# --- the result models (ADR 0002, #277) and their text (ADR 0006) -------------------
#
# The text states every fact the structured content gives (#277 area 1's
# parity text pull request): the defining project's ID, a project the API key
# can't see as hidden, and the list's footer, notices and warning.

UNDISCLOSED_VERSION = {
    "id": 184,
    "name": "Shared baseline",
    "status": "open",
    "description": {"raw": ""},
    "startDate": None,
    "endDate": "2027-06-30",
    "_links": {
        "definingProject": {
            "href": "urn:openproject-org:api:v3:undisclosed",
            "title": "Undisclosed - The project is invisible because of lacking "
            "permissions.",
        }
    },
}
# A version without a definingProject link: 15 and 16 can leave it out for a
# project the API key can't see (when the version wasn't first rendered for
# someone who can see it: they cache a version's answer for all users).
UNLINKED_VERSION = {**HOTFIX, "id": 185, "_links": {}}

# Versions whose link has no title, or an empty one: the name comes from the
# embedded project when there is one, as the text took it before (#277). The
# link's ID is kept either way.
TITLELESS_VERSIONS = [
    {
        **HOTFIX,
        "id": 186,
        "_links": {"definingProject": {"href": "/api/v3/projects/98"}},
        "_embedded": {"definingProject": {"id": 98, "name": "CS Tasks"}},
    },
    {
        **HOTFIX,
        "id": 187,
        "_links": {"definingProject": {"href": "/api/v3/projects/98", "title": ""}},
        "_embedded": {"definingProject": {"id": 98, "name": "CS Tasks"}},
    },
    {
        **HOTFIX,
        "id": 188,
        "_links": {"definingProject": {"href": "/api/v3/projects/98"}},
    },
]

LISTS = {
    "the shapes": collection(VERSIONS + [VERSION_EMBEDDED]),
    "undisclosed": collection([UNDISCLOSED_VERSION, UNLINKED_VERSION]),
    "titleless links": collection(TITLELESS_VERSIONS),
    "empty": collection([]),
    "no collection": {},
}


async def test_the_list_text_states_every_fact(tool_text):
    text = await tool_text(
        "list_versions", FakeClient(response=LISTS["the shapes"]), project_id=98
    )
    assert text == (
        "✅ **Versions for Project #98 (2):**\n\n"
        "**Version 1** (ID: 181)\n"
        "  Description: First release\n"
        "  Start: 2026-01-01\n"
        "  End: 2026-12-31\n"
        "  Status: open\n"
        "  Project: CS Tasks (ID: 98)\n\n"
        "**Version 2** (ID: 182)\n"
        "  Status: locked\n"
        "  Project: CS Tasks (ID: 98)\n\n"
        "\n📄 **Pagination**: Showing 1-2 of 2 versions total: the whole list\n"
    )


async def test_a_list_of_one_says_version(tool_text):
    """A list of one names its total in the singular (#418)."""
    text = await tool_text(
        "list_versions", FakeClient(response=collection([HOTFIX])), project_id=98
    )
    assert text.endswith(
        "\n📄 **Pagination**: Showing 1-1 of 1 version total: the whole list\n"
    )


@pytest.mark.parametrize(
    "response", [VERSIONS[0], HOTFIX], ids=["every field", "name only"]
)
async def test_the_create_text_names_the_project(tool_text, response):
    text = await tool_text(
        "create_version", FakeClient(response=response), project_id=98, name="V"
    )
    expected = {
        181: (
            "✅ Version created successfully!\n\n"
            "**Name**: Version 1\n"
            "**ID**: #181\n"
            "**Project**: CS Tasks (ID: 98)\n"
            "**Description**: First release\n"
            "**Start Date**: 2026-01-01\n"
            "**End Date**: 2026-12-31\n"
            "**Status**: open\n"
        ),
        183: (
            "✅ Version created successfully!\n\n"
            "**Name**: Hotfix\n"
            "**ID**: #183\n"
            "**Project**: CS Tasks (ID: 98)\n"
            "**Status**: open\n"
        ),
    }
    assert text == expected[response["id"]]


# The list's shared pieces, which list_versions' answers don't reach today:
# OpenProject doesn't page versions, and the tool sends no notice.
LISTED = [
    Version(
        id=181,
        name="Version 1",
        description=None,
        start_date=None,
        due_date=None,
        status="open",
        project=None,
    )
]


def _page(**fields):
    page = {
        "offset": 0,
        "count": 1,
        "total": 1,
        "total_exact": True,
        "next_offset": None,
        "truncated": False,
    }
    return Page(**{**page, **fields})


def test_a_list_prints_its_notices_and_its_warning():
    notice = Notice(code="x", field=None, message="Only some versions are listed.")
    text = render(
        VersionList(
            project_id=98,
            items=LISTED,
            page=_page(total=3, truncated=True),
            notices=[notice],
        )
    )
    assert text.startswith(
        "✅ **Versions for Project #98 (1):**\n\n"
        "⚠️ Showing 1 of 3 versions: the list was cut at the safety limit.\n\n"
        "**Version 1** (ID: 181)\n  Status: open\n\n"
    ), text
    assert text.endswith("\n⚠️ Only some versions are listed.\n"), text
    # No project, which OpenProject doesn't send: no line for it.
    assert "Project:" not in text


def test_a_page_past_the_end_gives_the_total():
    text = render(
        VersionList(
            project_id=98,
            items=[],
            page=_page(offset=40, count=0, total=3),
            notices=[],
        )
    )
    assert text == (
        "✅ No versions for project #98 on this page.\n"
        "\n📄 **Pagination**: offset 40 is past the end (3 versions total)\n"
    )


async def test_a_list_publishes_its_project_and_its_versions(call_tool):
    fake = FakeClient(response=LISTS["the shapes"])
    result = await call_tool("list_versions", {"project_id": 98}, fake)
    data = result.structured_content
    assert data["project_id"] == 98
    assert data["page"] == {
        "offset": 0,
        "count": 2,
        "total": 2,
        "total_exact": True,
        "next_offset": None,
        "truncated": False,
    }
    assert data["notices"] == []
    assert data["items"] == [
        {
            "id": 181,
            "name": "Version 1",
            "description": "First release",
            "start_date": "2026-01-01",
            "due_date": "2026-12-31",
            "status": "open",
            "project": {"id": 98, "name": "CS Tasks"},
        },
        # The defining project, embedded instead of linked.
        {
            "id": 182,
            "name": "Version 2",
            "description": None,
            "start_date": None,
            "due_date": None,
            "status": "locked",
            "project": {"id": 98, "name": "CS Tasks"},
        },
    ]


async def test_a_project_the_key_cant_see(call_tool):
    """17+ send the undisclosed URN, 15 and 16 may leave the link out: both
    are a reference without ID or name, so every major reports a hidden
    project the same way (#277, decision 1), and the text says it is hidden,
    not the undisclosed link's title."""
    fake = FakeClient(response=LISTS["undisclosed"])
    result = await call_tool("list_versions", {"project_id": 98}, fake)
    undisclosed, unlinked = result.structured_content["items"]
    assert undisclosed["project"] == {"id": None, "name": None}
    assert unlinked["project"] == {"id": None, "name": None}
    text = result.content[0].text
    assert text.count("  Project: hidden (a project you can't see)\n") == 2
    assert "Undisclosed" not in text
    assert "_links" not in str(result.structured_content)


async def test_a_link_without_a_title_takes_the_embedded_name(call_tool):
    fake = FakeClient(response=LISTS["titleless links"])
    result = await call_tool("list_versions", {"project_id": 98}, fake)
    assert [item["project"] for item in result.structured_content["items"]] == [
        {"id": 98, "name": "CS Tasks"},
        {"id": 98, "name": "CS Tasks"},
        {"id": 98, "name": None},
    ]
    text = result.content[0].text
    assert text.count("  Project: CS Tasks (ID: 98)\n") == 2
    assert "  Project: Unknown Project (ID: 98)\n" in text


async def test_create_publishes_the_version_openproject_returned(call_tool):
    fake = FakeClient(response=HOTFIX)
    result = await call_tool(
        "create_version", {"project_id": 98, "name": "Hotfix"}, fake
    )
    assert result.structured_content == {
        "id": 183,
        "name": "Hotfix",
        "description": None,
        "start_date": None,
        "due_date": None,
        "status": "open",
        "project": {"id": 98, "name": "CS Tasks"},
    }


@pytest.mark.parametrize(
    "links",
    [{}, {"definingProject": None}, {"definingProject": {"href": None}}],
    ids=["no link", "a null link", "a null href"],
)
async def test_a_version_without_a_project_link_has_a_hidden_one(call_tool, links):
    """Without a link or an embedded project, the version's project is one
    the API key can't see, as 17+ report it with the undisclosed URN (#277,
    decision 1), which the text says is hidden."""
    response = {**HOTFIX, "_links": links}
    result = await call_tool(
        "create_version",
        {"project_id": 98, "name": "Hotfix"},
        FakeClient(response=response),
    )
    assert result.structured_content["project"] == {"id": None, "name": None}
    assert "**Project**: hidden (a project you can't see)\n" in (result.content[0].text)


async def test_an_unreadable_create_answer_says_the_version_exists(tool_text):
    """OpenProject created the version but op-mcp can't read its answer: the
    error says so, so that a retry doesn't create it twice (#277, Q6)."""
    fake = FakeClient(response={"id": 186, "name": "V"})
    with pytest.raises(ToolError) as caught:
        await tool_text("create_version", fake, project_id=98, name="V")
    message = str(caught.value)
    assert message.startswith(
        "Internal error: OpenProject created version #186, but op-mcp "
    )
    assert message.endswith(
        "Look for it with list_versions (project_id=98) before retrying."
    )


@pytest.mark.parametrize(
    "response",
    [{"name": "V", "status": "open"}, {"id": True, "name": "V"}, ["not", "an object"]],
    ids=["no id", "a boolean id", "no object"],
)
async def test_a_create_answer_without_an_id_may_have_created_it(tool_text, response):
    """An answer that holds no version is no success: OpenProject may have
    created it all the same, so the error says to look before retrying (#424)."""
    fake = FakeClient(response=response)
    with pytest.raises(ToolError) as caught:
        await tool_text("create_version", fake, project_id=98, name="V")
    assert str(caught.value) == (
        'Internal error: OpenProject may have created version "V" in project '
        "#98, but its answer has no ID. Look for it with list_versions "
        "(project_id=98) before retrying."
    )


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
