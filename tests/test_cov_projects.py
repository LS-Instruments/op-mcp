"""Project tools in openproject_mcp/tools/projects.py beyond listing (issue #17 tests). Network-free.

get_project edge cases, the hierarchy view's corner cases, listing the
subprojects of a project, and create/update/delete_project: the payload sent
to the client, the validation done before it (an active parent, #144), and
the text returned.
"""

import json
from pathlib import Path

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import (
    OpenProjectAPIError,
    TransportError,
    UnreadableAnswer,
)
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.server import mcp
from openproject_mcp.utils import formatting

CONTRACT = Path(__file__).resolve().parent / "contract" / "fixtures"
VERSIONS = sorted((d.name for d in CONTRACT.iterdir() if d.is_dir()), key=int)


def _recorded(version, name):
    return json.loads((CONTRACT / version / f"{name}.json").read_text())["body"]


PARENT = {"id": 98, "name": "CS Tasks", "identifier": "tasks", "active": True}

# When a project was created and last changed, as OpenProject 15-18 send it:
# in UTC, with milliseconds.
TIMES = {
    "createdAt": "2026-10-01T08:00:00.431Z",
    "updatedAt": "2026-11-02T09:30:00.120Z",
}


def _detail(pid, name, *, parent=None, **fields):
    """A project as OpenProject 15-18 send it alone (project_representer.rb):
    its ID, identifier and name, the active and public flags, its
    description, both timestamps, and its parent link, with a null href for
    a top-level project."""
    return {
        "_type": "Project",
        "id": pid,
        "name": name,
        "identifier": name.lower(),
        "active": True,
        "public": False,
        "description": {"format": "markdown", "raw": "", "html": ""},
        **TIMES,
        "_links": {
            "self": {"href": f"/api/v3/projects/{pid}", "title": name},
            "parent": parent or {"href": None},
        },
        **fields,
    }


class _Client:
    def __init__(
        self,
        project=PARENT,
        project_error=None,
        result=None,
        fail_with=None,
        delete_ok=True,
        projects=(),
    ):
        self.project = project
        self.project_error = project_error
        self.result = result if result is not None else {}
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


def _project(pid, name, parent_href=None, active=True):
    return {
        "id": pid,
        "name": name,
        "identifier": name.lower(),
        "active": active,
        "_links": {"parent": {"href": parent_href}},
    }


def _filters(fake):
    """The filters each get_all_projects call sent, decoded."""
    return [
        json.loads(call[1]) if call[1] else None
        for call in fake.calls
        if call[0] == "get_all_projects"
    ]


ACTIVE = {"active": {"operator": "=", "values": ["t"]}}
CHILDREN_OF_98 = {"parent_id": {"operator": "=", "values": ["98"]}}


# --- list_projects / hierarchy ------------------------------------------------------


async def test_list_projects_failure(tool_text):
    fake = _Client(fail_with=OpenProjectAPIError(401, "Unauthorized"))
    with pytest.raises(ToolError) as caught:
        await tool_text("list_projects", fake)
    assert str(caught.value) == "Access denied: Failed to list projects: Unauthorized"


async def test_hierarchy_of_nothing(tool_text):
    fake = _Client(projects=[])
    assert (
        await tool_text("list_projects", fake, show_hierarchy=True)
        == "No projects found."
    )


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
    assert (
        formatting.project_parent_id({"_links": {"parent": {"href": href}}}) == expected
    )


def test_parent_id_without_links():
    assert formatting.project_parent_id({}) is None
    assert formatting.project_parent_id({"_links": {"parent": None}}) is None


async def test_hierarchy_nests_children_and_marks_orphans(tool_text):
    projects = [
        _project(1, "Root"),
        _project(2, "Child", "/api/v3/projects/1"),
        _project(3, "Grandchild", "/api/v3/projects/2", active=False),
        _project(4, "Orphan", "/api/v3/projects/77"),
        _project(5, "Odd", "/api/v3/projects/not-a-number"),
    ]
    fake = _Client(projects=projects)
    result = await tool_text(
        "list_projects", fake, show_hierarchy=True, active_only=False
    )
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


