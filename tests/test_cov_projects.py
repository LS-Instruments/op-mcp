"""Project tools in openproject_mcp/tools/projects.py beyond listing (issue #17 tests). Network-free.

get_project edge cases, the hierarchy view's corner cases, create/update/
delete_project, add_subproject and get_subprojects: the payload sent to the
client, the validation done before it, and the text returned.
"""

import json
from pathlib import Path

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.tools import projects as pj

CONTRACT = Path(__file__).resolve().parent / "contract" / "fixtures"
VERSIONS = sorted((d.name for d in CONTRACT.iterdir() if d.is_dir()), key=int)


def _recorded(version, name):
    return json.loads((CONTRACT / version / f"{name}.json").read_text())["body"]


PARENT = {"id": 98, "name": "CS Tasks", "identifier": "tasks", "active": True}


class _Client:
    def __init__(
        self,
        project=PARENT,
        project_error=None,
        result=None,
        subprojects=(),
        fail_with=None,
        delete_ok=True,
        projects=(),
    ):
        self.project = project
        self.project_error = project_error
        self.result = result if result is not None else {}
        self.subprojects = list(subprojects)
        self.fail_with = fail_with
        self.delete_ok = delete_ok
        self.projects = list(projects)
        self.calls = []

    def _maybe_fail(self):
        if self.fail_with:
            raise self.fail_with

    async def get_all_projects(self, filters=None):
        self.calls.append(("get_all_projects", filters))
        self._maybe_fail()
        return {"total": len(self.projects), "_embedded": {"elements": self.projects}}

    async def get_project(self, project_id):
        self.calls.append(("get_project", project_id))
        if self.project_error:
            raise self.project_error
        return self.project

    async def create_project(self, data):
        self.calls.append(("create_project", data))
        self._maybe_fail()
        return self.result

    async def update_project(self, project_id, data):
        self.calls.append(("update_project", project_id, data))
        self._maybe_fail()
        return self.result

    async def delete_project(self, project_id):
        self.calls.append(("delete_project", project_id))
        self._maybe_fail()
        return self.delete_ok

    async def get_subprojects(self, parent_id):
        self.calls.append(("get_subprojects", parent_id))
        self._maybe_fail()
        return {"_embedded": {"elements": self.subprojects}}


def _use(monkeypatch, fake):
    monkeypatch.setattr(pj, "get_client", lambda: fake)
    return fake


def _project(pid, name, parent_href=None, active=True):
    return {
        "id": pid,
        "name": name,
        "identifier": name.lower(),
        "active": active,
        "_links": {"parent": {"href": parent_href}},
    }


# --- list_projects / hierarchy ------------------------------------------------------


async def test_list_projects_failure(monkeypatch):
    _use(monkeypatch, _Client(fail_with=OpenProjectAPIError(401, "Unauthorized")))
    with pytest.raises(ToolError) as caught:
        await pj.list_projects.fn()
    assert str(caught.value) == "Access denied: Failed to list projects: Unauthorized"


async def test_hierarchy_of_nothing(monkeypatch):
    _use(monkeypatch, _Client(projects=[]))
    assert await pj.list_projects.fn(show_hierarchy=True) == "No projects found."


@pytest.mark.parametrize(
    "href, expected",
    [
        (None, None),
        ("", None),
        ("/api/v3/projects/98", 98),
        ("/api/v3/projects/98/", 98),
        ("/api/v3/projects/tasks", None),
    ],
)
def test_parent_id(href, expected):
    assert pj._parent_id({"_links": {"parent": {"href": href}}}) == expected


def test_parent_id_without_links():
    assert pj._parent_id({}) is None
    assert pj._parent_id({"_links": {"parent": None}}) is None


