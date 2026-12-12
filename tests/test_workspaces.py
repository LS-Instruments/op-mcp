"""Workspaces on OpenProject 17+ (#270). Network-free.

17.0 added /api/v3/workspaces/{id}/... for the project-scoped endpoints and
deprecated the /projects/{id}/... ones; 15-16 have only the latter.
compat.project_scope reads the API spec once per client and picks the prefix;
the tools pass it to the gateways. On 17+ /projects also lists portfolios and
programs, which the project tools report as such.
"""

import re
from urllib.parse import urlsplit

import pytest
from aioresponses import aioresponses

from openproject_mcp import compat
from openproject_mcp.client import OpenProjectAPIError, OpenProjectClient
from openproject_mcp.mapping.projects import workspace_kind, workspace_kind_of_href
from openproject_mcp.utils import compat_docs as cd

NESTED = ("work_packages", "work_packages/form", "types", "versions", "categories")


# --- the recorded specs: what the probe relies on -----------------------------


@pytest.mark.parametrize("major", sorted(cd.recorded_specs()))
def test_the_workspace_endpoints_come_together_from_17(major):
    """One probe stands for all four: every recorded spec lists all of them or
    none, from 17 on; the /projects ones stay on every supported major."""
    _, paths = cd.recorded_specs()[major]
    workspaces = {f"/workspaces/{{id}}/{rest}" in paths for rest in NESTED}
    assert workspaces == {major >= 17}
    assert ("/workspaces/{id}/work_packages" in paths) is (major >= 17)
    assert all(f"/projects/{{id}}/{rest}" in paths for rest in NESTED)
    # The path compat probes for, exactly as the spec lists it.
    probe = compat.WORKSPACES_ENDPOINT.removeprefix("/api/v3")
    assert (probe in paths) is (major >= 17)


# --- compat.project_scope -----------------------------------------------------


class _SpecClient:
    """Answers the spec with these paths, or raises ``error``; counts the calls."""

    def __init__(self, paths=(), error=None):
        self.paths = paths
        self.error = error
        self.spec_calls = 0
        self.calls = []

    async def get_api_spec(self):
        self.spec_calls += 1
        if self.error:
            raise self.error
        return {"paths": {p: {} for p in self.paths}}


WITH_WORKSPACES = (compat.WORKSPACES_ENDPOINT, "/api/v3/sprints")


async def test_17_plus_uses_workspaces_and_reads_the_spec_once():
    client = _SpecClient(WITH_WORKSPACES)
    assert await compat.project_scope(client) == "workspaces"
    assert await compat.project_scope(client) == "workspaces"
    assert client.spec_calls == 1


async def test_15_and_16_use_projects():
    client = _SpecClient(["/api/v3/projects/{id}/work_packages"])
    assert await compat.project_scope(client) == "projects"


@pytest.mark.parametrize("status", [403, 404])
async def test_a_spec_the_key_cant_read_means_projects(status):
    """17 and 18 still answer under /projects, so it is the safe choice."""
    client = _SpecClient(error=OpenProjectAPIError(status, "no"))
    assert await compat.project_scope(client) == "projects"
    assert await compat.project_scope(client) == "projects"
    assert client.spec_calls == 1  # a denial is remembered


async def test_a_transient_failure_is_retried_later():
    client = _SpecClient(WITH_WORKSPACES, error=OpenProjectAPIError(503, "busy"))
    assert await compat.project_scope(client) == "projects"
    client.error = None
    assert await compat.project_scope(client) == "workspaces"


# --- the gateways: the paths sent ----------------------------------------------

BASE = "https://op.test"
API = f"{BASE}/api/v3"


@pytest.fixture
async def client():
    async with OpenProjectClient(f"{BASE}/", "secret-key") as c:
        yield c


@pytest.fixture
def http():
    with aioresponses() as mocked:
        yield mocked


def _paths(http):
    return [
        (method, urlsplit(str(url)).path)
        for (method, url), calls in http.requests.items()
        for _ in calls
    ]


