"""Unit coverage for list_projects / get_project (issue #17). Network-free.

list_projects used to return only OpenProject's first page (20 projects) and
report it as the full list. These tests pin the pagination, the honest total,
the identifier in the output, the name filter and the hierarchy view.
"""

import json
from urllib.parse import parse_qs, urlparse

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.client import OpenProjectClient


def _project(pid, name, identifier, parent=None, active=True):
    links = {"parent": {"href": f"/api/v3/projects/{parent}" if parent else None}}
    return {
        "id": pid,
        "name": name,
        "identifier": identifier,
        "active": active,
        "_links": links,
    }


# --- client.get_all_projects -------------------------------------------------


class _PagedClient(OpenProjectClient):
    """OpenProjectClient whose HTTP layer serves a fixed project list in pages."""

    def __init__(self, projects, server_page_cap=None, ignore_offset=False):
        super().__init__("https://op.test", "key")
        self.projects = projects
        self.server_page_cap = server_page_cap
        self.ignore_offset = ignore_offset
        self.endpoints = []

    async def _request(self, method, endpoint, data=None):
        self.endpoints.append(endpoint)
        query = parse_qs(urlparse(endpoint).query)
        page = 1 if self.ignore_offset else int(query.get("offset", ["1"])[0])
        size = int(query.get("pageSize", ["20"])[0])
        if self.server_page_cap:
            size = min(size, self.server_page_cap)
        start = (page - 1) * size
        batch = self.projects[start : start + size]
        return {
            "total": len(self.projects),
            "count": len(batch),
            "pageSize": size,
            "offset": page,
            "_embedded": {"elements": batch},
        }


PROJECTS_250 = [_project(i, f"P{i}", f"p{i}") for i in range(1, 251)]


async def test_get_all_projects_follows_page_numbers():
    client = _PagedClient(PROJECTS_250)

    result = await client.get_all_projects()

    assert result["total"] == 250
    assert result["count"] == 250
    assert [p["id"] for p in result["_embedded"]["elements"]] == list(range(1, 251))
    # OpenProject's offset is a 1-based page number, not an item offset.
    offsets = [parse_qs(urlparse(e).query)["offset"][0] for e in client.endpoints]
    assert offsets == ["1", "2", "3"]


async def test_get_all_projects_handles_server_side_page_cap():
    client = _PagedClient(PROJECTS_250, server_page_cap=20)

    result = await client.get_all_projects()

    assert result["count"] == 250
    assert len(client.endpoints) == 13


async def test_get_all_projects_respects_max_items():
    client = _PagedClient(PROJECTS_250)

    result = await client.get_all_projects(max_items=120)

    assert result["count"] == 120
    assert result["total"] == 250


async def test_get_all_projects_stops_if_server_ignores_offset():
    client = _PagedClient(PROJECTS_250, ignore_offset=True)

    result = await client.get_all_projects()

    assert result["count"] == 100  # one page, then no new IDs -> stop
    assert len(client.endpoints) == 2


async def test_get_project_accepts_identifier():
    client = _PagedClient([])
    await client.get_project("tasks")
    await client.get_project(98)
    assert client.endpoints == ["/projects/tasks", "/projects/98"]


# --- list_projects / get_project tools ---------------------------------------


class _FakeClient:
    def __init__(self, projects, total=None):
        self.projects = projects
        self.total = len(projects) if total is None else total
        self.filters = []
        self.get_project_args = []

    async def get_all_projects(self, filters=None):
        self.filters.append(json.loads(filters) if filters else None)
        return {
            "_embedded": {"elements": self.projects},
            "total": self.total,
            "count": len(self.projects),
        }

    async def get_project(self, project_id):
        self.get_project_args.append(project_id)
        return {
            **_project(98, "CS Tasks", "tasks"),
            "public": False,
            "createdAt": "2026-10-01T08:00:00.431Z",
            "updatedAt": "2026-11-02T09:30:00.120Z",
        }


