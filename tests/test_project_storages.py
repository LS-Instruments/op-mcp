"""list_project_storages (#540): which file storages a project uses, and the
folder it has in each. Network-free.

OpenProject 15-18 only read these links (GET /project_storages, filtered by
project). A storage the API key may not see is left out without a word, so an
empty list says so. The filter refuses a project that is archived, unknown or
invisible with the same 400, "missing or malformed", so the tool asks for the
project to say which it is.
"""

import json
from urllib.parse import parse_qs, urlsplit

import pytest
from aioresponses import aioresponses
from fastmcp.exceptions import ToolError
from pydantic import ValidationError
from result_cases import EMPTY_COLLECTION, VERSIONS, load
from tool_args import validate_args

from openproject_mcp.api.errors import NotFound, OpenProjectAPIError
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.tools import projects as project_tools

REFUSED = "The query parameter 'filters' is missing or malformed."


def _link(storage, *, mode="manual", folder="/api/v3/storages/3/files/4711"):
    links = {
        "self": {"href": "/api/v3/project_storages/9"},
        "storage": storage,
        "project": {"href": "/api/v3/projects/7", "title": "Assembly X"},
    }
    if folder:
        links["projectFolder"] = {"href": folder}
    return {
        "_type": "ProjectStorage",
        "id": 9,
        "projectFolderMode": mode,
        "_links": links,
    }


NEXTCLOUD = {"href": "/api/v3/storages/3", "title": "Drawings"}


class _Storages:
    """A fake client: the storages, or the filter's refusal, and what reading
    the project gives."""

    def __init__(self, *elements, refused=False, project=None):
        self.elements, self.refused, self.project = elements, refused, project
        self.filters = None

    async def get_project_storages(self, filters=None):
        self.filters = json.loads(filters)
        if self.refused:
            raise OpenProjectAPIError(400, REFUSED)
        return {
            "total": len(self.elements),
            "count": len(self.elements),
            "_embedded": {"elements": list(self.elements)},
        }

    async def get_project(self, project_id):
        if isinstance(self.project, Exception):
            raise self.project
        return self.project


async def test_a_storage_with_its_folder(call_tool):
    fake = _Storages(_link(NEXTCLOUD))
    result = await call_tool("list_project_storages", {"project_id": 7}, fake)
    assert fake.filters == [{"projectId": {"operator": "=", "values": ["7"]}}]
    data = result.structured_content
    assert data["items"] == [
        {
            "id": 9,
            "storage": {"id": 3, "name": "Drawings"},
            "folder_mode": "manual",
            "folder_id": "4711",
        }
    ]
    assert data["page"]["total"] == 1 and data["notices"] == []
    text = result.content[0].text
    assert "- **Drawings** (storage ID: 3)\n" in text
    assert "  Folder mode: manual (an existing folder" in text
    assert "  Project folder: ID 4711\n" in text


@pytest.mark.parametrize(
    ("href", "folder_id"),
    [
        ("/api/v3/storages/3/files/01AZJL5PN6Y2GOVW", "01AZJL5PN6Y2GOVW"),
        ("/api/v3/storages/3/files/b!Xa9:01AZ", "b!Xa9:01AZ"),
        ("/openproject/api/v3/storages/3/files/12", "12"),
    ],
)
async def test_the_folder_id_is_what_the_storage_calls_it(call_tool, href, folder_id):
    fake = _Storages(_link(NEXTCLOUD, folder=href))
    result = await call_tool("list_project_storages", {"project_id": 7}, fake)
    (item,) = result.structured_content["items"]
    assert item["folder_id"] == folder_id


async def test_a_mode_without_a_folder(call_tool):
    fake = _Storages(_link(NEXTCLOUD, mode="inactive", folder=None))
    result = await call_tool("list_project_storages", {"project_id": 7}, fake)
    (item,) = result.structured_content["items"]
    assert (item["folder_mode"], item["folder_id"]) == ("inactive", None)
    text = result.content[0].text
    assert "Folder mode: inactive (no specific folder)" in text
    assert "Project folder: not set" in text


async def test_none_may_mean_hidden(call_tool):
    result = await call_tool("list_project_storages", {"project_id": 7}, _Storages())
    (notice,) = result.structured_content["notices"]
    assert notice["code"] == "storages_may_be_hidden"
    text = result.content[0].text
    assert "No file storages found." in text and "View file links" in text
    assert "Work packages module is off" in text


async def test_an_unknown_project_is_not_found(tool_text):
    fake = _Storages(refused=True, project=NotFound(404, "no such project"))
    with pytest.raises(ToolError, match=r"^Not found: .*project #7.*no such project"):
        await tool_text("list_project_storages", fake, project_id=7)


async def test_an_archived_project_is_named_as_such(tool_text):
    fake = _Storages(refused=True, project={"id": 7, "active": False})
    with pytest.raises(ToolError) as raised:
        await tool_text("list_project_storages", fake, project_id=7)
    assert str(raised.value) == (
        "Invalid input: Failed to list the file storages of project #7: project "
        "#7 is archived, and OpenProject lists file storages only for active "
        "projects"
    )


async def test_any_other_refusal_is_passed_on(tool_text):
    fake = _Storages(refused=True, project={"id": 7, "active": True})
    with pytest.raises(ToolError, match="missing or malformed"):
        await tool_text("list_project_storages", fake, project_id=7)


async def test_an_error_that_isnt_the_filters_is_passed_on(tool_text):
    class _Down(_Storages):
        async def get_project_storages(self, filters=None):
            raise OpenProjectAPIError(500, "down")

    with pytest.raises(ToolError, match="down"):
        await tool_text("list_project_storages", _Down(), project_id=7)


def test_the_project_id_is_positive():
    with pytest.raises(ValidationError):
        validate_args(project_tools.list_project_storages, project_id=0)


@pytest.mark.parametrize("version", VERSIONS)
async def test_the_recorded_storages(version, call_tool):
    recorded = load(version, "project_storages_collection")["_embedded"]["elements"]
    fake = _Storages(*recorded)
    result = await call_tool("list_project_storages", {"project_id": 7}, fake)
    modes = {
        item["folder_mode"]: item["folder_id"]
        for item in result.structured_content["items"]
    }
    assert modes == {"manual": "4711", "automatic": None, "inactive": None}
    assert load(version, "project_storages_collection_empty")["total"] == 0


async def test_the_request(monkeypatch):
    client = OpenProjectClient("https://op.example.test", "key")
    with aioresponses() as http:
        http.get(
            "https://op.example.test/api/v3/project_storages", payload=EMPTY_COLLECTION
        )
        http.get(
            'https://op.example.test/api/v3/project_storages?filters=[{"projectId":1}]',
            payload=EMPTY_COLLECTION,
        )
        try:
            assert (await client.get_project_storages())["total"] == 0
            await client.get_project_storages('[{"projectId":1}]')
        finally:
            await client.aclose()
        sent = [url for _, url in http.requests]
    assert not sent[0].query_string
    query = parse_qs(urlsplit(str(sent[1])).query)
    assert query == {"filters": ['[{"projectId":1}]']}
