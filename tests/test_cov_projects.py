"""Project tools in openproject_mcp/tools/projects.py beyond listing (issue #17 tests). Network-free.

get_project edge cases, the hierarchy view's corner cases, listing the
subprojects of a project, and create/update/delete_project: the payload sent
to the client, the validation done before it (an active parent, #144), and
the text returned, which states every fact the structured content carries
(ADR 0006, #277 area 10).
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
from openproject_mcp.mapping import projects as projects_mapping
from openproject_mcp.server import mcp

CONTRACT = Path(__file__).resolve().parent / "contract" / "fixtures"
VERSIONS = sorted((d.name for d in CONTRACT.iterdir() if d.is_dir()), key=int)


def _recorded(version, name):
    return json.loads(
        (CONTRACT / version / f"{name}.json").read_text(encoding="utf-8")
    )["body"]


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
        self.projects_total = None  # the total OpenProject reports: len(projects)
        self.calls = []

    def _maybe_fail(self):
        if self.fail_with:
            raise self.fail_with

    async def get_all_projects(self, filters=None):
        self.calls.append(("get_all_projects", filters))
        self._maybe_fail()
        total = (
            len(self.projects) if self.projects_total is None else self.projects_total
        )
        return {"total": total, "_embedded": {"elements": self.projects}}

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
        == "No projects found in hierarchical view."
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
    item = projects_mapping.project_item(_project(1, "P", href))
    assert (item.parent.id if item.parent else None) == expected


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
    assert (
        "- **Root** (ID: 1, identifier: root, kind: project)\n  Active: Yes\n"
    ) in result
    assert (
        "  - **Child** (ID: 2, identifier: child, kind: project)\n"
        "    Active: Yes\n"
        "    Parent: Unknown (ID: 1, kind: project)\n"
    ) in result
    assert (
        "    - **Grandchild** (ID: 3, identifier: grandchild, kind: project)\n"
        "      Active: No\n"
        "      Parent: Unknown (ID: 2, kind: project)\n"
    ) in result
    assert (
        "- **Orphan** (ID: 4, identifier: orphan, kind: project)\n"
        "  Active: Yes\n"
        "  Parent: Unknown (ID: 77, kind: project) (not in this list)\n"
    ) in result
    assert "- **Odd** (ID: 5, identifier: odd, kind: project)\n" in result
    assert "not-a-number" not in result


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
    assert "**Optics** (ID: 120, identifier: optics, kind: project)" in result
    assert "**Mechanics** (ID: 121, identifier: mechanics, kind: project)" in result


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


@pytest.mark.parametrize(
    "parent, line",
    [
        (
            {"href": "/api/v3/projects/489", "title": "Example Group"},
            "**Parent**: Example Group (ID: 489, kind: project)\n",
        ),
        (
            {"href": "/api/v3/projects/489"},
            "**Parent**: Unknown (ID: 489, kind: project)\n",
        ),
        ({"href": None}, "**Parent**: none (top-level project)\n"),
        (None, "**Parent**: none (top-level project)\n"),
        (
            {
                "href": "urn:openproject-org:api:v3:undisclosed",
                "title": "Undisclosed - The parent is invisible because of "
                "lacking permissions.",
            },
            "**Parent**: hidden (a project you can't see)\n",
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
    assert f"**Active**: {'Yes' if body['active'] else 'No'}\n" in result
    assert f"**Created**: {body['createdAt']}\n" in result
    assert f"**Updated**: {body['updatedAt']}\n" in result
    parent = body["_links"].get("parent") or {}
    if parent.get("href"):
        assert f"**Parent**: {parent['title']} (ID: " in result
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
        "**Kind**: project\n"
        "**Public**: Yes\n"
        "**Active**: Yes\n"
        "**Project status**: not set\n"
        "**Parent**: CS Tasks (ID: 98, kind: project)\n"
        "\n**Created**: 2026-10-01T08:00:00.431Z\n"
        "**Updated**: 2026-11-02T09:30:00.120Z\n"
    )


async def test_create_project_minimal(tool_text):
    fake = _Client(result={**CREATED, "public": False})
    result = await tool_text(
        "create_project", fake, name="Optics", identifier="optics", public=False
    )
    # No parent: no parent lookup.
    assert fake.calls == [
        ("create_project", {"name": "Optics", "identifier": "optics", "public": False})
    ]
    assert result == (
        "✅ Project created successfully!\n\n"
        "**Name**: Optics\n"
        "**ID**: #120\n"
        "**Identifier**: optics\n"
        "**Kind**: project\n"
        "**Public**: No\n"
        "**Active**: Yes\n"
        "**Project status**: not set\n"
        "**Parent**: none (top-level project)\n"
        "\n**Created**: 2026-10-01T08:00:00.431Z\n"
        "**Updated**: 2026-11-02T09:30:00.120Z\n"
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
        "**Kind**: project\n"
        "**Public**: Yes\n"
        "**Active**: Yes\n"
        "**Project status**: not set\n"
        "**Parent**: CS Tasks (ID: 98, kind: project)\n"
        "\n**Created**: 2026-10-01T08:00:00.431Z\n"
        "**Updated**: 2026-11-02T09:30:00.120Z\n"
    )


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


# --- the text (ADR 0006, #277 area 10) ----------------------------------------------
#
# The text states every fact the structured content carries. The parity
# check (tests/test_parity.py) finds most of them by value; these tests pin
# the lines it can't guard: a parent the API key can't see worded as hidden,
# not as top-level or Unknown (the check finds the line left out, not its
# wording), every item's kind, "project" included
# (the heading holds the word), the tree's layout, and "..." only after a
# description the list cut.

UNDISCLOSED_PARENT = {
    "href": "urn:openproject-org:api:v3:undisclosed",
    "title": "Undisclosed - The parent is invisible because of lacking permissions.",
}
PROGRAM_PARENT = {"href": "/api/v3/programs/2", "title": "Launch"}
HIDDEN = "hidden (a project you can't see)"
WHOLE_LIST = (
    "\n📄 **Pagination**: Showing 1-{0} of {0} projects total: the whole list\n"
)


def _listed(pid, name, parent=None, **fields):
    """A project as a list holds it: as alone (``_detail``)."""
    return _detail(pid, name, parent=parent, **fields)


PROJECT_LISTS = {
    "nested": [
        _listed(1, "Root", description={"raw": "Root work"}),
        _listed(2, "Child", {"href": "/api/v3/projects/1", "title": "Root"}),
        _listed(
            3,
            "Grandchild",
            {"href": "/api/v3/projects/2", "title": "Child"},
            active=False,
        ),
        _listed(4, "Orphan", {"href": "/api/v3/projects/77", "title": "Gone"}),
        _listed(5, "Hidden parent", UNDISCLOSED_PARENT),
    ],
    "workspaces": [
        _listed(1, "Strategy", _type="Portfolio"),
        _listed(
            2,
            "Launch",
            {"href": "/api/v3/portfolios/1", "title": "Strategy"},
            _type="Program",
        ),
        _listed(3, "Website", PROGRAM_PARENT),
        _listed(4, "Orphan", {"href": "/api/v3/portfolios/99", "title": "Gone"}),
    ],
}


async def _list_text(tool_text, projects, *, tree, total=None):
    fake = _Client(projects=projects)
    if total is not None:
        fake.projects_total = total
    return await tool_text(
        "list_projects", fake, show_hierarchy=tree, active_only=False
    )


async def test_the_flat_list_gives_each_projects_kind_and_parent(tool_text):
    """Every item names its kind, "project" included, and its parent by name,
    ID and kind; a parent the API key can't see reads as hidden, and a
    top-level project gets no parent line."""
    text = await _list_text(tool_text, PROJECT_LISTS["nested"], tree=False)
    assert text == (
        "✅ Found 5 projects:\n\n"
        "- **Root** (ID: 1, identifier: root, kind: project)\n"
        "  Active: Yes\n"
        "  Description: Root work\n\n"
        "- **Child** (ID: 2, identifier: child, kind: project)\n"
        "  Active: Yes\n"
        "  Parent: Root (ID: 1, kind: project)\n\n"
        "- **Grandchild** (ID: 3, identifier: grandchild, kind: project)\n"
        "  Active: No\n"
        "  Parent: Child (ID: 2, kind: project)\n\n"
        "- **Orphan** (ID: 4, identifier: orphan, kind: project)\n"
        "  Active: Yes\n"
        "  Parent: Gone (ID: 77, kind: project)\n\n"
        "- **Hidden parent** (ID: 5, identifier: hidden parent, kind: project)\n"
        "  Active: Yes\n"
        f"  Parent: {HIDDEN}\n\n" + WHOLE_LIST.format(5)
    )


async def test_the_tree_nests_each_project_under_its_parent(tool_text):
    """The tree puts a subproject under its parent and still names the
    parent; a project whose parent isn't listed sits at the top with its
    parent marked as not in the list, and one whose parent is hidden at the
    top with its parent as hidden, not as a top-level project."""
    text = await _list_text(tool_text, PROJECT_LISTS["nested"], tree=True)
    assert text == (
        "✅ Found 5 projects in hierarchical view:\n\n"
        "- **Root** (ID: 1, identifier: root, kind: project)\n"
        "  Active: Yes\n"
        "  Description: Root work\n"
        "  - **Child** (ID: 2, identifier: child, kind: project)\n"
        "    Active: Yes\n"
        "    Parent: Root (ID: 1, kind: project)\n"
        "    - **Grandchild** (ID: 3, identifier: grandchild, kind: project)\n"
        "      Active: No\n"
        "      Parent: Child (ID: 2, kind: project)\n"
        "- **Orphan** (ID: 4, identifier: orphan, kind: project)\n"
        "  Active: Yes\n"
        "  Parent: Gone (ID: 77, kind: project) (not in this list)\n"
        "- **Hidden parent** (ID: 5, identifier: hidden parent, kind: project)\n"
        "  Active: Yes\n"
        f"  Parent: {HIDDEN}\n" + WHOLE_LIST.format(5)
    )


@pytest.mark.parametrize("tree", [False, True], ids=["flat", "tree"])
async def test_a_hidden_parent_never_reads_as_top_level(tool_text, tree):
    """A project whose parent the API key can't see (the undisclosed URN,
    published as a parent with a null ID and name) says so in both views;
    only a top-level one has no parent line (#277 area 10, decision 3)."""
    projects = [
        _listed(5, "Hidden parent", UNDISCLOSED_PARENT),
        _listed(6, "Top"),
    ]
    text = await _list_text(tool_text, projects, tree=tree)
    hidden, top = text.split("- **Top**")
    assert f"  Parent: {HIDDEN}\n" in hidden
    assert "Parent" not in top
    assert "not in this list" not in text


@pytest.mark.parametrize("tree", [False, True], ids=["flat", "tree"])
async def test_the_list_gives_programs_and_portfolios_their_kind(tool_text, tree):
    text = await _list_text(tool_text, PROJECT_LISTS["workspaces"], tree=tree)
    indent = "  " if tree else ""
    for line in (
        "- **Strategy** (ID: 1, identifier: strategy, kind: portfolio)\n",
        f"{indent}- **Launch** (ID: 2, identifier: launch, kind: program)\n",
        f"{indent}  Parent: Strategy (ID: 1, kind: portfolio)\n",
        f"{indent * 2}- **Website** (ID: 3, identifier: website, kind: project)\n",
        f"{indent * 2}  Parent: Launch (ID: 2, kind: program)\n",
        "  Parent: Gone (ID: 99, kind: portfolio)"
        + (" (not in this list)\n" if tree else "\n"),
    ):
        assert line in text, (line, text)


@pytest.mark.parametrize("tree", [False, True], ids=["flat", "tree"])
async def test_only_a_cut_description_ends_in_an_ellipsis(tool_text, tree):
    """Both views give the description on one line; one longer than 100
    characters is cut there and followed by "...", a shorter one is given
    whole, without it, and one of whitespace only gets no line."""
    long = "word\n\n" * 30
    exact = "x" * 100
    projects = [
        _listed(6, "Ops", description={"raw": long}),
        _listed(7, "Short", description={"raw": "Lens work\nand mounts"}),
        _listed(8, "Exact", description={"raw": exact}),
        _listed(9, "Blank", description={"raw": "  \n "}),
    ]
    text = await _list_text(tool_text, projects, tree=tree)
    assert f"  Description: {('word ' * 20)[:100]}...\n" in text
    assert "  Description: Lens work and mounts\n" in text
    assert f"  Description: {exact}\n" in text
    assert text.count("Description:") == 3
    assert text.count("...") == 1


@pytest.mark.parametrize("tree", [False, True], ids=["flat", "tree"])
async def test_a_cut_list_warns_and_gives_the_total(tool_text, tree):
    """A list the safety limit cut says so with the shared warning, and the
    footer gives the total; the heading counts what it shows, in the
    singular for one."""
    text = await _list_text(tool_text, [_listed(1, "A")], tree=tree, total=1500)
    view = " in hierarchical view" if tree else ""
    assert text.startswith(
        f"✅ Found 1 project{view}:\n\n"
        "⚠️ Showing 1 of 1500 projects: the list was cut at the safety limit. "
        "Narrow it with name_contains to find a specific project.\n\n"
        "- **A** (ID: 1, identifier: a, kind: project)\n"
    ), text
    assert text.endswith("\n📄 **Pagination**: Showing 1-1 of 1500 projects total\n")


async def test_a_list_of_one_says_it_is_whole_in_the_singular(tool_text):
    text = await _list_text(tool_text, [_listed(1, "A")], tree=False)
    assert text.startswith("✅ Found 1 project:\n\n")
    assert text.endswith("Showing 1-1 of 1 project total: the whole list\n")


DETAILS = {
    "top-level": (_detail(4, "P"), "Project", "project", "none (top-level project)"),
    "subproject": (
        _detail(
            5, "Sub", parent={"href": "/api/v3/projects/489", "title": "Example Group"}
        ),
        "Project",
        "project",
        "Example Group (ID: 489, kind: project)",
    ),
    "hidden parent": (
        _detail(7, "Visible", parent=UNDISCLOSED_PARENT),
        "Project",
        "project",
        HIDDEN,
    ),
    "in a program": (
        _detail(3, "Website", parent=PROGRAM_PARENT),
        "Project",
        "project",
        "Launch (ID: 2, kind: program)",
    ),
    "program": (
        _detail(
            2,
            "Launch",
            parent={"href": "/api/v3/portfolios/1", "title": "Strategy"},
            _type="Program",
        ),
        "Program",
        "program",
        "Strategy (ID: 1, kind: portfolio)",
    ),
    "portfolio": (
        _detail(1, "Strategy", _type="Portfolio"),
        "Portfolio",
        "portfolio",
        "none (top-level portfolio)",
    ),
    "kind from the self link": (
        {
            **_detail(9, "Untyped"),
            "_type": "Workspace",
            "_links": {
                "self": {"href": "/api/v3/programs/9"},
                "parent": {"href": None},
            },
        },
        "Program",
        "program",
        "none (top-level program)",
    ),
}


@pytest.mark.parametrize(
    "project, heading, kind, parent", DETAILS.values(), ids=DETAILS
)
async def test_the_detail_gives_the_kind_and_the_parents(
    tool_text, project, heading, kind, parent
):
    """get_project gives the kind as its value, and the parent by name, ID
    and kind (a project's too), or as hidden or none."""
    fake = _Client(project=project)
    text = await tool_text("get_project", fake, project_id=project["id"])
    name = project["name"]
    assert text == (
        f"✅ {heading} #{project['id']}\n\n"
        f"**Name**: {name}\n"
        f"**Identifier**: {name.lower()}\n"
        f"**Kind**: {kind}\n"
        "**Active**: Yes\n"
        "**Public**: No\n"
        "**Project status**: not set\n"
        f"**Parent**: {parent}\n\n"
        "**Created**: 2026-10-01T08:00:00.431Z\n"
        "**Updated**: 2026-11-02T09:30:00.120Z\n"
    )


async def test_the_detail_gives_the_description_as_sent(tool_text):
    description = "Line one\n\n## Two"
    project = _detail(
        5, "Sub", description={"format": "markdown", "raw": description, "html": ""}
    )
    text = await tool_text("get_project", _Client(project=project), project_id=5)
    assert (
        f"**Parent**: none (top-level project)\n\n**Description**:\n{description}\n\n**Created**: "
        in text
    )


# A project created in a program (OpenProject 17+), with a description and
# a project status with its explanation (#484).
CREATED_IN_PROGRAM = _detail(
    121,
    "Website",
    parent=PROGRAM_PARENT,
    description={"format": "markdown", "raw": "Front end\n\n- login", "html": ""},
    statusExplanation={"format": "markdown", "raw": "Late **API**\n\n- v2", "html": ""},
    active=False,
)
CREATED_IN_PROGRAM["_links"]["status"] = {
    "href": "/api/v3/project_statuses/at_risk",
    "title": "At risk",
}
WRITTEN = (
    "**Kind**: project\n"
    "**Public**: No\n"
    "**Active**: No\n"
    "**Project status**: at_risk\n"
    "**Parent**: Launch (ID: 2, kind: program)\n\n"
    "**Description**:\nFront end\n\n- login\n\n"
    "**Status explanation**:\nLate **API**\n\n- v2\n\n"
    "**Created**: 2026-10-01T08:00:00.431Z\n"
    "**Updated**: 2026-11-02T09:30:00.120Z\n"
)


async def test_the_create_text_gives_the_created_project(tool_text):
    """The confirmation gives the project as get_project does: its kind,
    description, times and its parent by name, ID and kind, from the
    created project's own parent link (#277, Q27 (a))."""
    fake = _Client(project={**PARENT, "id": 2}, result=CREATED_IN_PROGRAM)
    text = await tool_text(
        "create_project", fake, name="Website", identifier="website", parent_id=2
    )
    assert text == (
        "✅ Project created successfully!\n\n"
        "**Name**: Website\n**ID**: #121\n**Identifier**: website\n" + WRITTEN
    )


async def test_the_update_text_gives_the_updated_project(tool_text):
    fake = _Client(result=CREATED_IN_PROGRAM)
    text = await tool_text("update_project", fake, project_id=121, parent_id=2)
    assert text == (
        "✅ Project #121 updated successfully!\n\n"
        "**Name**: Website\n**Identifier**: website\n" + WRITTEN
    )


async def test_a_write_names_a_hidden_parent_as_hidden(tool_text):
    answer = _detail(120, "Optics", parent=UNDISCLOSED_PARENT)
    text = await tool_text(
        "update_project", _Client(result=answer), project_id=120, name="Optics"
    )
    assert f"**Parent**: {HIDDEN}\n" in text


async def test_the_delete_text(tool_text):
    text = await tool_text("delete_project", _Client(), project_id=120)
    assert text == "✅ Project #120 deleted successfully"


def _without(project, *path):
    """``project`` without the key at ``path`` (a key of ``_links``, or a
    top-level one)."""
    copy = {**project, "_links": dict(project["_links"])}
    *parents, key = path
    del (copy["_links"] if parents else copy)[key]
    return copy


# Answers without something OpenProject 15-18 always send (#277, Q6 (a)):
# the ID, identifier and name, the active flag and the parent link (its href
# is null for a top-level project, but the link is there), and, for a project
# alone, the public flag and both timestamps.
UNREADABLE = {
    "no links": {"id": 4, "name": "P", "identifier": "p", "active": True},
    "no ID": _without(_detail(4, "P"), "id"),
    "no identifier": _without(_detail(4, "P"), "identifier"),
    "no name": _without(_detail(4, "P"), "name"),
    "no active flag": _without(_detail(4, "P"), "active"),
    "no parent link": _without(_detail(4, "P"), "_links", "parent"),
    "no public flag": _without(_detail(4, "P"), "public"),
    "no createdAt": _without(_detail(4, "P"), "createdAt"),
    "no updatedAt": _without(_detail(4, "P"), "updatedAt"),
    "a plain string description": _detail(4, "P", description="Plain text"),
}
# What a list item doesn't hold.
ONLY_ALONE = ("no public flag", "no createdAt", "no updatedAt")


@pytest.mark.parametrize("answer", UNREADABLE.values(), ids=UNREADABLE)
async def test_a_project_op_mcp_cant_read_is_an_internal_error(tool_text, answer):
    """An answer without what OpenProject always sends is op-mcp's to report,
    not a success built from placeholders ("N/A", "Unknown", "Inactive")
    (#277, Q6)."""
    with pytest.raises(ToolError, match=r"^Internal error: "):
        await tool_text("get_project", _Client(project=answer), project_id=4)
    if answer not in [UNREADABLE[name] for name in ONLY_ALONE]:
        with pytest.raises(ToolError, match=r"^Internal error: "):
            await tool_text("list_projects", _Client(projects=[answer]))


@pytest.mark.parametrize(
    "answer", [{"id": 8}, _without(CREATED, "createdAt")], ids=["ID only", "no time"]
)
async def test_an_unreadable_create_answer_says_the_project_was_created(
    tool_text, answer
):
    """OpenProject created the project but op-mcp can't read its answer: the
    error says so, so that a retry doesn't create it again (#277, Q6)."""
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "create_project", _Client(result=answer), name="Optics", identifier="optics"
        )
    message = str(caught.value)
    project_id = answer["id"]
    assert message.startswith(
        f'Internal error: OpenProject created the project "optics" as project '
        f"#{project_id}, but op-mcp couldn't read its answer ("
    ), message
    assert message.endswith(
        f"Check it with get_project (project_id={project_id}) before retrying."
    )