async def test_hierarchy_nests_children_and_marks_orphans(monkeypatch):
    projects = [
        _project(1, "Root"),
        _project(2, "Child", "/api/v3/projects/1"),
        _project(3, "Grandchild", "/api/v3/projects/2", active=False),
        _project(4, "Orphan", "/api/v3/projects/77"),
        _project(5, "Odd", "/api/v3/projects/not-a-number"),
    ]
    _use(monkeypatch, _Client(projects=projects))
    result = await pj.list_projects.fn(show_hierarchy=True, active_only=False)
    assert "- **Root** (ID: 1, identifier: root)\n  Status: Active\n" in result
    assert "  - **Child** (ID: 2, identifier: child)\n    Status: Active\n" in result
    assert (
        "    - **Grandchild** (ID: 3, identifier: grandchild)\n      Status: Inactive\n"
        in result
    )
    assert (
        "- **Orphan** (ID: 4, identifier: orphan)\n  Status: Active\n  Parent: project 77 (not in this list)\n"
        in result
    )
    assert "- **Odd** (ID: 5, identifier: odd)\n  Status: Active\n" in result
    assert "Parent: project not-a-number" not in result


async def test_hierarchy_shows_duplicated_entries_once(monkeypatch):
    # The same child can come back twice when pages shift during pagination.
    child = _project(2, "Child", "/api/v3/projects/1")
    _use(monkeypatch, _Client(projects=[_project(1, "Root"), child, dict(child)]))
    result = await pj.list_projects.fn(show_hierarchy=True)
    assert result.count("**Child**") == 1


# --- get_project ---------------------------------------------------------------------


@pytest.mark.parametrize("project_id", ["", "   "])
async def test_get_project_rejects_blank_identifier(monkeypatch, project_id):
    fake = _use(monkeypatch, _Client())
    with pytest.raises(
        ToolError, match=r"^Invalid input: invalid project ID or identifier"
    ):
        await pj.get_project.fn(project_id=project_id)
    assert fake.calls == []


async def test_get_project_plain_string_description(monkeypatch):
    _use(
        monkeypatch,
        _Client(project={"id": 4, "name": "P", "description": "Plain text"}),
    )
    result = await pj.get_project.fn(project_id=4)
    assert result == (
        "✅ Project #4\n\n"
        "**Name**: P\n"
        "**Identifier**: N/A\n"
        "**Status**: Inactive\n"
        "**Public**: No\n"
        "\n**Description**:\nPlain text\n"
    )


async def test_get_project_failure(monkeypatch):
    _use(monkeypatch, _Client(project_error=OpenProjectAPIError(404, "Not Found")))
    with pytest.raises(ToolError) as caught:
        await pj.get_project.fn(project_id=4)
    assert str(caught.value) == "Not found: Failed to get project: Not Found"


@pytest.mark.parametrize("version", VERSIONS)
async def test_get_project_recorded_response(monkeypatch, version):
    body = _recorded(version, "project")
    _use(monkeypatch, _Client(project=body))
    result = await pj.get_project.fn(project_id=body["identifier"])
    assert result.startswith(f"✅ Project #{body['id']}\n\n**Name**: {body['name']}\n")
    assert f"**Identifier**: {body['identifier']}\n" in result
    assert f"**Status**: {'Active' if body['active'] else 'Inactive'}\n" in result
    assert f"**Created**: {body['createdAt']}\n" in result
    assert f"**Updated**: {body['updatedAt']}\n" in result
    # The recorded project has an empty markdown description: no empty section.
    assert ("**Description**" in result) == bool(body["description"]["raw"])


# --- create_project ---------------------------------------------------------------------

CREATED = {
    "id": 120,
    "name": "Optics",
    "identifier": "optics",
    "public": True,
    "status": "on_track",
}


async def test_create_project_sends_all_fields(monkeypatch):
    fake = _use(monkeypatch, _Client(result=CREATED))
    result = await pj.create_project.fn(
        name="Optics",
        identifier="optics",
        description="Lens work",
        public=True,
        status="on_track",
        parent_id=98,
    )
    assert fake.calls == [
        (
            "create_project",
            {
                "name": "Optics",
                "identifier": "optics",
                "description": "Lens work",
                "public": True,
                "status": "on_track",
                "parent_id": 98,
            },
        )
    ]
    assert result == (
        "✅ Project created successfully!\n\n"
        "**Name**: Optics\n"
        "**ID**: #120\n"
        "**Identifier**: optics\n"
        "**Public**: Yes\n"
        "**Status**: on_track\n"
    )


async def test_create_project_minimal(monkeypatch):
    fake = _use(monkeypatch, _Client(result={}))
    result = await pj.create_project.fn(
        name="Optics", identifier="optics", public=False
    )
    assert fake.calls == [
        ("create_project", {"name": "Optics", "identifier": "optics", "public": False})
    ]
    assert "**ID**: #N/A\n" in result and "**Public**: No\n" in result