async def test_hierarchy_shows_duplicated_entries_once(tool_text):
    # The same child can come back twice when pages shift during pagination.
    child = _project(2, "Child", "/api/v3/projects/1")
    fake = _Client(projects=[_project(1, "Root"), child, dict(child)])
    result = await tool_text("list_projects", fake, show_hierarchy=True)
    assert result.count("**Child**") == 1


# --- list_projects(parent_id): the subprojects of a project (was get_subprojects) ---------


async def test_list_projects_parent_filter(tool_text):
    fake = _Client()
    await tool_text("list_projects", fake, parent_id=98)
    await tool_text("list_projects", fake, parent_id=98, active_only=False)
    await tool_text("list_projects", fake, parent_id=98, name_contains="opt")
    assert _filters(fake) == [
        [ACTIVE, CHILDREN_OF_98],
        [CHILDREN_OF_98],
        [
            ACTIVE,
            {"name_and_identifier": {"operator": "~", "values": ["opt"]}},
            CHILDREN_OF_98,
        ],
    ]
    # The filter does the work: no lookup of the parent first.
    assert [c[0] for c in fake.calls] == ["get_all_projects"] * 3


async def test_list_projects_without_parent_sends_no_parent_filter(tool_text):
    fake = _Client()
    await tool_text("list_projects", fake)
    await tool_text("list_projects", fake, active_only=False)
    assert _filters(fake) == [[ACTIVE], None]


async def test_list_projects_lists_the_children_it_gets(tool_text):
    children = [
        _project(120, "Optics", "/api/v3/projects/98"),
        _project(121, "Mechanics", "/api/v3/projects/98", active=False),
    ]
    fake = _Client(projects=children)
    result = await tool_text("list_projects", fake, parent_id=98, active_only=False)
    assert "**Optics** (ID: 120, identifier: optics)" in result
    assert "**Mechanics** (ID: 121, identifier: mechanics)" in result


async def test_list_projects_no_children(tool_text):
    fake = _Client(projects=[])
    result = await tool_text("list_projects", fake, parent_id=98)
    assert "No projects found" in result


async def test_list_projects_parent_id_must_be_positive(tool_text):
    tools = {t.name: t for t in await mcp.list_tools()}
    parent_id = tools["list_projects"].parameters["properties"]["parent_id"]
    assert {"type": "integer", "exclusiveMinimum": 0} in parent_id["anyOf"]
    fake = _Client()
    with pytest.raises(ToolError, match=r"^Invalid input: parent_id: "):
        await tool_text("list_projects", fake, parent_id=0)
    assert fake.calls == []


# --- get_project ---------------------------------------------------------------------


@pytest.mark.parametrize("project_id", ["", "   "])
async def test_get_project_rejects_blank_identifier(tool_text, project_id):
    fake = _Client()
    with pytest.raises(ToolError) as caught:
        await tool_text("get_project", fake, project_id=project_id)
    assert str(caught.value) == (
        "Invalid input: Failed to get project: invalid project ID or identifier: "
        "''; pass a project's numeric ID or its identifier, such as 'tasks' (see "
        "list_projects)"
    )
    assert fake.calls == []


async def test_get_project_plain_string_description(tool_text):
    fake = _Client(project={"id": 4, "name": "P", "description": "Plain text"})
    result = await tool_text("get_project", fake, project_id=4)
    assert result == (
        "✅ Project #4\n\n"
        "**Name**: P\n"
        "**Identifier**: N/A\n"
        "**Status**: Inactive\n"
        "**Public**: No\n"
        "**Parent**: none (top-level project)\n"
        "\n**Description**:\nPlain text\n"
    )


@pytest.mark.parametrize(
    "parent, line",
    [
        (
            {"href": "/api/v3/projects/489", "title": "LSI Projects"},
            "**Parent**: LSI Projects (#489)\n",
        ),
        ({"href": "/api/v3/projects/489"}, "**Parent**: Unknown (#489)\n"),
        ({"href": None}, "**Parent**: none (top-level project)\n"),
        (None, "**Parent**: none (top-level project)\n"),
        (
            {
                "href": "urn:openproject-org:api:v3:undisclosed",
                "title": "Undisclosed - The parent is invisible because of "
                "lacking permissions.",
            },
            "**Parent**: a project you can't see (undisclosed)\n",
        ),
    ],
)
async def test_get_project_shows_the_parent(tool_text, parent, line):
    project = {**_detail(4, "P"), "_links": {"parent": parent}}
    fake = _Client(project=project)
    assert line in await tool_text("get_project", fake, project_id=4)