@pytest.mark.parametrize(
    "answer",
    [{"id": 120}, {"id": 120, "active": False}, _without(CREATED, "public")],
    ids=["ID only", "ID and active flag", "no public flag"],
)
async def test_an_unreadable_update_answer_says_the_change_was_made(tool_text, answer):
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "update_project", _Client(result=answer), project_id=120, name="X"
        )
    message = str(caught.value)
    assert message.startswith(
        "Internal error: OpenProject updated project #120, but op-mcp couldn't "
        "read its answer ("
    ), message
    assert message.endswith(
        "Check it with get_project (project_id=120) before retrying."
    )


async def test_a_list_publishes_each_project_with_its_parent(call_tool):
    fake = _Client(projects=PROJECT_LISTS["workspaces"][1:3])
    result = await call_tool("list_projects", {"show_hierarchy": True}, fake)
    data = result.structured_content
    assert data["items"] == [
        {
            "id": 2,
            "identifier": "launch",
            "name": "Launch",
            "kind": "program",
            "active": True,
            "parent": {"id": 1, "name": "Strategy"},
            "parent_kind": "portfolio",
            "description": None,
            "status_code": None,
            "status_explanation": None,
        },
        {
            "id": 3,
            "identifier": "website",
            "name": "Website",
            "kind": "project",
            "active": True,
            "parent": {"id": 2, "name": "Launch"},
            "parent_kind": "program",
            "description": None,
            "status_code": None,
            "status_explanation": None,
        },
    ]
    assert data["page"] == {
        "offset": 0,
        "count": 2,
        "total": 2,
        "total_exact": True,
        "next_offset": None,
        "truncated": False,
    }
    assert data["notices"] == []
    # The view the call asked for: a fact in both forms (#277 area 10,
    # decision 1).
    assert data["show_hierarchy"] is True
    flat = await call_tool("list_projects", {}, fake)
    assert flat.structured_content["show_hierarchy"] is False
    assert flat.structured_content["items"] == data["items"]