async def test_create_project_failure(monkeypatch):
    _use(
        monkeypatch,
        _Client(
            fail_with=OpenProjectAPIError(422, "Identifier has already been taken")
        ),
    )
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await pj.create_project.fn(name="Optics", identifier="optics")
    assert str(caught.value) == (
        "Invalid input: Failed to create project: Identifier has already been taken"
    )


# --- add_subproject ----------------------------------------------------------------------


async def test_add_subproject_creates_under_active_parent(monkeypatch):
    fake = _use(monkeypatch, _Client(result={**CREATED, "public": False}))
    result = await pj.add_subproject.fn(
        parent_id=98,
        name="Optics",
        identifier="optics",
        description="Lens work",
        public=False,
    )
    assert fake.calls == [
        ("get_project", 98),
        (
            "create_project",
            {
                "name": "Optics",
                "identifier": "optics",
                "parent_id": 98,
                "description": "Lens work",
                "public": False,
            },
        ),
    ]
    assert result == (
        "✅ Subproject created successfully!\n\n"
        "**Subproject Name**: Optics\n"
        "**Subproject ID**: #120\n"
        "**Identifier**: optics\n"
        "**Public**: No\n"
        "\n**Parent Project**: CS Tasks (ID: #98)\n"
    )


async def test_add_subproject_minimal_payload(monkeypatch):
    fake = _use(monkeypatch, _Client(result=CREATED))
    await pj.add_subproject.fn(parent_id=98, name="Optics", identifier="optics")
    assert fake.calls[1] == (
        "create_project",
        {"name": "Optics", "identifier": "optics", "parent_id": 98},
    )


@pytest.mark.parametrize(
    "client_kwargs, expected",
    [
        (
            {"project": {**PARENT, "active": False}},
            "Invalid input: Parent project #98 is not active",
        ),
        ({"project": {"id": 98}}, "Invalid input: Parent project #98 is not active"),
        (
            {"project_error": OpenProjectAPIError(404, "Not Found")},
            "Not found: Parent project #98 not found or inaccessible: Not Found",
        ),
    ],
)
async def test_add_subproject_refuses_bad_parent(monkeypatch, client_kwargs, expected):
    fake = _use(monkeypatch, _Client(**client_kwargs))
    with pytest.raises(ToolError) as caught:
        await pj.add_subproject.fn(parent_id=98, name="X", identifier="x")
    assert str(caught.value) == expected
    assert [c[0] for c in fake.calls] == ["get_project"]


async def test_add_subproject_create_failure(monkeypatch):
    _use(monkeypatch, _Client(fail_with=OpenProjectAPIError(403, "Forbidden")))
    with pytest.raises(ToolError, match=r"^Access denied: ") as caught:
        await pj.add_subproject.fn(parent_id=98, name="X", identifier="x")
    assert str(caught.value) == "Access denied: Failed to create subproject: Forbidden"


# --- get_subprojects -----------------------------------------------------------------------


async def test_get_subprojects_lists_children(monkeypatch):
    children = [
        {
            "id": 120,
            "name": "Optics",
            "identifier": "optics",
            "active": True,
            "public": True,
        },
        {"id": 121, "name": "Mechanics", "identifier": "mech", "active": False},
    ]
    fake = _use(monkeypatch, _Client(subprojects=children))
    result = await pj.get_subprojects.fn(parent_id=98)
    assert fake.calls == [("get_project", 98), ("get_subprojects", 98)]
    assert result == (
        "✅ Subprojects of: CS Tasks (ID: #98)\n\n"
        "Found 2 subproject(s):\n\n"
        "1. **Optics**\n   - ID: #120\n   - Identifier: optics\n"
        "   - Status: Active\n   - Public: Yes\n\n"
        "2. **Mechanics**\n   - ID: #121\n   - Identifier: mech\n"
        "   - Status: Inactive\n   - Public: No\n\n"
    )


async def test_get_subprojects_none(monkeypatch):
    _use(monkeypatch, _Client())
    assert (
        await pj.get_subprojects.fn(parent_id=98)
        == "✅ No subprojects found for project: CS Tasks (ID: #98)"
    )