async def test_get_project_failure(tool_text):
    fake = _Client(project_error=OpenProjectAPIError(404, "Not Found"))
    with pytest.raises(ToolError) as caught:
        await tool_text("get_project", fake, project_id=4)
    assert str(caught.value) == "Not found: Failed to get project: Not Found"


@pytest.mark.parametrize("version", VERSIONS)
async def test_get_project_recorded_response(tool_text, version):
    body = _recorded(version, "project")
    fake = _Client(project=body)
    result = await tool_text("get_project", fake, project_id=body["identifier"])
    assert result.startswith(f"✅ Project #{body['id']}\n\n**Name**: {body['name']}\n")
    assert f"**Identifier**: {body['identifier']}\n" in result
    assert f"**Status**: {'Active' if body['active'] else 'Inactive'}\n" in result
    assert f"**Created**: {body['createdAt']}\n" in result
    assert f"**Updated**: {body['updatedAt']}\n" in result
    parent = body["_links"].get("parent") or {}
    if parent.get("href"):
        assert f"**Parent**: {parent['title']} (#" in result
    else:
        assert "**Parent**: none (top-level project)\n" in result
    # The recorded project has an empty markdown description: no empty section.
    assert ("**Description**" in result) == bool(body["description"]["raw"])


# --- create_project ---------------------------------------------------------------------

# A project created at the top level, and one under CS Tasks (#98): the
# answer links the parent with its name.
CREATED = _detail(120, "Optics", public=True)
CREATED_UNDER_98 = _detail(
    120, "Optics", parent={"href": "/api/v3/projects/98", "title": "CS Tasks"}
)
CREATED_UNDER_98["public"] = True


async def test_create_project_sends_all_fields(tool_text):
    fake = _Client(result=CREATED_UNDER_98)
    result = await tool_text(
        "create_project",
        fake,
        name="Optics",
        identifier="optics",
        description="Lens work",
        public=True,
        parent_id=98,
    )
    assert fake.calls == [
        ("get_project", 98),
        (
            "create_project",
            {
                "name": "Optics",
                "identifier": "optics",
                "description": "Lens work",
                "public": True,
                "parent_id": 98,
            },
        ),
    ]
    assert result == (
        "✅ Project created successfully!\n\n"
        "**Name**: Optics\n"
        "**ID**: #120\n"
        "**Identifier**: optics\n"
        "**Public**: Yes\n"
        "**Active**: Yes\n"
        "**Parent project**: CS Tasks (ID: #98)\n"
    )


async def test_create_project_minimal(tool_text):
    fake = _Client(result={"id": 8})
    result = await tool_text(
        "create_project", fake, name="Optics", identifier="optics", public=False
    )
    # No parent: no parent lookup, no parent line.
    assert fake.calls == [
        ("create_project", {"name": "Optics", "identifier": "optics", "public": False})
    ]
    assert result == (
        "✅ Project created successfully!\n\n"
        "**Name**: N/A\n"
        "**ID**: #8\n"
        "**Identifier**: N/A\n"
        "**Public**: No\n"
        "**Active**: Yes\n"
    )


async def test_create_project_reports_inactive_result(tool_text):
    fake = _Client(result={**CREATED, "active": False})
    result = await tool_text("create_project", fake, name="Optics", identifier="optics")
    assert "**Active**: No\n" in result
    assert "**Status**" not in result


async def test_create_subproject_minimal_payload(tool_text):
    fake = _Client(result=CREATED_UNDER_98)
    await tool_text(
        "create_project", fake, name="Optics", identifier="optics", parent_id=98
    )
    assert fake.calls == [
        ("get_project", 98),
        ("create_project", {"name": "Optics", "identifier": "optics", "parent_id": 98}),
    ]


def _error_body(identifier, message):
    return json.dumps(
        {
            "_type": "Error",
            "errorIdentifier": f"urn:openproject-org:api:v3:errors:{identifier}",
            "message": message,
        }
    )


