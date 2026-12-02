"""Version-difference handling in openproject_mcp/compat.py (issue #31). Network-free."""

import json

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp import compat
from openproject_mcp.client import OpenProjectAPIError
from openproject_mcp.tools import time_entries


class _Server:
    """Fake client answering time-entry queries like a given OpenProject version."""

    def __init__(self, supports_entity: bool, fail_with=None):
        self.supports_entity = supports_entity
        self.fail_with = fail_with
        self.queries = []

    async def get_time_entries(self, filters=None):
        parsed = json.loads(filters) if filters else []
        names = [next(iter(f)) for f in parsed]
        self.queries.append(names)
        if self.fail_with:
            raise self.fail_with
        if "entity_type" in names and not self.supports_entity:
            raise OpenProjectAPIError(
                422, "API Error 422: Entity filter does not exist."
            )
        if "work_package" in names and self.supports_entity:
            raise OpenProjectAPIError(
                400, "API Error 400: Work package filter does not exist."
            )
        return {
            "total": 1,
            "_embedded": {"elements": [{"id": 9, "hours": "PT1H", "_embedded": {}}]},
        }


async def test_openproject_16_plus_uses_entity_filter():
    server = _Server(supports_entity=True)
    await compat.get_time_entries_for_work_package(server, 5, [])
    assert server.queries == [["entity_type", "entity_id"]]


async def test_openproject_14_15_falls_back_once_then_remembers():
    server = _Server(supports_entity=False)
    await compat.get_time_entries_for_work_package(server, 5, [{"user_id": {}}])
    await compat.get_time_entries_for_work_package(server, 6, [])
    assert server.queries == [
        ["entity_type", "entity_id", "user_id"],  # rejected
        ["work_package", "user_id"],  # accepted, remembered
        ["work_package"],  # next call goes straight there
    ]


async def test_non_validation_errors_are_not_retried():
    server = _Server(
        supports_entity=True, fail_with=OpenProjectAPIError(401, "API Error 401")
    )
    with pytest.raises(OpenProjectAPIError) as exc:
        await compat.get_time_entries_for_work_package(server, 5, [])
    assert exc.value.status == 401
    assert len(server.queries) == 1


async def test_list_time_entries_tool_works_on_old_servers(monkeypatch):
    server = _Server(supports_entity=False)
    monkeypatch.setattr(time_entries, "get_client", lambda: server)
    result = await time_entries.list_time_entries.fn(work_package_id=5)
    assert "#9" in result and "❌" not in result


# --- activities (#22) --------------------------------------------------------


class _ActivityClient:
    def __init__(self, activities):
        self.activities = activities
        self.calls = []

    async def get_time_entry_activities(self, work_package_id=None, project_id=None):
        self.calls.append((work_package_id, project_id))
        return self.activities


async def test_activities_listed_from_the_server(monkeypatch):
    fake = _ActivityClient(
        [
            {"id": 7, "name": "Development", "default": True},
            {"id": 9, "name": "Testing"},
        ]
    )
    monkeypatch.setattr(time_entries, "get_client", lambda: fake)
    result = await time_entries.list_time_entry_activities.fn(work_package_id=5)
    assert fake.calls == [(5, None)]
    assert "**Development** (ID: 7) (default)" in result
    assert "**Testing** (ID: 9)" in result


async def test_no_invented_ids_when_the_server_lists_none(monkeypatch):
    monkeypatch.setattr(time_entries, "get_client", lambda: _ActivityClient([]))
    texts = []
    for kwargs, category in (({}, "Invalid input"), ({"project_id": 3}, "Unavailable")):
        with pytest.raises(ToolError, match=rf"^{category}: ") as caught:
            await time_entries.list_time_entry_activities.fn(**kwargs)
        texts.append(str(caught.value))
    without_context, in_project = texts
    for text in texts:
        assert "Management" not in text and "(ID: 1)" not in text
    assert "work_package_id" in without_context
