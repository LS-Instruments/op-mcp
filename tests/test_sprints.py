"""Sprint and backlog tools: status parsing, text, filters. Network-free.

The tools are called over MCP (``tool_text``), with a fake OpenProject client.
Version gating of the sprint tools is covered in tests/test_version_detection.py.
"""

import json
from pathlib import Path
from typing import get_args

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.arguments import InvalidArgument
from openproject_mcp.mapping.sprints import sprint_item, status_of
from openproject_mcp.presentation.sprints import sprint_lines
from openproject_mcp.server import mcp
from openproject_mcp.services import sprints as sprint_queries
from openproject_mcp.tools import sprints


def _format_sprint(sprint):
    """A sprint's lines, as list_sprints and get_sprint print them."""
    return sprint_lines(sprint_item(sprint))


_STATUS_URN = "urn:openproject-org:api:v3:sprints:status:"
_ENGLISH = {"in_planning": "In planning", "active": "Active", "completed": "Completed"}
# OpenProject's German titles (modules/backlogs/config/locales/crowdin/de.yml).
_GERMAN = {"in_planning": "In Planung", "active": "Aktiv", "completed": "Abgeschlossen"}


def _sprint(sid, name, status, title=None, start="2026-09-01", finish="2026-09-14"):
    """A sprint as OpenProject 17.3+ sends it: the status is the href's URN,
    and the title is in the API user's language (English unless given)."""
    return {
        "id": sid,
        "name": name,
        "startDate": start,
        "finishDate": finish,
        "createdAt": "2026-08-01T09:00:00.000Z",
        "updatedAt": "2026-08-01T09:00:00.000Z",
        "_links": {
            "status": {
                "href": _STATUS_URN + status,
                "title": _ENGLISH[status] if title is None else title,
            },
            "definingWorkspace": {
                "href": "/api/v3/projects/3",
                "title": "Demo Project",
            },
        },
    }


class _Client:
    """Fake client on a sprint-capable OpenProject, recording its queries."""

    def __init__(self, sprint_list=(), total=None, paged=False):
        self.sprint_list = list(sprint_list)
        self.total = total
        self.paged = paged  # serve real pages (offset = 1-based page number)
        self.sprint_queries = []
        self.wp_queries = []

    async def test_connection(self):
        return {"coreVersion": "17.9.8"}

    async def get_sprints(self, project_id=None, offset=0, page_size=25):
        self.sprint_queries.append(
            {"project_id": project_id, "offset": offset, "page_size": page_size}
        )
        total = len(self.sprint_list) if self.total is None else self.total
        elements = self.sprint_list
        if self.paged:
            start = (offset - 1) * page_size
            elements = elements[start : start + page_size]
        return {"_embedded": {"elements": elements}, "total": total}

    async def get_statuses(self):
        return hal.statuses_collection()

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
def test_normalize_status(label, expected):
    assert sprint_queries.normalize_status(label) == expected


def test_schema_statuses_are_the_checked_ones():
    """The schema's Literal and the statuses status_value accepts are one list."""
    assert get_args(sprints.SprintStatus) == sprint_queries.STATUSES


@pytest.mark.parametrize(
    "label,expected",
    [("In planning", "in_planning"), ("ACTIVE", "active"), ("completed", "completed")],
)
def test_status_value(label, expected):
    assert sprint_queries.status_value(label) == expected


@pytest.mark.parametrize("label", ["bogus", "", "  "])
def test_status_value_refuses_other_values(label):
    with pytest.raises(InvalidArgument) as caught:
        sprint_queries.status_value(label)
    assert str(caught.value) == (
        f"Invalid status '{label}'. Must be one of: active, completed, in_planning"
    )


@pytest.mark.parametrize(
    "sprint,expected",
    [
        (_sprint(1, "S", "active"), "active"),
        (_sprint(1, "S", "in_planning"), "in_planning"),
        (_sprint(1, "S", "completed"), "completed"),
        # The title is translated; the URN isn't (#351).
        (_sprint(1, "S", "in_planning", _GERMAN["in_planning"]), "in_planning"),
        (_sprint(1, "S", "active", _GERMAN["active"]), "active"),
        (_sprint(1, "S", "completed", _GERMAN["completed"]), "completed"),
        (_sprint(1, "S", "active", "Actif"), "active"),
        # A value OpenProject adds later is kept as sent.
        ({"_links": {"status": {"href": _STATUS_URN + "on_hold"}}}, "on_hold"),
        # No usable href: none, never the translated title (the mapping then
        # refuses the sprint: tests/test_sprint_results.py).
        ({"_links": {"status": {"title": "Active"}}}, None),
        ({"_links": {"status": {"href": None, "title": "Active"}}}, None),
        ({"_links": {"status": {"href": _STATUS_URN}}}, None),
        ({"_links": {"status": {"href": "/api/v3/statuses/1"}}}, None),
        ({"_links": {"status": None}}, None),
        ({"_links": None}, None),
        ({"status": "completed"}, None),  # no representer sends this
        ({}, None),
    ],
)
def test_sprint_status(sprint, expected):
    assert status_of(sprint) == expected


