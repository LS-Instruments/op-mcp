"""Unit tests for the version tools (openproject_mcp/tools/versions.py) and the versions
gateway (openproject_mcp/api/versions.py). Network-free."""

import json
import re
from pathlib import Path
from urllib.parse import parse_qs

import pytest
from aioresponses import aioresponses
from fastmcp.exceptions import ToolError
from fixtures.hal import VERSIONS, collection
from pydantic import ValidationError
from tool_args import validate_args

from openproject_mcp.api.errors import ErrorDetail, OpenProjectAPIError, TransportError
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
    "sharing": "descendants",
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
    "sharing": "none",
    "description": {"format": "plain", "raw": "", "html": ""},
    "startDate": None,
    "endDate": None,
    "_links": {"definingProject": {"href": "/api/v3/projects/98", "title": "CS Tasks"}},
}


class FakeClient:
    """Answers every call with ``response`` (or raises ``error``). For
    update_version's sharing check: get_version answers ``current`` when
    given, the version's work packages before the change are ``before``,
    and those still in it after the change ``still``."""

    def __init__(self, response=None, error=None, current=None, before=(), still=()):
        self.response = response
        self.error = error
        self.current = current
        self.before = list(before)
        self.still = list(still)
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

    async def get_version(self, version_id):
        if self.current is not None:
            self.calls.append(("get", version_id))
            return self.current
        return await self._answer("get", version_id)

    async def get_all_work_packages(self, filters=None, max_items=1000):
        self.calls.append(("all work packages", json.loads(filters), max_items))
        return collection(self.before)

    async def get_work_packages(self, filters=None, page_size=None, **kwargs):
        self.calls.append(("work packages", json.loads(filters), page_size))
        ids = {
            int(i) for f in json.loads(filters) if "id" in f for i in f["id"]["values"]
        }
        return collection([wp for wp in self.still if wp["id"] in ids])

    async def update_version(self, version_id, data):
        return await self._answer("update", version_id, data)

    async def delete_version(self, version_id):
        return await self._answer("delete", version_id)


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
    "sharing": "system",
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
        "  Sharing: none\n"
        "  Project: CS Tasks (ID: 98)\n\n"
        "**Version 2** (ID: 182)\n"
        "  Status: locked\n"
        "  Sharing: descendants\n"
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
            "**Sharing**: none\n"
        ),
        183: (
            "✅ Version created successfully!\n\n"
            "**Name**: Hotfix\n"
            "**ID**: #183\n"
            "**Project**: CS Tasks (ID: 98)\n"
            "**Status**: open\n"
            "**Sharing**: none\n"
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
        sharing="none",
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
        "**Version 1** (ID: 181)\n  Status: open\n  Sharing: none\n\n"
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
            "sharing": "none",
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
            "sharing": "descendants",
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
        "sharing": "none",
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
        ("get_version", {"version_id": 4}, "Failed to get version #4"),
        (
            "update_version",
            {"version_id": 4, "name": "X"},
            "Failed to update version #4",
        ),
        ("delete_version", {"version_id": 4}, "Failed to delete version #4"),
    ],
)
async def test_client_errors_become_error_messages(tool_text, tool, arguments, message):
    fake = FakeClient(error=OpenProjectAPIError(422, "Name has already been taken"))
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text(tool, fake, **arguments)
    text = str(caught.value)
    assert message in text
    assert "Name has already been taken" in text


# --- get, update, delete (#58) -------------------------------------------------------

# A version as OpenProject answers a read or an update with every field set.
ROUND = {
    "id": 190,
    "name": "Round 2",
    "status": "locked",
    "sharing": "descendants",
    "description": {"format": "plain", "raw": "Second round", "html": ""},
    "startDate": "2026-01-05",
    "endDate": "2026-02-27",
    "_links": {"definingProject": {"href": "/api/v3/projects/98", "title": "CS Tasks"}},
}
# The same version with its dates and description emptied.
CLEARED_ROUND = {
    **ROUND,
    "status": "open",
    "sharing": "none",
    "description": {"format": "plain", "raw": "", "html": ""},
    "startDate": None,
    "endDate": None,
}
SHARINGS = ["none", "descendants", "hierarchy", "tree", "system"]
# OpenProject's answer to a sharing value its user may not set (15-18, #571).
SHARING_REFUSED = OpenProjectAPIError(
    422,
    "API Error 422: Sharing is not set to one of the allowed values. "
    "[PropertyConstraintViolation, attribute: sharing]",
    [
        ErrorDetail(
            "PropertyConstraintViolation",
            "sharing",
            "Sharing is not set to one of the allowed values.",
        )
    ],
)