async def test_get_subprojects_unknown_parent(monkeypatch):
    fake = _use(
        monkeypatch, _Client(project_error=OpenProjectAPIError(404, "Not Found"))
    )
    with pytest.raises(ToolError, match=r"^Not found: ") as caught:
        await pj.get_subprojects.fn(parent_id=5)
    assert str(caught.value) == "Not found: Parent project #5 not found: Not Found"
    assert [c[0] for c in fake.calls] == ["get_project"]


async def test_get_subprojects_failure(monkeypatch):
    _use(
        monkeypatch,
        _Client(fail_with=OpenProjectAPIError(500, "Internal Server Error")),
    )
    with pytest.raises(ToolError, match=r"^OpenProject server error: ") as caught:
        await pj.get_subprojects.fn(parent_id=98)
    assert str(caught.value) == (
        "OpenProject server error: Failed to get subprojects: Internal Server Error"
    )


# --- update_project / delete_project ----------------------------------------------------------


async def test_update_project_sends_only_given_fields(monkeypatch):
    fake = _use(monkeypatch, _Client(result=CREATED))
    result = await pj.update_project.fn(
        project_id=120,
        name="Optics",
        identifier="optics",
        description="New text",
        public=True,
        status="on_track",
        parent_id=98,
    )
    assert fake.calls == [
        (
            "update_project",
            120,
            {
                "name": "Optics",
                "identifier": "optics",
                "description": "New text",
                "public": True,
                "status": "on_track",
                "parent_id": 98,
            },
        )
    ]
    assert result == (
        "✅ Project #120 updated successfully!\n\n"
        "**Name**: Optics\n"
        "**Identifier**: optics\n"
        "**Public**: Yes\n"
        "**Status**: on_track\n"
    )


async def test_update_project_single_falsy_field_is_sent(monkeypatch):
    fake = _use(monkeypatch, _Client(result={}))
    await pj.update_project.fn(project_id=120, public=False)
    assert fake.calls == [("update_project", 120, {"public": False})]


async def test_update_project_without_fields(monkeypatch):
    fake = _use(monkeypatch, _Client())
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await pj.update_project.fn(project_id=120)
    assert str(caught.value) == "Invalid input: No fields provided to update"
    assert fake.calls == []


async def test_update_project_failure(monkeypatch):
    _use(monkeypatch, _Client(fail_with=OpenProjectAPIError(409, "Conflict")))
    with pytest.raises(ToolError, match=r"^Conflict: ") as caught:
        await pj.update_project.fn(project_id=120, name="X")
    assert str(caught.value) == "Conflict: Failed to update project: Conflict"


async def test_delete_project(monkeypatch):
    fake = _use(monkeypatch, _Client())
    assert (
        await pj.delete_project.fn(project_id=120)
        == "✅ Project #120 deleted successfully"
    )
    assert fake.calls == [("delete_project", 120)]


async def test_delete_project_refused(monkeypatch):
    # KNOWN PRODUCTION BUG (#139): delete_project raises its "Failed to delete
    # project #120" ToolError inside its own try, so its `except Exception`
    # wraps it a second time: "OpenProject error: Failed to delete project:
    # OpenProject error: Failed to delete project #120". Left failing on purpose.
    fake = _use(monkeypatch, _Client(delete_ok=False))
    with pytest.raises(ToolError, match=r"^OpenProject error: ") as caught:
        await pj.delete_project.fn(project_id=120)
    assert str(caught.value) == "OpenProject error: Failed to delete project #120"
    assert fake.calls == [("delete_project", 120)]


async def test_delete_project_failure(monkeypatch):
    # KNOWN PRODUCTION BUG (#139): delete_project's `except` uses
    # failure(OPENPROJECT_ERROR, ...) instead of tool_error(e, ...), so a 403
    # is reported as "OpenProject error" rather than "Access denied" (and a
    # 404 would not be "Not found"). Left failing on purpose.
    fake = _use(monkeypatch, _Client(fail_with=OpenProjectAPIError(403, "Forbidden")))
    with pytest.raises(ToolError, match=r"^Access denied: ") as caught:
        await pj.delete_project.fn(project_id=120)
    assert str(caught.value) == "Access denied: Failed to delete project: Forbidden"
    assert fake.calls == [("delete_project", 120)]