async def test_list_projects_shows_identifier_and_complete_count(tool_text):
    fake = _FakeClient(
        [_project(450, "Tasks", "tasks-2"), _project(98, "CS Tasks", "tasks")]
    )

    result = await tool_text("list_projects", fake)

    assert result.startswith("✅ Found 2 projects:")
    assert "**Tasks** (ID: 450, identifier: tasks-2, kind: project)" in result
    assert "**CS Tasks** (ID: 98, identifier: tasks, kind: project)" in result
    assert result.endswith("Showing 1-2 of 2 projects total: the whole list\n")


async def test_list_projects_warns_when_truncated(tool_text):
    fake = _FakeClient([_project(1, "A", "a")], total=1500)

    result = await tool_text("list_projects", fake)

    assert "Showing 1 of 1500 projects: the list was cut at the safety limit" in result
    assert result.endswith("Showing 1-1 of 1500 projects total\n")
    assert "the whole list" not in result


async def test_list_projects_name_filter(tool_text):
    fake = _FakeClient([])

    await tool_text("list_projects", fake, name_contains="  tasks ")
    await tool_text("list_projects", fake, active_only=False)

    assert fake.filters[0] == [
        {"active": {"operator": "=", "values": ["t"]}},
        {"name_and_identifier": {"operator": "~", "values": ["tasks"]}},
    ]
    assert fake.filters[1] is None


async def test_hierarchy_shows_every_project_once(tool_text):
    projects = [
        _project(1, "Root", "root"),
        _project(2, "Child", "child", parent=1),
        _project(3, "Grandchild", "grandchild", parent=2),
        # Parents 77 and 88 are not in the result set (e.g. inactive/filtered).
        _project(4, "Orphan A", "orphan-a", parent=77),
        _project(5, "Orphan B", "orphan-b", parent=88),
        _project(6, "Orphan child", "orphan-child", parent=5),
    ]
    fake = _FakeClient(projects)

    result = await tool_text("list_projects", fake, show_hierarchy=True)

    assert "Found 6 projects in hierarchical view" in result
    for p in projects:
        assert result.count(f"(ID: {p['id']}, identifier:") == 1, p["name"]
    assert "  - **Child**" in result
    assert "    - **Grandchild**" in result
    assert "Parent: Unknown (ID: 77, kind: project) (not in this list)" in result
    assert "  - **Orphan child**" in result


@pytest.mark.parametrize(
    "projects",
    [
        # Two pages read either side of two moves: A under B, B under A.
        [
            _project(1, "A", "a", parent=2),
            _project(2, "B", "b", parent=1),
            _project(3, "C", "c"),
            _project(4, "Under A", "under-a", parent=1),
        ],
        [_project(1, "A", "a", parent=1), _project(3, "C", "c")],
    ],
    ids=["two-project cycle", "own parent"],
)
async def test_hierarchy_shows_a_parent_cycle(tool_text, projects):
    """A project no root reaches, on a cycle of parent links, is printed at
    the top level, once, and its parent, which is listed, isn't marked as
    not in the list: the text holds every project the heading counts."""
    fake = _FakeClient(projects)

    result = await tool_text("list_projects", fake, show_hierarchy=True)

    assert f"Found {len(projects)} projects in hierarchical view" in result
    for p in projects:
        assert result.count(f"(ID: {p['id']}, identifier:") == 1, p["name"]
    assert "(not in this list)" not in result
    assert "\n- **A** (ID: 1," in result
    if len(projects) == 4:
        assert "\n  - **B** (ID: 2," in result
        assert "\n  - **Under A** (ID: 4," in result


async def test_get_project_tool_accepts_identifier_and_numeric_string(tool_text):
    fake = _FakeClient([])

    by_identifier = await tool_text("get_project", fake, project_id="tasks")
    await tool_text("get_project", fake, project_id="98")
    await tool_text("get_project", fake, project_id=98)
    with pytest.raises(ToolError, match=r"^Invalid input: "):
        await tool_text("get_project", fake, project_id="../users")

    assert "CS Tasks" in by_identifier
    assert fake.get_project_args == ["tasks", 98, 98]