async def test_get_version_shows_every_field(call_tool):
    fake = FakeClient(response=ROUND)
    result = await call_tool("get_version", {"version_id": 190}, fake)
    assert fake.calls == [("get", 190)]
    assert result.content[0].text == (
        "✅ **Version #190**\n\n"
        "**Name**: Round 2\n"
        "**ID**: #190\n"
        "**Project**: CS Tasks (ID: 98)\n"
        "**Description**: Second round\n"
        "**Start Date**: 2026-01-05\n"
        "**End Date**: 2026-02-27\n"
        "**Status**: locked\n"
        "**Sharing**: descendants\n"
    )
    assert result.structured_content == {
        "id": 190,
        "name": "Round 2",
        "description": "Second round",
        "start_date": "2026-01-05",
        "due_date": "2026-02-27",
        "status": "locked",
        "sharing": "descendants",
        "project": {"id": 98, "name": "CS Tasks"},
    }


async def test_get_version_not_found(tool_text):
    fake = FakeClient(error=OpenProjectAPIError(404, "API Error 404: Not found"))
    with pytest.raises(ToolError, match=r"^Not found: Failed to get version #5: "):
        await tool_text("get_version", fake, version_id=5)


async def test_a_rename_keeps_the_id_and_sends_only_the_name(call_tool):
    fake = FakeClient(response=ROUND)
    result = await call_tool(
        "update_version", {"version_id": 190, "name": "Round 2"}, fake
    )
    assert fake.calls == [("update", 190, {"name": "Round 2"})]
    assert result.structured_content["id"] == 190
    assert result.structured_content["name"] == "Round 2"
    assert result.content[0].text.startswith(
        "✅ Version #190 updated successfully!\n\n**Name**: Round 2\n**ID**: #190\n"
    )


async def test_update_version_sends_every_field(tool_text):
    fake = FakeClient(response=ROUND, current=ROUND)
    text = await tool_text(
        "update_version",
        fake,
        version_id=190,
        name="Round 2",
        description="Second round",
        start_date="2026-01-05",
        due_date="2026-02-27",
        status="locked",
        sharing="descendants",
    )
    # The sharing doesn't change: nothing more is read.
    assert fake.calls == [
        ("get", 190),
        (
            "update",
            190,
            {
                "name": "Round 2",
                "description": "Second round",
                "start_date": "2026-01-05",
                "end_date": "2026-02-27",
                "status": "locked",
                "sharing": "descendants",
            },
        ),
    ]
    assert "**Sharing**: descendants\n" in text
    assert "**End Date**: 2026-02-27\n" in text


async def test_clear_empties_the_dates_and_the_description(call_tool):
    fake = FakeClient(response=CLEARED_ROUND)
    result = await call_tool(
        "update_version",
        {"version_id": 190, "clear": ["start_date", "due_date", "description"]},
        fake,
    )
    assert fake.calls == [
        ("update", 190, {"start_date": None, "end_date": None, "description": ""})
    ]
    data = result.structured_content
    assert (data["start_date"], data["due_date"], data["description"]) == (
        None,
        None,
        None,
    )
    text = result.content[0].text
    assert "Start Date" not in text and "End Date" not in text
    assert "Description" not in text


async def test_an_empty_description_empties_it(tool_text):
    fake = FakeClient(response=CLEARED_ROUND)
    await tool_text("update_version", fake, version_id=190, description="")
    assert fake.calls == [("update", 190, {"description": ""})]


@pytest.mark.parametrize(
    "field,value", [("start_date", "2026-01-05"), ("due_date", "2026-02-27")]
)
async def test_a_field_both_set_and_cleared_is_refused(tool_text, field, value):
    fake = FakeClient(response=ROUND)
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "update_version", fake, version_id=190, clear=[field], **{field: value}
        )
    assert str(caught.value) == (
        f"Invalid input: Failed to update version #190: '{field}' is both set "
        "and in clear: pass a new value or clear it, not both"
    )
    assert fake.calls == []