async def test_a_cut_list_says_so(call_tool):
    fake = _Client(projects=[_listed(1, "A")])
    fake.projects_total = 1500
    result = await call_tool("list_projects", {}, fake)
    page = result.structured_content["page"]
    assert (page["count"], page["total"], page["truncated"]) == (1, 1500, True)


@pytest.mark.parametrize(
    "parent, published",
    [
        ({"href": None}, (None, None)),
        (UNDISCLOSED_PARENT, ({"id": None, "name": None}, None)),
        (PROGRAM_PARENT, ({"id": 2, "name": "Launch"}, "program")),
        (
            {"href": "/api/v3/projects/489", "title": "Example Group"},
            ({"id": 489, "name": "Example Group"}, "project"),
        ),
    ],
    ids=["top-level", "hidden", "program", "project"],
)
async def test_a_project_publishes_its_parent_and_the_parents_kind(
    call_tool, parent, published
):
    fake = _Client(project=_detail(7, "Space", parent=parent))
    result = await call_tool("get_project", {"project_id": 7}, fake)
    data = result.structured_content
    assert (data["parent"], data["parent_kind"]) == published
    assert data["kind"] == "project"
    assert data["created_at"] == "2026-10-01T08:00:00.431000Z"
    assert data["description"] is None


async def test_writes_publish_the_project_and_a_delete_its_id(call_tool):
    created = await call_tool(
        "create_project",
        {"name": "Optics", "identifier": "optics", "parent_id": 98},
        _Client(result=CREATED_UNDER_98),
    )
    assert created.structured_content["parent"] == {"id": 98, "name": "CS Tasks"}
    assert created.structured_content["public"] is True
    updated = await call_tool(
        "update_project", {"project_id": 120, "name": "Optics"}, _Client(result=CREATED)
    )
    assert updated.structured_content["id"] == 120
    deleted = await call_tool("delete_project", {"project_id": 120}, _Client())
    assert deleted.structured_content == {"id": 120}