# The parent lookup's failures as the client reports them, hint included:
# OpenProject's 403 MissingPermission answer (15-18 answer a project the user
# may not see with a 404 instead, but #409 decided this answer names the
# parent should one come), what OpenProject sends for a rejected API key and
# for an OAuth token without the API's scope (as in
# tests/test_auth_error_hints.py), what a proxy sends for its login, and a 403
# page from something in front of OpenProject.
_HTTP = OpenProjectClient("https://op.test", "k")
MISSING_PERMISSION = _HTTP._api_error(
    403,
    _error_body("MissingPermission", "You are not authorized to access this resource."),
)
REJECTED_KEY = _HTTP._api_error(
    401,
    _error_body("Unauthenticated", "You did not provide the correct credentials."),
    {"WWW-Authenticate": 'Basic realm="OpenProject API"'},
)
PROXY_LOGIN = _HTTP._api_error(407, "<html>Proxy Authentication Required</html>")
TOKEN_SCOPE = _HTTP._api_error(
    403,
    _error_body("Unauthenticated", "You did not provide the correct credentials."),
    {
        "WWW-Authenticate": 'Bearer realm="OpenProject API", scope="api_v3", '
        'error="insufficient_scope"'
    },
)
OTHER_FORBIDDEN = _HTTP._api_error(403, "<html>Forbidden</html>")
PARENT_NOT_ACTIVE = (
    "Invalid input: Failed to create project: parent project #98 is not active "
    "(it is archived); pass an active project as parent_id (see list_projects)"
)


@pytest.mark.parametrize(
    "client_kwargs, expected",
    [
        ({"project": {**PARENT, "active": False}}, PARENT_NOT_ACTIVE),
        ({"project": {"id": 98}}, PARENT_NOT_ACTIVE),
        (
            {"project_error": OpenProjectAPIError(404, "Not Found")},
            "Not found: Parent project #98 not found or inaccessible: Not Found",
        ),
        (
            {"project_error": MISSING_PERMISSION},
            f"Access denied: Parent project #98 not found or inaccessible: "
            f"{MISSING_PERMISSION}",
        ),
        # Any other failure of the lookup says nothing about the parent: it is
        # reported as a failed create, with its own category and hint (#409).
        # A rejected key, a proxy login, a token without the API's scope, and
        # a 403 that isn't OpenProject's MissingPermission (a proxy's page):
        (
            {"project_error": REJECTED_KEY},
            f"Access denied: Failed to create project: {REJECTED_KEY}",
        ),
        (
            {"project_error": PROXY_LOGIN},
            f"Access denied: Failed to create project: {PROXY_LOGIN}",
        ),
        (
            {"project_error": TOKEN_SCOPE},
            f"Access denied: Failed to create project: {TOKEN_SCOPE}",
        ),
        (
            {"project_error": OTHER_FORBIDDEN},
            f"Access denied: Failed to create project: {OTHER_FORBIDDEN}",
        ),
        (
            {"project_error": TransportError("Connection refused")},
            "Connection failed: Failed to create project: Connection refused",
        ),
        (
            {"project_error": OpenProjectAPIError(503, "Service Unavailable")},
            "OpenProject server error: Failed to create project: Service Unavailable",
        ),
        (
            {"project_error": UnreadableAnswer("not JSON")},
            "Internal error: Failed to create project: not JSON",
        ),
        (
            {"project_error": OpenProjectAPIError(422, "Invalid")},
            "Invalid input: Failed to create project: Invalid",
        ),
    ],
)
async def test_create_project_refuses_bad_parent(tool_text, client_kwargs, expected):
    fake = _Client(**client_kwargs)
    with pytest.raises(ToolError) as caught:
        await tool_text("create_project", fake, name="X", identifier="x", parent_id=98)
    assert str(caught.value) == expected
    # Refused before anything is created.
    assert [c[0] for c in fake.calls] == ["get_project"]


async def test_create_project_failure(tool_text):
    fake = _Client(
        fail_with=OpenProjectAPIError(422, "Identifier has already been taken")
    )
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text("create_project", fake, name="Optics", identifier="optics")
    assert str(caught.value) == (
        "Invalid input: Failed to create project: Identifier has already been taken"
    )