@pytest.mark.parametrize("clear", [[], None])
async def test_an_update_without_a_change_is_refused(tool_text, clear):
    fake = FakeClient(response=ROUND)
    with pytest.raises(ToolError) as caught:
        await tool_text("update_version", fake, version_id=190, clear=clear)
    assert str(caught.value) == (
        "Invalid input: Failed to update version #190: no field to update: pass "
        "at least one of name, description, start_date, due_date, status, "
        "sharing, clear"
    )
    assert fake.calls == []


@pytest.mark.parametrize("sharing", SHARINGS)
async def test_every_sharing_value_is_sent_and_published(call_tool, sharing):
    """From the broadest sharing, every value but system narrows it."""
    fake = FakeClient(
        response={**ROUND, "sharing": sharing},
        current={**ROUND, "sharing": "system"},
    )
    result = await call_tool(
        "update_version", {"version_id": 190, "sharing": sharing}, fake
    )
    assert fake.calls[0] == ("get", 190)
    assert ("update", 190, {"sharing": sharing}) in fake.calls
    assert result.structured_content["unlinked_work_packages"] == []
    assert result.structured_content["unlinked_checked"] is True
    assert result.structured_content["sharing"] == sharing
    assert f"**Sharing**: {sharing}\n" in result.content[0].text


@pytest.mark.parametrize("sharing", SHARINGS)
async def test_create_version_shares_as_asked(call_tool, sharing):
    fake = FakeClient(response={**HOTFIX, "sharing": sharing})
    result = await call_tool(
        "create_version",
        {"project_id": 98, "name": "Hotfix", "sharing": sharing},
        fake,
    )
    assert fake.calls == [("create", 98, {"name": "Hotfix", "sharing": sharing})]
    assert result.structured_content["sharing"] == sharing


@pytest.mark.parametrize(
    "tool,arguments,lead",
    [
        (
            "update_version",
            {"version_id": 190, "sharing": "system"},
            "Invalid input: Failed to update version #190: API Error 422: Sharing "
            "is not set to one of the allowed values.",
        ),
        (
            "create_version",
            {"project_id": 98, "name": "V", "sharing": "tree"},
            "Invalid input: Failed to create version: API Error 422: Sharing is "
            "not set to one of the allowed values.",
        ),
    ],
)
async def test_a_refused_sharing_names_the_rule(tool_text, tool, arguments, lead):
    """OpenProject's 422 names no rule (#571): the error adds who may set
    which value."""
    fake = FakeClient(error=SHARING_REFUSED, current={**ROUND, "sharing": "none"})
    with pytest.raises(ToolError) as caught:
        await tool_text(tool, fake, **arguments)
    text = str(caught.value)
    assert text.startswith(lead), text
    assert text.endswith(versions.SHARING_RULE), text
    assert "administrator" in text and "(system)" in text
    assert "'Manage versions' permission in the tree's root project" in text


async def test_another_refusal_gets_no_sharing_rule(tool_text):
    """The rule is added only when OpenProject refused the sharing the call
    gave, not for another field's 422."""
    error = OpenProjectAPIError(
        422,
        "Name has already been taken.",
        [ErrorDetail("PropertyConstraintViolation", "name", "")],
    )
    for arguments in ({"name": "X", "sharing": "none"}, {"name": "X"}):
        with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
            await tool_text(
                "update_version", FakeClient(error=error), version_id=1, **arguments
            )
        assert versions.SHARING_RULE not in str(caught.value)
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "update_version", FakeClient(error=SHARING_REFUSED), version_id=1, name="X"
        )
    assert versions.SHARING_RULE not in str(caught.value)


@pytest.mark.parametrize(
    "response",
    [{}, {"name": "V", "status": "open"}],
    ids=["empty", "no id"],
)
async def test_an_update_answer_without_a_version_may_have_changed_it(
    tool_text, response
):
    fake = FakeClient(response=response)
    with pytest.raises(ToolError) as caught:
        await tool_text("update_version", fake, version_id=190, status="closed")
    assert str(caught.value).startswith(
        "Internal error: OpenProject may have updated version #190, but its answer "
    )
    assert str(caught.value).endswith(
        "Check it with get_version (version_id=190) before retrying."
    )