@pytest.mark.parametrize("scope", ["projects", "workspaces"])
async def test_each_gateway_method_uses_the_scope(client, http, scope):
    http.get(re.compile(rf"{API}/{scope}/5/work_packages.*"), payload={})
    http.post(f"{API}/{scope}/my%20project/work_packages/form", payload={})
    http.get(f"{API}/{scope}/5/types", payload={})
    http.get(f"{API}/{scope}/5/versions", payload={})
    http.get(f"{API}/{scope}/5/categories", payload={})
    await client.get_work_packages(project_id=5, page_size=3, scope=scope)
    await client.get_create_form("my project", {}, scope=scope)
    await client.get_types(5, scope=scope)
    await client.get_versions(5, scope=scope)
    await client.get_categories(5, scope=scope)
    assert _paths(http) == [
        ("GET", f"/api/v3/{scope}/5/work_packages"),
        ("POST", f"/api/v3/{scope}/my%20project/work_packages/form"),
        ("GET", f"/api/v3/{scope}/5/types"),
        ("GET", f"/api/v3/{scope}/5/versions"),
        ("GET", f"/api/v3/{scope}/5/categories"),
    ]


async def test_without_a_project_the_scope_changes_nothing(client, http):
    http.get(re.compile(rf"{API}/work_packages.*"), payload={})
    http.get(f"{API}/types", payload={})
    http.get(f"{API}/versions", payload={})
    await client.get_work_packages(scope="workspaces")
    await client.get_types(scope="workspaces")
    await client.get_versions(scope="workspaces")
    assert [p for _, p in _paths(http)] == [
        "/api/v3/work_packages",
        "/api/v3/types",
        "/api/v3/versions",
    ]


# --- the tools pass the scope ---------------------------------------------------


class _ToolClient(_SpecClient):
    EMPTY = {"total": 0, "_embedded": {"elements": []}}

    async def test_connection(self):
        return {}  # no coreVersion: not an admin key

    async def get_work_packages(self, **kwargs):
        self.calls.append(("work_packages", kwargs.get("project_id"), kwargs["scope"]))
        return self.EMPTY

    async def get_types(self, project_id=None, scope="projects"):
        self.calls.append(("types", project_id, scope))
        return self.EMPTY

    async def get_versions(self, project_id=None, scope="projects"):
        self.calls.append(("versions", project_id, scope))
        return self.EMPTY

    async def get_categories(self, project_id, scope="projects"):
        self.calls.append(("categories", project_id, scope))
        return self.EMPTY

    async def get_create_form(self, project_id, changes=None, scope="projects"):
        self.calls.append(("form", project_id, scope))
        return {"_embedded": {"schema": {}, "payload": {}}}


# Each tool with a project_id, its arguments, and the request it makes.
TOOL_CALLS = [
    ("list_work_packages", {"project_id": 5}, "work_packages"),
    ("search_work_packages", {"query": "x", "project_id": 5}, "work_packages"),
    ("list_types", {"project_id": 5}, "types"),
    ("list_versions", {"project_id": 5}, "versions"),
    ("list_categories", {"project_id": 5}, "categories"),
    ("get_work_package_allowed_values", {"project_id": 5}, "form"),
    ("list_backlog_work_packages", {"project_id": 5}, "work_packages"),
    (
        "list_sprint_work_packages",
        {"sprint_id": 1, "project_id": 5},
        "work_packages",
    ),
]


@pytest.mark.parametrize("tool, arguments, kind", TOOL_CALLS)
@pytest.mark.parametrize(
    "paths, scope",
    [(WITH_WORKSPACES, "workspaces"), (["/api/v3/sprints"], "projects")],
)
async def test_the_tools_ask_compat_for_the_scope(
    tool_text, tool, arguments, kind, paths, scope
):
    fake = _ToolClient(paths)
    await tool_text(tool, fake, **arguments)
    assert fake.calls == [(kind, 5, scope)]


async def test_no_project_reads_no_spec(tool_text):
    fake = _ToolClient(WITH_WORKSPACES)
    await tool_text("list_work_packages", fake)
    await tool_text("list_types", fake)
    assert fake.spec_calls == 0
    assert fake.calls == [
        ("work_packages", None, "projects"),
        ("types", None, "projects"),
    ]


# --- the compatibility page -------------------------------------------------------


def test_a_tool_needs_the_workspace_endpoint_or_the_one_it_replaces():
    old = {"/projects/{id}/types"}
    new = old | {"/workspaces/{id}/types"}
    assert cd.available("/workspaces/{}/types", old, 15)
    assert cd.available("/workspaces/{}/types", new, 17)
    assert not cd.available("/workspaces/{}/types", set(), 17)
    assert not cd.offered("/workspaces/{}/types", old, 15)


