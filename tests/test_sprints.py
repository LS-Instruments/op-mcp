"""Sprint and backlog tools: status parsing, formatting, filters. Network-free.

Version gating of the sprint tools is covered in tests/test_version_detection.py.
"""

import json

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.tools import sprints
from openproject_mcp.tools.sprints import _format_sprint, _norm_status, _sprint_status


def _sprint(sid, name, status_title, start="2026-09-01", finish="2026-09-14"):
    return {
        "id": sid,
        "name": name,
        "startDate": start,
        "finishDate": finish,
        "_links": {
            "status": {"title": status_title},
            "definingWorkspace": {"title": "Demo Project"},
        },
    }


class _Client:
    """Fake client on a sprint-capable OpenProject, recording its queries."""

    def __init__(self, sprint_list=(), total=None):
        self.sprint_list = list(sprint_list)
        self.total = total
        self.sprint_queries = []
        self.wp_queries = []

    async def test_connection(self):
        return {"coreVersion": "17.9.8"}

    async def get_sprints(self, project_id=None, offset=0, page_size=25):
        self.sprint_queries.append(
            {"project_id": project_id, "offset": offset, "page_size": page_size}
        )
        total = len(self.sprint_list) if self.total is None else self.total
        return {"_embedded": {"elements": self.sprint_list}, "total": total}

    async def get_work_packages(
        self, project_id=None, filters=None, page_size=None, **kwargs
    ):
        self.wp_queries.append(
            {
                "project_id": project_id,
                "filters": json.loads(filters),
                "page_size": page_size,
            }
        )
        return {"_embedded": {"elements": []}, "total": 0}


@pytest.fixture
def use_client(monkeypatch):
    def install(**kwargs):
        client = _Client(**kwargs)
        monkeypatch.setattr(sprints, "get_client", lambda: client)
        return client

    return install


@pytest.mark.parametrize(
    "label,expected",
    [
        ("In planning", "in_planning"),
        ("Active", "active"),
        ("in-planning", "in_planning"),
        ("", ""),
        (None, ""),
    ],
)
def test_norm_status(label, expected):
    assert _norm_status(label) == expected


@pytest.mark.parametrize(
    "sprint,expected",
    [
        (_sprint(1, "S", "Active"), "active"),
        (_sprint(1, "S", "In planning"), "in_planning"),
        ({"status": "completed"}, "completed"),
        ({}, "unknown"),
    ],
)
def test_sprint_status(sprint, expected):
    assert _sprint_status(sprint) == expected


def test_format_sprint():
    assert _format_sprint(_sprint(7, "Sprint 7", "active")) == (
        "🟢 **Sprint 7** (ID: 7)\n"
        "  Status: active\n"
        "  Project: Demo Project\n"
        "  Dates: 2026-09-01 → 2026-09-14\n"
    )


def test_format_sprint_without_project_or_dates():
    assert (
        _format_sprint({"id": 3, "name": "Bare"})
        == "❓ **Bare** (ID: 3)\n  Status: unknown\n"
    )


async def test_list_sprints_filters_status_client_side(use_client):
    client = use_client(
        sprint_list=[
            _sprint(1, "Planning one", "in_planning"),
            _sprint(2, "Active one", "active"),
        ]
    )
    result = await sprints.list_sprints.fn(project_id=5, status="active")
    assert "Active one" in result
    assert "Planning one" not in result
    assert "(1 shown)" in result
    assert client.sprint_queries == [
        {"project_id": 5, "offset": 1, "page_size": 25}
    ]  # page 1


async def test_list_sprints_no_match(use_client):
    use_client(sprint_list=[_sprint(1, "Planning one", "in_planning")])
    result = await sprints.list_sprints.fn(project_id=5, status="completed")
    assert result == "No sprints found for project #5 with status 'completed'."


async def test_list_sprints_pagination_hint(use_client):
    client = use_client(
        sprint_list=[_sprint(i, f"S{i}", "active") for i in range(1, 3)], total=5
    )
    result = await sprints.list_sprints.fn(offset=2, page_size=2)
    assert "Showing 3-4 of 5 total" in result
    assert "`offset=4` to see the next page" in result
    # item offset 2 with page_size 2 is OpenProject page 2
    assert client.sprint_queries == [{"project_id": None, "offset": 2, "page_size": 2}]


@pytest.mark.parametrize(
    "kwargs,message",
    [
        ({"status": "bogus"}, "Invalid status 'bogus'"),
        ({"page_size": 0}, "page_size must be between 1 and 100"),
        ({"page_size": 101}, "page_size must be between 1 and 100"),
    ],
)
async def test_list_sprints_rejects_bad_arguments(use_client, kwargs, message):
    client = use_client()
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await sprints.list_sprints.fn(**kwargs)
    assert message in str(caught.value)
    assert client.sprint_queries == []


@pytest.mark.parametrize("active_only,status_op", [(False, "*"), (True, "o")])
async def test_sprint_work_packages_filter(use_client, active_only, status_op):
    client = use_client()
    result = await sprints.list_sprint_work_packages.fn(
        sprint_id=12, project_id=5, active_only=active_only
    )
    assert result == "No work packages found in sprint #12."
    assert client.wp_queries == [
        {
            "project_id": 5,
            "filters": [
                {"sprint": {"operator": "=", "values": ["12"]}},
                {"status": {"operator": status_op, "values": []}},
            ],
            "page_size": 50,
        }
    ]


async def test_backlog_filter(use_client):
    client = use_client()
    result = await sprints.list_backlog_work_packages.fn(
        project_id=5, type_ids="1, 2,", priority_ids="3"
    )
    assert result == "Product backlog for project #5 is empty."
    assert client.wp_queries == [
        {
            "project_id": 5,
            "filters": [
                {"sprint": {"operator": "!*", "values": []}},
                {"status": {"operator": "o", "values": []}},
                {"type": {"operator": "=", "values": ["1", "2"]}},
                {"priority": {"operator": "=", "values": ["3"]}},
            ],
            "page_size": 50,
        }
    ]