async def test_an_unreadable_update_answer_says_the_change_was_made(tool_text):
    fake = FakeClient(response={"id": 190, "name": "V"})
    with pytest.raises(ToolError) as caught:
        await tool_text("update_version", fake, version_id=190, status="closed")
    message = str(caught.value)
    assert message.startswith(
        "Internal error: OpenProject updated version #190, but op-mcp "
    )
    assert message.endswith(
        "Check it with get_version (version_id=190) before retrying."
    )


# --- a narrower sharing (#58): OpenProject takes the version from the work
# packages of projects it no longer reaches, and its answer doesn't say so.


def _wp(wp_id, subject, project_id, project):
    return {
        "id": wp_id,
        "subject": subject,
        "_links": {
            "project": {"href": f"/api/v3/projects/{project_id}", "title": project}
        },
    }


OWN_WP = _wp(301, "Plan the round", 98, "CS Tasks")
SUB_WP = _wp(302, "Budget\nround 2", 99, "CS Budget")
OTHER_SUB_WP = _wp(303, "Spend", 99, "CS Budget")


async def test_a_narrower_sharing_reports_the_work_packages_it_unlinked(call_tool):
    fake = FakeClient(
        response=CLEARED_ROUND,
        current=ROUND,  # descendants -> none
        before=[OWN_WP, SUB_WP, OTHER_SUB_WP],
        still=[OWN_WP],
    )
    result = await call_tool(
        "update_version", {"version_id": 190, "sharing": "none"}, fake
    )
    version_filter = {"version": {"operator": "=", "values": ["190"]}}
    every_status = {"status": {"operator": "*", "values": []}}
    assert fake.calls == [
        ("get", 190),
        # Every project: a project filter would leave out the subprojects.
        ("all work packages", [version_filter, every_status], 1000),
        ("update", 190, {"sharing": "none"}),
        (
            "work packages",
            [
                {"id": {"operator": "=", "values": ["302", "303"]}},
                version_filter,
                every_status,
            ],
            50,
        ),
    ]
    data = result.structured_content
    assert data["unlinked_work_packages"] == [
        {
            "work_package": {"id": 302, "name": "Budget\nround 2"},
            "project": {"id": 99, "name": "CS Budget"},
        },
        {
            "work_package": {"id": 303, "name": "Spend"},
            "project": {"id": 99, "name": "CS Budget"},
        },
    ]
    assert data["unlinked_checked"] is True
    assert result.content[0].text.endswith(
        "**Sharing**: none\n"
        "\n⚠️ OpenProject removed this version from 2 work packages in projects "
        "its new sharing doesn't reach:\n"
        "  - #302 Budget round 2 (Project: CS Budget (ID: 99))\n"
        "  - #303 Spend (Project: CS Budget (ID: 99))\n"
    )


async def test_the_unlinked_list_quotes_names_that_read_as_list_syntax(tool_text):
    """Each subject and project name is a list value (#463)."""
    risky = _wp(304, "Plan **v2** (ID: 9)", 99, "`ops` budget")
    fake = FakeClient(response=CLEARED_ROUND, current=ROUND, before=[risky])
    text = await tool_text("update_version", fake, version_id=190, sharing="none")
    assert (
        '  - #304 "Plan **v2** (ID: 9)" (Project: "`ops` budget" (ID: 99))\n'
    ) in text, text


async def test_a_narrowing_that_unlinks_nothing_says_nothing(call_tool):
    fake = FakeClient(
        response=CLEARED_ROUND, current=ROUND, before=[OWN_WP], still=[OWN_WP]
    )
    result = await call_tool(
        "update_version", {"version_id": 190, "sharing": "none"}, fake
    )
    assert result.structured_content["unlinked_work_packages"] == []
    assert result.content[0].text.endswith("**Sharing**: none\n")


@pytest.mark.parametrize(
    "before,after", [("none", "descendants"), ("tree", "system"), ("tree", "tree")]
)
async def test_a_broader_or_same_sharing_reads_no_work_packages(
    call_tool, before, after
):
    fake = FakeClient(
        response={**ROUND, "sharing": after}, current={**ROUND, "sharing": before}
    )
    await call_tool("update_version", {"version_id": 190, "sharing": after}, fake)
    assert [call[0] for call in fake.calls] == ["get", "update"]