def test_the_page_shows_each_pair_once_with_the_version():
    specs = cd.recorded_specs()
    text = cd._api_paths(
        ["/projects/{}/types", "/types", "/workspaces/{}/types"], specs
    )
    assert text == (
        "`/api/v3/types`, `/api/v3/workspaces/{id}/types` "
        "(17+; before: `/api/v3/projects/{id}/types`)"
    )
    assert set(cd.ALTERNATIVES) == {f"/workspaces/{{}}/{rest}" for rest in NESTED}


# --- portfolios and programs ----------------------------------------------------


def _workspace(kind, pid=7, name="Space", parent_href=None, typed=True):
    project = {
        "id": pid,
        "name": name,
        "identifier": f"space-{pid}",
        "active": True,
        "public": False,
        "createdAt": "2026-10-01T08:00:00.431Z",
        "updatedAt": "2026-11-02T09:30:00.120Z",
        "_links": {
            "self": {"href": f"/api/v3/{kind}s/{pid}"},
            "parent": {"href": parent_href, "title": "Parent" if parent_href else None},
        },
    }
    if typed:
        project["_type"] = kind.capitalize()
    return project


@pytest.mark.parametrize("kind", ["project", "program", "portfolio"])
@pytest.mark.parametrize("typed", [True, False])
def test_the_kind_comes_from_the_type_or_the_self_link(kind, typed):
    assert workspace_kind(_workspace(kind, typed=typed)) == kind


def test_before_17_everything_is_a_project():
    assert workspace_kind({"id": 1}) == "project"
    assert workspace_kind_of_href(None) == "project"
    assert workspace_kind_of_href("/api/v3/projects/3") == "project"
    # Only the API path counts, not a server installed under /programs.
    assert workspace_kind_of_href("/programs/api/v3/projects/3") == "project"


async def test_list_projects_marks_portfolios_and_programs(tool_text):
    class _Projects:
        async def get_all_projects(self, filters=None):
            elements = [
                _workspace("portfolio", 1, "Strategy"),
                _workspace("program", 2, "Launch", "/api/v3/portfolios/1"),
                _workspace("project", 3, "Website", "/api/v3/programs/2"),
                _workspace("project", 4, "Orphan", "/api/v3/portfolios/99"),
            ]
            return {"total": 4, "_embedded": {"elements": elements}}

    fake = _Projects()
    flat = await tool_text("list_projects", fake)
    assert "- **Strategy** (ID: 1, identifier: space-1, kind: portfolio)\n" in flat
    assert "- **Launch** (ID: 2, identifier: space-2, kind: program)\n" in flat
    assert "- **Website** (ID: 3, identifier: space-3, kind: project)\n" in flat

    tree = await tool_text("list_projects", fake, show_hierarchy=True)
    assert "  - **Launch** (ID: 2, identifier: space-2, kind: program)" in tree
    assert "    - **Website** (ID: 3, identifier: space-3, kind: project)" in tree
    assert "  Parent: Parent (ID: 99, kind: portfolio) (not in this list)\n" in tree


@pytest.mark.parametrize(
    "workspace, heading, parent",
    [
        (_workspace("portfolio"), "✅ Portfolio #7", "none (top-level portfolio)"),
        (
            _workspace("program", parent_href="/api/v3/portfolios/1"),
            "✅ Program #7",
            "Parent (ID: 1, kind: portfolio)",
        ),
        (
            _workspace("project", parent_href="/api/v3/programs/2"),
            "✅ Project #7",
            "Parent (ID: 2, kind: program)",
        ),
        (
            _workspace("project", parent_href="/api/v3/projects/2"),
            "✅ Project #7",
            "Parent (ID: 2, kind: project)",
        ),
    ],
)
async def test_get_project_says_what_it_is_and_what_its_parent_is(
    tool_text, workspace, heading, parent
):
    class _One:
        async def get_project(self, project_id):
            return workspace

    text = await tool_text("get_project", _One(), project_id=7)
    assert text.startswith(heading + "\n\n"), text
    kind = heading.split()[1].lower()
    assert f"**Kind**: {kind}\n" in text, text
    assert f"**Parent**: {parent}\n" in text, text