async def test_create_subproject_failure(tool_text):
    fake = _Client(fail_with=OpenProjectAPIError(403, "Forbidden"))
    with pytest.raises(ToolError, match=r"^Access denied: ") as caught:
        await tool_text("create_project", fake, name="X", identifier="x", parent_id=98)
    assert str(caught.value) == "Access denied: Failed to create project: Forbidden"
    assert [c[0] for c in fake.calls] == ["get_project", "create_project"]


# --- status is no longer a parameter (#144) ----------------------------------------------


@pytest.mark.parametrize("tool", ["create_project", "update_project"])
async def test_status_is_not_a_parameter(tool):
    tools = {t.name: t for t in await mcp.list_tools()}
    assert "status" not in tools[tool].parameters["properties"]


@pytest.mark.parametrize(
    "tool, arguments",
    [
        ("create_project", {"name": "Optics", "identifier": "optics"}),
        ("update_project", {"project_id": 120, "name": "Optics"}),
    ],
)
async def test_status_is_refused_and_not_sent(tool_text, tool, arguments):
    fake = _Client(result=CREATED)
    with pytest.raises(ToolError, match=r"^Invalid input: status: unknown parameter"):
        await tool_text(tool, fake, **arguments, status="on_track")
    assert fake.calls == []
    # Without it the same call goes through, and sends no status.
    await tool_text(tool, fake, **arguments)
    (call,) = fake.calls
    assert "status" not in call[-1]


# --- update_project / delete_project ----------------------------------------------------------


async def test_update_project_sends_only_given_fields(tool_text):
    fake = _Client(result=CREATED_UNDER_98)
    result = await tool_text(
        "update_project",
        fake,
        project_id=120,
        name="Optics",
        identifier="optics",
        description="New text",
        public=True,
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
                "parent_id": 98,
            },
        )
    ]
    assert result == (
        "✅ Project #120 updated successfully!\n\n"
        "**Name**: Optics\n"
        "**Identifier**: optics\n"
        "**Public**: Yes\n"
        "**Active**: Yes\n"
    )


async def test_update_project_reports_active_flag(tool_text):
    fake = _Client(result={"id": 120, "active": False})
    result = await tool_text("update_project", fake, project_id=120, name="X")
    assert "**Active**: No\n" in result
    fake = _Client(result={"id": 120})
    result = await tool_text("update_project", fake, project_id=120, name="X")
    assert "**Active**: Yes\n" in result
    assert "**Status**" not in result


async def test_update_project_single_falsy_field_is_sent(tool_text):
    fake = _Client(result=CREATED)
    await tool_text("update_project", fake, project_id=120, public=False)
    assert fake.calls == [("update_project", 120, {"public": False})]


async def test_update_project_without_fields(tool_text):
    fake = _Client()
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text("update_project", fake, project_id=120)
    assert str(caught.value) == (
        "Invalid input: Failed to update project: no field to update: pass at "
        "least one of name, identifier, description, public, parent_id"
    )
    assert fake.calls == []


async def test_update_project_failure(tool_text):
    fake = _Client(fail_with=OpenProjectAPIError(409, "Conflict"))
    with pytest.raises(ToolError, match=r"^Conflict: ") as caught:
        await tool_text("update_project", fake, project_id=120, name="X")
    assert str(caught.value) == "Conflict: Failed to update project: Conflict"


async def test_delete_project(tool_text):
    fake = _Client()
    assert (
        await tool_text("delete_project", fake, project_id=120)
        == "✅ Project #120 deleted successfully"
    )
    assert fake.calls == [("delete_project", 120)]


async def test_delete_project_refused(tool_text):
    fake = _Client(delete_ok=False)
    with pytest.raises(ToolError, match=r"^OpenProject error: ") as caught:
        await tool_text("delete_project", fake, project_id=120)
    assert str(caught.value) == "OpenProject error: Failed to delete project #120"
    assert fake.calls == [("delete_project", 120)]


async def test_delete_project_failure(tool_text):
    fake = _Client(fail_with=OpenProjectAPIError(403, "Forbidden"))
    with pytest.raises(ToolError, match=r"^Access denied: ") as caught:
        await tool_text("delete_project", fake, project_id=120)
    assert str(caught.value) == "Access denied: Failed to delete project: Forbidden"
    assert fake.calls == [("delete_project", 120)]