async def test_an_update_without_sharing_reads_nothing_first(call_tool):
    fake = FakeClient(response=ROUND, current=ROUND)
    await call_tool("update_version", {"version_id": 190, "name": "Round 2"}, fake)
    assert fake.calls == [("update", 190, {"name": "Round 2"})]


async def test_too_many_work_packages_are_not_compared(call_tool):
    """Past the limit, op-mcp doesn't compare and says where to look."""

    class Many(FakeClient):
        async def get_all_work_packages(self, filters=None, max_items=1000):
            self.calls.append(("all work packages", max_items))
            return {**collection([OWN_WP]), "total": 1001}

    fake = Many(response=CLEARED_ROUND, current=ROUND)
    result = await call_tool(
        "update_version", {"version_id": 190, "sharing": "none"}, fake
    )
    assert [call[0] for call in fake.calls] == ["get", "all work packages", "update"]
    assert result.structured_content["unlinked_work_packages"] == []
    assert result.structured_content["unlinked_checked"] is False
    assert result.content[0].text.endswith(
        "\n⚠️ The sharing was narrowed, but the version has more than 1000 work "
        "packages, too many to check which ones OpenProject removed it from: list "
        "them with list_work_packages (version_ids=[190]).\n"
    )


async def test_a_chunk_refused_for_a_deleted_work_package_is_read_one_by_one(
    call_tool,
):
    """An ``id`` filter naming a work package deleted in the meantime gets a
    400 on 17.9: each is then read alone, and the deleted one isn't listed."""

    class Deleted(FakeClient):
        async def get_work_packages(self, filters=None, page_size=None, **kwargs):
            ids = [
                int(i)
                for f in json.loads(filters)
                if "id" in f
                for i in f["id"]["values"]
            ]
            self.calls.append(("work packages", ids))
            if 303 in ids:
                raise OpenProjectAPIError(400, "Id filter has invalid values.")
            return collection([wp for wp in self.still if wp["id"] in ids])

    fake = Deleted(
        response=CLEARED_ROUND,
        current=ROUND,
        before=[OWN_WP, SUB_WP, OTHER_SUB_WP],
        still=[OWN_WP],
    )
    result = await call_tool(
        "update_version", {"version_id": 190, "sharing": "none"}, fake
    )
    assert [c for c in fake.calls if c[0] == "work packages"] == [
        ("work packages", [302, 303]),
        ("work packages", [302]),
        ("work packages", [303]),
    ]
    assert [
        item["work_package"]["id"]
        for item in result.structured_content["unlinked_work_packages"]
    ] == [302]


@pytest.mark.parametrize(
    "error,category",
    [
        (OpenProjectAPIError(500, "API Error 500: boom"), "OpenProject server error"),
        (TransportError("Network error: connection reset"), "Connection failed"),
    ],
    ids=["server error", "connection"],
)
async def test_a_failed_check_after_the_change_keeps_its_category(
    tool_text, error, category
):
    """A request that fails after the PATCH is no internal error: it keeps
    its own category, and the message says the version was updated."""

    class Failing(FakeClient):
        async def get_work_packages(self, filters=None, page_size=None, **kwargs):
            raise error

    fake = Failing(response=CLEARED_ROUND, current=ROUND, before=[SUB_WP])
    with pytest.raises(ToolError) as caught:
        await tool_text("update_version", fake, version_id=190, sharing="none")
    message = str(caught.value)
    assert message.startswith(
        f"{category}: Failed to update version #190: OpenProject updated it, but "
        "op-mcp couldn't check which work packages lost it ("
    ), message
    assert message.endswith(
        "). List them with list_work_packages (version_ids=[190]) before retrying."
    ), message


async def test_the_version_s_own_project_is_not_watched(call_tool):
    """OpenProject takes the version only from work packages of other
    projects (having_version_from_other_project): one of its own project
    that left the version meanwhile is not reported, nor read again."""
    fake = FakeClient(
        response=CLEARED_ROUND,
        current=ROUND,  # defined by project 98
        before=[OWN_WP, SUB_WP],
        still=[],  # OWN_WP left the version through another change
    )
    result = await call_tool(
        "update_version", {"version_id": 190, "sharing": "none"}, fake
    )
    assert [
        item["work_package"]["id"]
        for item in result.structured_content["unlinked_work_packages"]
    ] == [302]
    reads = [c for c in fake.calls if c[0] == "work packages"]
    assert [f["id"]["values"] for f in reads[0][1] if "id" in f] == [["302"]]