def test_format_sprint():
    assert _format_sprint(_sprint(7, "Sprint 7", "active")) == (
        "🟢 **Sprint 7** (ID: 7)\n"
        "  Status: active\n"
        "  Project: Demo Project (ID: 3)\n"
        "  Dates: 2026-09-01 → 2026-09-14\n"
    )


def test_format_sprint_in_german():
    """A German API user gets the same status line as an English one (#351)."""
    sprint = _sprint(7, "Sprint 7", "active", _GERMAN["active"])
    assert _format_sprint(sprint).splitlines()[:2] == [
        "🟢 **Sprint 7** (ID: 7)",
        "  Status: active",
    ]


async def test_list_sprints_filters_status_client_side(tool_text):
    client = _Client(
        sprint_list=[
            _sprint(1, "Planning one", "in_planning"),
            _sprint(2, "Active one", "active"),
        ]
    )
    result = await tool_text("list_sprints", client, project_id=5, status="active")
    assert "Active one" in result
    assert "Planning one" not in result
    assert "(1 shown)" in result
    # every sprint is read (100 per page), then filtered
    assert client.sprint_queries == [{"project_id": 5, "offset": 1, "page_size": 100}]


@pytest.mark.parametrize("status", ["in_planning", "active", "completed"])
async def test_list_sprints_filters_by_status_in_german(tool_text, status):
    """The filter matched the translated title, so it found nothing in German."""
    client = _Client(
        sprint_list=[
            _sprint(i, f"S{i}", value, _GERMAN[value])
            for i, value in enumerate(("in_planning", "active", "completed"), 1)
        ]
    )
    result = await tool_text("list_sprints", client, status=status)
    assert "(1 shown)" in result
    shown = [s for s in ("S1", "S2", "S3") if f"**{s}**" in result]
    assert len(shown) == 1
    assert f"  Status: {status}\n" in result
    assert "❓" not in result


async def test_list_sprints_status_filter_reads_every_page(tool_text):
    """An active sprint on page 2 used to be reported as "No sprints found"."""
    planning = [_sprint(i, f"Plan {i}", "in_planning") for i in range(1, 151)]
    client = _Client(
        sprint_list=[*planning, _sprint(151, "Current", "active")], paged=True
    )
    result = await tool_text("list_sprints", client, status="active")
    assert "Current" in result
    assert "(1 shown)" in result
    # One match: the whole list, in the singular (#368, #418).
    assert result.endswith(
        "\n📄 **Pagination**: Showing 1-1 of 1 sprint total: the whole list\n"
    )
    assert [q["offset"] for q in client.sprint_queries] == [1, 2]


async def test_list_sprints_status_filter_pages_over_the_matches(tool_text):
    sprint_list = [
        _sprint(i, f"S{i}", "active" if i % 2 else "completed") for i in range(1, 11)
    ]  # actives: S1, S3, S5, S7, S9
    client = _Client(sprint_list=sprint_list, paged=True)
    result = await tool_text(
        "list_sprints", client, status="active", offset=2, page_size=2
    )
    assert "**S5**" in result and "**S7**" in result
    assert "**S1**" not in result and "**S9**" not in result
    assert "Showing 3-4 of 5 sprints total" in result
    assert "`offset=4` to see the next page" in result

    past_end = await tool_text("list_sprints", client, status="active", offset=5)
    assert past_end.startswith(
        "✅ No sprints for all projects with status 'active' on this page.\n\n"
    )
    assert "offset 5 is past the end (5 sprints total)" in past_end


async def test_list_sprints_status_filter_warns_at_the_cap(tool_text, monkeypatch):
    monkeypatch.setattr(sprints, "_ALL_SPRINTS_CAP", 3)
    client = _Client(
        sprint_list=[_sprint(i, f"S{i}", "active") for i in range(1, 6)], paged=True
    )
    result = await tool_text("list_sprints", client, status="active")
    # The safety limit's warning, its total a lower bound, right before the
    # notice that says why (#277 area 6).
    assert result.startswith(
        "⚠️ Showing 3 of at least 3 sprints: the list was cut at the safety "
        "limit.\n\n"
        "⚠️ Only the first 3 of 5 sprints were checked for status 'active' "
        "(safety limit); 3 of them have it. Pass project_id to narrow the "
        "search.\n\n🏃 "
    )
    assert "(3 shown)" in result