# --- the project status and its explanation (#484) -------------------------


@pytest.mark.parametrize(
    ("link", "code"),
    [
        ({"href": "/api/v3/project_statuses/at_risk", "title": "At risk"}, "at_risk"),
        # A server installed under a path, and a code OpenProject adds later.
        ({"href": "/op/api/v3/project_statuses/paused/"}, "paused"),
        ({"href": None}, None),  # no status set
        (None, None),  # left out: the API key may not see it
        ({"href": "/api/v3/statuses/1"}, None),  # not a project status
        ({"href": "/api/v3/project_statuses/"}, None),
        ({"href": "/api/v3/project_statuses/a/b"}, None),
    ],
    ids=["set", "under a path", "not set", "left out", "other", "empty", "nested"],
)
def test_the_status_code_is_read_from_the_href(link, code):
    project = _detail(7, "Optics")
    if link is not None:
        project["_links"]["status"] = link
    assert projects_mapping.project(project).status_code == code


async def test_a_list_gives_the_status_and_cuts_its_explanation(call_tool):
    """A list item gives the status code and the explanation on one line,
    cut at 100 characters with "..."; one without either leaves both out."""
    flagged = _project(1, "Flagged")
    flagged["_links"]["status"] = {
        "href": "/api/v3/project_statuses/off_track",
        "title": "Off track",
    }
    flagged["statusExplanation"] = {"raw": "Late\n\n" + "x" * 120}
    plain = _project(2, "Plain")
    plain["_links"]["status"] = {"href": None}
    plain["statusExplanation"] = {"raw": ""}
    result = await call_tool("list_projects", {}, _Client(projects=[flagged, plain]))
    text = result.content[0].text
    assert (
        "- **Flagged** (ID: 1, identifier: flagged, kind: project)\n"
        "  Active: Yes\n"
        "  Project status: off_track\n"
        f"  Status explanation: Late {'x' * 95}...\n\n"
        "- **Plain** (ID: 2, identifier: plain, kind: project)\n"
        "  Active: Yes\n\n"
    ) in text
    items = result.structured_content["items"]
    assert [(i["status_code"], i["status_explanation"]) for i in items] == [
        ("off_track", "Late\n\n" + "x" * 120),
        (None, None),
    ]