@pytest.mark.parametrize(
    "before,after,narrower",
    [
        ("system", "tree", True),
        ("tree", "hierarchy", True),
        ("hierarchy", "descendants", True),
        ("descendants", "none", True),
        ("none", "system", False),
        ("tree", "tree", False),
        ("future", "none", True),
        (None, "none", True),
    ],
)
def test_narrows_follows_openprojects_order(before, after, narrower):
    from openproject_mcp.services.versions import narrows

    assert narrows(before, after) is narrower


async def test_delete_an_unused_version(call_tool):
    fake = FakeClient(response=True)
    result = await call_tool("delete_version", {"version_id": 190}, fake)
    assert fake.calls == [("delete", 190)]
    assert result.structured_content == {"id": 190}
    assert result.content[0].text == "✅ Version #190 has been permanently deleted."


@pytest.mark.parametrize("value", SHARINGS + [None])
def test_the_sharing_values_are_accepted(value):
    model = validate_args(versions.update_version, version_id=1, sharing=value)
    assert model.sharing == value


@pytest.mark.parametrize("value", ["all", "System", "subprojects", ""])
def test_other_sharing_values_are_refused(value):
    with pytest.raises(ValidationError):
        validate_args(versions.update_version, version_id=1, sharing=value)
    with pytest.raises(ValidationError):
        validate_args(versions.create_version, project_id=1, name="V", sharing=value)


@pytest.mark.parametrize(
    "arguments",
    [
        {"version_id": 0},
        {"version_id": 1, "name": ""},
        {"version_id": 1, "name": "x" * 61},
        {"version_id": 1, "status": "done"},
        {"version_id": 1, "clear": ["status"]},
        {"version_id": 1, "clear": ["name"]},
    ],
)
def test_update_version_limits(arguments):
    """OpenProject 15-18 allow names of 1 to 60 characters (the form's
    schema, #571); a status and a name can't be emptied."""
    with pytest.raises(ValidationError):
        validate_args(versions.update_version, **arguments)


async def test_the_new_tools_publish_their_values():
    tool = await mcp.get_tool("update_version")
    properties = tool.parameters["properties"]
    assert {"enum": SHARINGS, "type": "string"} in properties["sharing"]["anyOf"]
    assert {
        "items": {"enum": ["start_date", "due_date", "description"], "type": "string"},
        "type": "array",
    } in properties["clear"]["anyOf"]
    assert (await mcp.get_tool("delete_version")).annotations.destructive_hint is True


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
    created = {
        "id": 1,
        "name": "V",
        "status": "open",
        "sharing": "none",
        "endDate": "2026-12-31",
    }
    http.post(f"{API}/versions", payload=created, status=201)

    text = await tool_text(
        "create_version", client, project_id=98, name="V", due_date="2026-12-31"
    )

    assert text.startswith("✅")
    assert "**End Date**: 2026-12-31\n" in text
    ((_, _, kwargs),) = _calls(http)
    assert kwargs["json"].get("endDate") == "2026-12-31"


async def test_gateway_get_version(client, http):
    http.get(f"{API}/versions/190", payload=ROUND)
    assert await client.get_version(190) == ROUND


async def test_gateway_update_version_patches_without_a_form(client, http):
    """A PATCH of the fields given, no form and no lockVersion (#571)."""
    http.patch(f"{API}/versions/190", payload=ROUND)
    result = await client.update_version(
        190,
        {
            "name": "Round 2",
            "description": "Second round",
            "start_date": "2026-01-05",
            "end_date": "2026-02-27",
            "status": "locked",
            "sharing": "descendants",
        },
    )
    assert result == ROUND
    ((method, url, kwargs),) = _calls(http)
    assert (method, url) == ("PATCH", f"{API}/versions/190")
    assert kwargs["json"] == {
        "name": "Round 2",
        "description": {"raw": "Second round"},
        "startDate": "2026-01-05",
        "endDate": "2026-02-27",
        "status": "locked",
        "sharing": "descendants",
    }


