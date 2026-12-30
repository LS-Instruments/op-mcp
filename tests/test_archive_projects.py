"""archive_project and unarchive_project (#541), on the answers recorded on
every supported major."""

import json
import pathlib

import pytest
from aioresponses import aioresponses
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import NotFound, ValidationError, error_details
from openproject_mcp.client import OpenProjectClient

FIXTURES = pathlib.Path(__file__).parent / "contract" / "fixtures"
VERSIONS = sorted((d.name for d in FIXTURES.iterdir() if d.is_dir()), key=int)


def _recorded(version, name):
    return json.loads((FIXTURES / version / f"{name}.json").read_text("utf-8"))["body"]


class _Client:
    def __init__(self, result=None, projects=(), error=None, total=None):
        self.total = total
        self.result, self.projects, self.error = result, list(projects), error
        self.calls = []

    async def get_all_projects(self, filters=None):
        self.calls.append(("get_all_projects", json.loads(filters)))
        return {
            "total": self.total or len(self.projects),
            "_embedded": {"elements": self.projects},
        }

    async def set_project_active(self, project_id, active):
        self.calls.append(("set_project_active", project_id, active))
        if self.error:
            raise self.error
        return self.result


def _project(pid, *above, active=True):
    """A subproject, under the projects ``above`` it."""
    links = [{"href": f"/api/v3/projects/{n}", "title": f"Project {n}"} for n in above]
    return {
        "id": pid,
        "name": f"Project {pid}",
        "active": active,
        "_links": {"parent": links[-1], "ancestors": links},
    }


def _under(pid):
    """The read of every subproject of a project."""
    return (
        "get_all_projects",
        [{"ancestor": {"operator": "=", "values": [str(pid)]}}],
    )


@pytest.mark.parametrize("version", VERSIONS)
async def test_archive(call_tool, version):
    """The subprojects of every level are read before, and nothing after:
    who may archive a project may not see it any more."""
    archived = _recorded(version, "project_archived")
    pid = archived["id"]
    fake = _Client(
        archived,
        [
            _project(903, pid, 902),
            _project(902, pid),
            _project(904, pid, active=False),
        ],
    )
    result = await call_tool("archive_project", {"project_id": pid}, fake)
    assert fake.calls == [
        _under(pid),
        ("set_project_active", pid, False),
    ]
    data = result.structured_content
    assert data["active"] is False
    assert [s["id"] for s in data["archived_subprojects"]] == [902, 903]
    assert [n["code"] for n in data["notices"]] == ["administrator_restores"]
    text = result.content[0].text
    assert text.startswith(f"✅ Project #{pid} archived\n")
    assert "**Active**: No\n" in text
    assert "- Project 902 (ID: 902)\n- Project 903 (ID: 903)\n" in text
    assert "Only an OpenProject administrator can restore" in text


@pytest.mark.parametrize("version", VERSIONS)
async def test_unarchive(call_tool, version):
    """The recorded subproject stays archived, and the answer names it."""
    restored = _recorded(version, "project_unarchived")
    pid = restored["id"]
    still = _recorded(version, "projects_collection_archived")["_embedded"]["elements"]
    fake = _Client(restored, still)
    result = await call_tool("unarchive_project", {"project_id": pid}, fake)
    assert fake.calls == [
        _under(pid),
        ("set_project_active", pid, True),
    ]
    data = result.structured_content
    assert data["active"] is True
    names = [s["name"] for s in data["still_archived_subprojects"]]
    assert names == ["contract-archive-child"]
    assert "**Subprojects still archived**:\n- contract-archive-child" in (
        result.content[0].text
    )


async def test_without_subprojects(tool_text):
    archived = _recorded("18", "project_archived")
    text = await tool_text(
        "archive_project", _Client(archived), project_id=archived["id"]
    )
    assert "**Subprojects archived too**: none\n" in text


async def test_restored_again_names_what_is_still_archived(call_tool):
    """The project and a subproject are back already, the one below isn't."""
    restored = _recorded("18", "project_unarchived")
    pid = restored["id"]
    fake = _Client(
        restored, [_project(902, pid), _project(903, pid, 902, active=False)]
    )
    result = await call_tool("unarchive_project", {"project_id": pid}, fake)
    still = result.structured_content["still_archived_subprojects"]
    assert [s["id"] for s in still] == [903]


@pytest.mark.parametrize(
    ("tool", "fixture"),
    [
        ("archive_project", "project_archived"),
        ("unarchive_project", "project_unarchived"),
    ],
)
async def test_a_cut_list_says_so(call_tool, tool, fixture):
    answer = _recorded("18", fixture)
    fake = _Client(answer, [_project(902, answer["id"])], total=1500)
    result = await call_tool(tool, {"project_id": answer["id"]}, fake)
    codes = [n["code"] for n in result.structured_content["notices"]]
    assert "subprojects_cut" in codes
    assert "has 1500 subprojects" in result.content[0].text


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize(
    ("tool", "fixture", "said"),
    [
        (
            "archive_project",
            "error_422_project_archive_version_in_use",
            "Work packages in non descendant projects reference versions",
        ),
        (
            "unarchive_project",
            "error_422_project_archived_ancestor",
            "The project has an archived ancestor",
        ),
    ],
)
async def test_refused(tool_text, version, tool, fixture, said):
    """OpenProject's reason reaches the caller."""
    body = _recorded(version, fixture)
    fake = _Client(
        error=ValidationError(422, body["message"], error_details(json.dumps(body)))
    )
    with pytest.raises(ToolError, match=said):
        await tool_text(tool, fake, project_id=7)


async def test_unarchive_without_being_an_administrator(tool_text):
    """OpenProject hides an archived project from everybody else (404)."""
    fake = _Client(error=NotFound(404, "The requested resource could not be found."))
    with pytest.raises(
        ToolError,
        match="^Not found: Failed to unarchive project #7: .*isn't an administrator",
    ):
        await tool_text("unarchive_project", fake, project_id=7)


@pytest.mark.parametrize("active", [True, False])
async def test_what_is_sent(active):
    url = "https://op.example.com/api/v3/projects/7"
    async with OpenProjectClient("https://op.example.com/", "key") as client:
        with aioresponses() as http:
            http.patch(url, payload={"id": 7, "active": active})
            await client.set_project_active(7, active)
            [[request]] = http.requests.values()
    assert request.kwargs["json"] == {"active": active}
