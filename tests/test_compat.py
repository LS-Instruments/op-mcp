"""Version-difference handling in openproject_mcp/compat.py (issue #31). Network-free."""

import json

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal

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
            "_embedded": {"elements": [hal.time_entry(9, "PT1H")]},
        }


async def test_openproject_16_plus_uses_entity_filter():
    server = _Server(supports_entity=True)
    await compat.get_time_entries_for_work_package(server, 5, [])
    assert server.queries == [["entity_type", "entity_id"]]


async def test_openproject_15_falls_back_once_then_remembers():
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


async def test_a_query_both_filters_reject_raises_the_rejection():
    rejection = OpenProjectAPIError(422, "API Error 422: Filter is invalid.")
    server = _Server(supports_entity=True, fail_with=rejection)
    with pytest.raises(OpenProjectAPIError) as exc:
        await compat.get_time_entries_for_work_package(server, 5, [])
    assert exc.value is rejection
    assert len(server.queries) == 2  # both variants tried


async def test_list_time_entries_tool_works_on_old_servers(tool_text):
    server = _Server(supports_entity=False)
    result = await tool_text("list_time_entries", server, work_package_id=5)
    assert "#9" in result and "❌" not in result


# --- activities (#22) --------------------------------------------------------


class _ActivityClient:
    def __init__(self, activities):
        self.activities = activities
        self.calls = []

    async def get_time_entry_activities(self, work_package_id=None, project_id=None):
        self.calls.append((work_package_id, project_id))
        return self.activities


async def test_activities_listed_from_the_server(tool_text):
    fake = _ActivityClient(
        [
            {"id": 7, "name": "Development", "default": True},
            {"id": 9, "name": "Testing", "default": False},
        ]
    )
    result = await tool_text("list_time_entry_activities", fake, work_package_id=5)
    assert fake.calls == [(5, None)]
    assert "**Development** (ID: 7) (default)" in result
    assert "**Testing** (ID: 9)" in result


async def test_no_invented_ids_when_the_server_lists_none(tool_text):
    texts = []
    for kwargs, category in (({}, "Invalid input"), ({"project_id": 3}, "Unavailable")):
        with pytest.raises(ToolError, match=rf"^{category}: ") as caught:
            await tool_text("list_time_entry_activities", _ActivityClient([]), **kwargs)
        texts.append(str(caught.value))
    without_context, in_project = texts
    for text in texts:
        assert "Management" not in text and "(ID: 1)" not in text
    assert "work_package_id" in without_context
    assert without_context == (
        "Invalid input: Failed to list time entry activities: OpenProject lists "
        "time entry activities per project. Pass the work_package_id (or "
        "project_id) the time will be logged on."
    )


async def test_activity_argument_errors_are_worded_one_way():
    """Without a context and with a bad work package ID (direct, past the
    schema), list_time_entry_activities words its argument errors alike (#429)."""
    lead = "Invalid input: Failed to list time entry activities: "
    with pytest.raises(ToolError) as missing:
        await time_entries.list_time_entry_activities(client=_ActivityClient([]))
    with pytest.raises(ToolError) as bad_id:
        await time_entries.list_time_entry_activities(
            work_package_id="bogus", client=_ActivityClient([])
        )
    assert str(missing.value).startswith(lead + "OpenProject lists ")
    assert str(bad_id.value).startswith(lead + "pass a work package ID")


# --- meetings (#661) ----------------------------------------------------------


class _MeetingServer:
    """Answers GET /meetings like 17.6+ (``operators``: the time filter is an
    operator of its own) or like an older version (a value of "=")."""

    def __init__(self, operators, fail_with=None):
        self.operators, self.fail_with = operators, fail_with
        self.asked = []

    async def get_meetings(self, filters, sort_by, offset, page_size):
        given = [f["time"] for f in json.loads(filters or "[]") if "time" in f]
        self.asked.append([(f["operator"], f["values"]) for f in given])
        if self.fail_with:
            raise self.fail_with
        if given and (given[0]["operator"] == "=") is self.operators:
            raise OpenProjectAPIError(
                400,
                "API Error 400: Time Operator is not set to one of the allowed values.",
            )
        return {"total": 0, "_embedded": {"elements": []}}


async def test_the_meeting_time_filter_falls_back_once_then_remembers():
    server = _MeetingServer(operators=False)
    for timing in ("upcoming", "past", "all"):
        await compat.get_meetings(server, timing, [], "[]", 1, 20)
    assert server.asked == [
        [("upcoming", [])],  # rejected
        [("=", ["future"])],  # accepted, remembered
        [("=", ["past"])],
        [],  # every meeting: no time filter
    ]


async def test_the_meeting_time_filter_of_17_6():
    server = _MeetingServer(operators=True)
    await compat.get_meetings(server, "past", [], "[]", 1, 20)
    assert server.asked == [[("past", [])]]


@pytest.mark.parametrize("status, asked", [(400, 2), (403, 1), (500, 1)])
async def test_only_a_refused_meeting_filter_is_tried_again(status, asked):
    server = _MeetingServer(True, OpenProjectAPIError(status, "No."))
    with pytest.raises(OpenProjectAPIError, match="No."):
        await compat.get_meetings(server, "past", [], "[]", 1, 20)
    assert len(server.asked) == asked


@pytest.mark.parametrize(
    "root, name",
    [({"coreVersion": "17.5.1"}, "OpenProject 17.5.1"), ({}, "this OpenProject")],
)
async def test_a_notice_names_the_server(root, name):
    class Server:
        async def test_connection(self):
            return root

    assert name in await compat.server_name(Server())