async def test_gateway_update_version_clears(client, http):
    """Null dates and an empty description empty them (#571)."""
    http.patch(f"{API}/versions/190", payload=CLEARED_ROUND)
    await client.update_version(
        190, {"start_date": None, "end_date": None, "description": ""}
    )
    ((_, _, kwargs),) = _calls(http)
    assert kwargs["json"] == {
        "startDate": None,
        "endDate": None,
        "description": {"raw": ""},
    }


async def test_gateway_create_version_sends_sharing(client, http):
    http.post(f"{API}/versions", payload=HOTFIX, status=201)
    await client.create_version(98, {"name": "Hotfix", "sharing": "tree"})
    ((_, _, kwargs),) = _calls(http)
    assert kwargs["json"]["sharing"] == "tree"


async def test_gateway_delete_version(client, http):
    http.delete(f"{API}/versions/190", status=204)
    assert await client.delete_version(190) is True
    ((method, url, _),) = _calls(http)
    assert (method, url) == ("DELETE", f"{API}/versions/190")


RECORDED = Path(__file__).parent / "contract" / "fixtures"


@pytest.mark.parametrize("major", ["15", "16", "17", "18"])
async def test_a_version_in_use_keeps_openprojects_reason(
    client, http, tool_text, major
):
    """OpenProject refuses to delete a version work packages use: 422 on
    attribute base, whose message the error passes on (#571, recorded)."""
    recorded = json.loads(
        (RECORDED / major / "error_422_version_in_use.json").read_text(encoding="utf-8")
    )
    assert recorded["status"] == 422
    http.delete(f"{API}/versions/190", status=422, payload=recorded["body"])
    with pytest.raises(ToolError) as caught:
        await tool_text("delete_version", client, version_id=190)
    text = str(caught.value)
    assert text.startswith(
        "Invalid input: Failed to delete version #190: API Error 422: The version "
        "cannot be deleted as it has work packages attached to it. "
        "[PropertyConstraintViolation, attribute: base]"
    ), text


# --- get_all_work_packages (openproject_mcp/api/work_packages.py), which
# update_version's sharing check reads with --------------------------------------


async def test_gateway_get_all_work_packages_reads_every_page(client, http):
    filters = json.dumps([{"version": {"operator": "=", "values": ["190"]}}])
    first = [{"id": n} for n in range(1, 101)]
    http.get(
        re.compile(rf"{API}/work_packages\?.*offset=1&.*"),
        payload={**collection(first), "total": 101},
    )
    http.get(
        re.compile(rf"{API}/work_packages\?.*offset=2&.*"),
        payload={**collection([{"id": 101}]), "total": 101},
    )
    result = await client.get_all_work_packages(filters)
    assert [wp["id"] for wp in result["_embedded"]["elements"]] == list(range(1, 102))
    assert (result["total"], result["count"]) == (101, 101)
    queries = []
    for _, url, _ in _calls(http):
        path, query = url.split("?", 1)
        assert path == f"{API}/work_packages"
        queries.append(parse_qs(query))
    # The filters travel quoted, as the JSON they are, with each page's
    # 1-based offset and pages of 100.
    assert queries == [
        {"filters": [filters], "offset": ["1"], "pageSize": ["100"]},
        {"filters": [filters], "offset": ["2"], "pageSize": ["100"]},
    ]


async def test_gateway_get_all_work_packages_stops_at_its_cap(client, http):
    http.get(
        re.compile(rf"{API}/work_packages.*"),
        payload={**collection([{"id": 1}, {"id": 2}, {"id": 3}]), "total": 5},
    )
    result = await client.get_all_work_packages(None, max_items=2)
    assert [wp["id"] for wp in result["_embedded"]["elements"]] == [1, 2]
    # count below total: the cap cut the list.
    assert (result["total"], result["count"]) == (5, 2)
    ((_, url, _),) = _calls(http)
    assert url == f"{API}/work_packages?offset=1&pageSize=100"


def test_the_texts_name_the_services_limit():
    """The limit the text and the published description name is the one
    the service applies (services/versions.py, MAX_CHECKED)."""
    from openproject_mcp.presentation import versions as presentation
    from openproject_mcp.results.versions import UpdatedVersion
    from openproject_mcp.services.versions import MAX_CHECKED

    limit = f"more than {MAX_CHECKED} work packages"
    assert limit in presentation.UNCHECKED
    assert limit in UpdatedVersion.model_fields["unlinked_checked"].description