async def test_list_sprints_cut_scan_counts_what_was_scanned(tool_text, monkeypatch):
    """A cut scan said "N total", though N counted the sprints scanned only (#357)."""
    monkeypatch.setattr(sprints, "_ALL_SPRINTS_CAP", 6)
    client = _Client(
        sprint_list=[
            _sprint(i, f"S{i}", "active" if i % 2 else "completed")
            for i in range(1, 11)
        ],
        paged=True,
    )  # actives among the 6 scanned: S1, S3, S5
    result = await tool_text(
        "list_sprints", client, project_id=5, status="active", page_size=2
    )
    assert result.startswith(
        "⚠️ Showing 2 of at least 3 sprints: the list was cut at the safety "
        "limit.\n\n"
        "⚠️ Only the first 6 of 10 sprints were checked for status 'active' "
        "(safety limit); 3 of them have it.\n\n🏃 "
    )
    assert "total" not in result
    assert "Showing 1-2 of at least 3 sprints\n" in result
    assert "`offset=2` to see the next page" in result

    past_end = await tool_text("list_sprints", client, status="active", offset=5)
    assert "\n\n⚠️ Only the first 6 of 10 sprints" in past_end
    assert (
        "✅ No sprints for all projects with status 'active' on this page.\n\n"
        in past_end
    )
    assert "No sprints found" not in past_end
    assert past_end.endswith("offset 5 is past the end (at least 3 sprints)\n")

    none = await tool_text("list_sprints", client, status="in_planning")
    assert "; 0 of them have it." in none
    assert none.endswith("No sprints found for all projects with status 'in_planning'.")


async def test_list_sprints_scan_stopped_early_is_not_the_safety_limit(tool_text):
    """A scan cut short by the server, not the cap, doesn't blame the limit."""
    client = _Client(
        sprint_list=[_sprint(i, f"S{i}", "active") for i in range(1, 6)],
        total=8,
        paged=True,
    )  # 8 reported, page 2 comes back empty
    result = await tool_text("list_sprints", client, status="active", page_size=2)
    assert result.startswith(
        "⚠️ Only the first 5 of 8 sprints were checked for status 'active' "
        "(the server returned no more); 5 of them have it.\n\n"
    )
    assert "safety limit" not in result
    assert "Showing 1-2 of at least 5 sprints\n" in result


async def test_list_sprints_no_match(tool_text):
    client = _Client(sprint_list=[_sprint(1, "Planning one", "in_planning")])
    result = await tool_text("list_sprints", client, project_id=5, status="completed")
    assert result == "No sprints found for project #5 with status 'completed'."


@pytest.mark.parametrize(
    "start,finish,dates",
    [
        (None, None, None),  # OpenProject sends both keys, null when unset
        ("2026-09-01", None, "  Dates: 2026-09-01 → not set\n"),
        (None, "2026-09-14", "  Dates: not set → 2026-09-14\n"),
    ],
    ids=["no dates", "start only", "finish only"],
)
def test_format_sprint_with_unset_dates(start, finish, dates):
    """A sprint in planning printed "Dates: None → None" (#357)."""
    text = _format_sprint(
        _sprint(4, "Planned", "in_planning", start=start, finish=finish)
    )
    assert "None" not in text
    assert text == (
        "📋 **Planned** (ID: 4)\n"
        "  Status: in_planning\n"
        "  Project: Demo Project (ID: 3)\n"
        f"{dates or ''}"
    )


_CONTRACT_FIXTURES = Path(__file__).parent / "contract" / "fixtures"
_SPRINT_PLANNED = sorted(_CONTRACT_FIXTURES.glob("*/sprint_planned.json"))


def test_sprint_planned_fixtures_are_recorded():
    """Sprints exist from OpenProject 17.3: the recorded null-dates check below
    must not turn into a silent skip if the fixtures move."""
    assert {"17", "18"} <= {path.parent.name for path in _SPRINT_PLANNED}


@pytest.mark.parametrize("path", _SPRINT_PLANNED, ids=lambda path: path.parent.name)
def test_format_recorded_sprint_without_dates(path):
    """OpenProject 17 and 18 send a sprint in planning with null dates."""
    sprint = json.loads(path.read_text(encoding="utf-8"))["body"]
    assert sprint["startDate"] is None and sprint["finishDate"] is None
    text = _format_sprint(sprint)
    assert "Dates" not in text and "None" not in text


class _ClientWithAPlannedSprint(_Client):
    async def get_sprint(self, sprint_id):
        return _sprint(sprint_id, "Planned", "in_planning", start=None, finish=None)


@pytest.mark.parametrize(
    "name,arguments",
    [("list_sprints", {}), ("get_sprint", {"sprint_id": 4})],
)
async def test_sprint_tools_without_dates(tool_text, name, arguments):
    """Both sprint tools leave out the dates of a sprint that has none (#357)."""
    client = _ClientWithAPlannedSprint(
        [_sprint(4, "Planned", "in_planning", start=None, finish=None)]
    )
    text = await tool_text(name, client, **arguments)
    assert "📋 **Planned** (ID: 4)\n  Status: in_planning\n" in text, text
    assert "Dates" not in text and "None" not in text, text


async def test_list_sprints_pagination_hint(tool_text):
    client = _Client(
        sprint_list=[_sprint(i, f"S{i}", "active") for i in range(1, 3)], total=5
    )
    result = await tool_text("list_sprints", client, offset=2, page_size=2)
    assert "Showing 3-4 of 5 sprints total" in result
    assert "`offset=4` to see the next page" in result
    # item offset 2 with page_size 2 is OpenProject page 2
    assert client.sprint_queries == [{"project_id": None, "offset": 2, "page_size": 2}]


@pytest.mark.parametrize(
    "kwargs,message",
    [
        (
            {"status": "bogus"},
            "Invalid status 'bogus'. Must be one of: active, completed, in_planning",
        ),
        ({"offset": -1}, "offset must be >= 0"),
        ({"page_size": 0}, "page_size must be between 1 and 100"),
        ({"page_size": 101}, "page_size must be between 1 and 100"),
    ],
)
async def test_list_sprints_rejects_bad_arguments(tool_text, kwargs, message):
    """Over MCP the input schema rejects these before the tool runs; called
    directly, past the schema, the tool's own checks still do, each worded
    like the tool's other errors (#429)."""
    client = _Client()
    with pytest.raises(ToolError, match=r"^Invalid input: "):
        await tool_text("list_sprints", client, **kwargs)
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await sprints.list_sprints(**kwargs, client=client)
    assert str(caught.value) == f"Invalid input: Failed to list sprints: {message}"
    assert client.sprint_queries == []


@pytest.mark.parametrize(
    "tool,arguments,failing",
    [
        ("list_sprint_work_packages", {"sprint_id": 12}, "list sprint work packages"),
        ("list_backlog_work_packages", {"project_id": 5}, "list backlog"),
    ],
)
@pytest.mark.parametrize("page_size", [0, 101])
async def test_sprint_work_package_lists_reject_a_bad_page_size(
    tool, arguments, failing, page_size
):
    """Called directly, past the schema: the tool's paging check, worded like
    its other errors (#429)."""
    client = _Client()
    with pytest.raises(ToolError) as caught:
        await getattr(sprints, tool)(**arguments, page_size=page_size, client=client)
    assert str(caught.value) == (
        f"Invalid input: Failed to {failing}: page_size must be between 1 and 100"
    )
    assert client.wp_queries == []


@pytest.mark.parametrize("active_only,status_op", [(False, "*"), (True, "o")])
async def test_sprint_work_packages_filter(tool_text, active_only, status_op):
    client = _Client()
    result = await tool_text(
        "list_sprint_work_packages",
        client,
        sprint_id=12,
        project_id=5,
        active_only=active_only,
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


async def test_backlog_filter(tool_text):
    client = _Client()
    result = await tool_text(
        "list_backlog_work_packages",
        client,
        project_id=5,
        type_ids="1, 2,",
        priority_ids="3",
    )
    assert result == "No work packages found in the product backlog of project #5."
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


class _ClientWithWorkPackages(_Client):
    def __init__(self, total=7, **kwargs):
        super().__init__(**kwargs)
        self.wp_total = total

    async def get_work_packages(self, *args, **kwargs):
        await super().get_work_packages(*args, **kwargs)
        elements = [
            hal.listed_work_package(i, f"Item {i}", percentageDone=done)
            for i, done in ((101, 30), (102, None))
        ]
        return {"_embedded": {"elements": elements}, "total": self.wp_total}


@pytest.mark.parametrize(
    "name,arguments,heading",
    [
        (
            "list_sprint_work_packages",
            {"sprint_id": 12, "page_size": 2},
            "📋 **Sprint #12 Work Packages**: Found 7 work packages\n\n### ",
        ),
        (
            "list_backlog_work_packages",
            {"project_id": 5, "page_size": 2},
            "📥 **Product Backlog — Project #5**: Found 7 work packages\n\n### ",
        ),
    ],
)
async def test_sprint_lists_have_one_header(tool_text, name, arguments, heading):
    """The title carries the count of the whole result, 7 for a page of 2
    (#233); no second "Found N" line (#194)."""
    result = await tool_text(name, _ClientWithWorkPackages(), **arguments)
    assert result.startswith(heading)
    assert result.count("Found") == 1
    assert "#101: Item 101" in result
    assert "⚠️ Showing 2 of 7 work packages: only the first page is returned." in result
    # Each entry shows % complete, "not set" for null (#237).
    assert "  Progress: 30%\n" in result
    assert "  Progress: not set\n" in result


async def test_list_sprints_status_schema(mcp_session):
    """status is an enum in the schema; the old spellings still validate."""
    tool = await mcp.get_tool("list_sprints")
    schema = tool.parameters["properties"]["status"]
    enum = next(option["enum"] for option in schema["anyOf"] if "enum" in option)
    assert sorted(enum) == ["active", "completed", "in_planning"]

    fake = _Client(sprint_list=[_sprint(1, "Planned", "in_planning")])
    async with mcp_session(fake) as client:
        result = await client.call_tool("list_sprints", {"status": "In planning"})
        assert "Planned" in result.content[0].text
        with pytest.raises(ToolError):
            await client.call_tool("list_sprints", {"status": "bogus"})


_WORK_PACKAGE_LISTS = [
    ("list_sprint_work_packages", {"sprint_id": 12}),
    ("list_backlog_work_packages", {"project_id": 5}),
]


@pytest.mark.parametrize("name,arguments", _WORK_PACKAGE_LISTS)
@pytest.mark.parametrize("page_size,total", [(50, 60), (50, 30), (5, 7)])
async def test_sprint_lists_count_the_work_packages_returned(
    tool_text, name, arguments, page_size, total
):
    """A page shorter than page_size (an admin lowered the API's maximum page
    size) said "Showing first <page_size>", or nothing when total <= page_size
    (#351). It counts the work packages that came back, and says how to see
    more: the tools take no offset (#277, Q22 (a))."""
    client = _ClientWithWorkPackages(total=total)
    result = await tool_text(name, client, **arguments, page_size=page_size)
    assert result.endswith(
        f"\n📄 **Pagination**: Showing 1-2 of {total} work packages total\n"
        f"\n⚠️ Showing 2 of {total} work packages: only the first page is "
        "returned. A larger page_size (up to 100) returns more; past 100, "
        "narrow the filters.\n"
    )
    assert "offset" not in result


@pytest.mark.parametrize("name,arguments", _WORK_PACKAGE_LISTS)
async def test_sprint_lists_complete_page_says_so(tool_text, name, arguments):
    """A first page that holds every work package says it is the whole list
    (#368)."""
    client = _ClientWithWorkPackages(total=2)
    result = await tool_text(name, client, **arguments, page_size=50)
    assert result.endswith(
        "\n📄 **Pagination**: Showing 1-2 of 2 work packages total: the whole list\n"
    )
    assert "⚠️" not in result


class _ClientWithOneSprint(_Client):
    async def get_sprint(self, sprint_id):
        if sprint_id != 7:
            raise OpenProjectAPIError(404, "The requested resource could not be found.")
        return {
            **_sprint(7, "Sprint 7", "active"),
            "createdAt": "2026-08-01T09:00:00.000Z",
            "updatedAt": "2026-08-02T09:00:00.000Z",
        }


async def test_get_sprint(tool_text):
    result = await tool_text("get_sprint", _ClientWithOneSprint(), sprint_id=7)
    assert result.startswith("🏃 **Sprint Details**\n\n🟢 **Sprint 7** (ID: 7)\n")
    assert "**Created**: 2026-08-01T09:00:00.000Z\n" in result
    assert "**Updated**: 2026-08-02T09:00:00.000Z\n" in result


async def test_get_sprint_not_found_names_the_sprint(tool_text):
    """On a server new enough for sprints, a 404 is about the sprint."""
    with pytest.raises(ToolError) as caught:
        await tool_text("get_sprint", _ClientWithOneSprint(), sprint_id=9)
    assert str(caught.value) == (
        "Not found: Failed to get sprint #9: The requested resource could not be found."
    )
