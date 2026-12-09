"""The sprint tools as result models (#277, area 6): list_sprints,
get_sprint, list_sprint_work_packages and list_backlog_work_packages.
Network-free.

- Byte-identity: each tool's text is the one it wrote before it returned a
  result model (utils/formatting.py's builders, which the area's parity text
  pull request moves these tests off: ADR 0006, Q8), for every answer shape
  the unit tests use: a sprint with and without dates or with one, in each
  status and in one OpenProject may add, with a hidden project, a name of
  several lines, the status filter's scan cut at the safety limit or by the
  server, an empty list, a page past the end, and the two work-package
  lists empty, whole and cut at their first page.
- The structured content: what each tool publishes, the hidden echo of
  list_sprints, the first page of the work-package lists (#277, Q22 (a)),
  and the strict reads (#277, Q6 (a)).
"""

import copy

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal

from openproject_mcp.mapping import sprints as sprints_mapping
from openproject_mcp.tools import sprints
from openproject_mcp.utils import formatting
from openproject_mcp.utils.paging import fetch_window

UNDISCLOSED = {
    "href": "urn:openproject-org:api:v3:undisclosed",
    "title": "Undisclosed - The selected parent is invisible because of lacking "
    "permissions.",
}


class _Client:
    """A sprint-capable OpenProject (17.9) serving fixed sprints, a page at
    a time, one sprint, and a fixed page of work packages."""

    def __init__(
        self, sprint_list=(), total=None, single=None, work_packages=(), wp_total=None
    ):
        self.sprint_list = [copy.deepcopy(s) for s in sprint_list]
        self.total = len(self.sprint_list) if total is None else total
        self.single = single
        self.work_packages = [copy.deepcopy(wp) for wp in work_packages]
        self.wp_total = len(self.work_packages) if wp_total is None else wp_total

    async def test_connection(self):
        return {"coreVersion": "17.9.10"}

    async def get_sprints(self, project_id=None, offset=1, page_size=25):
        start = (offset - 1) * page_size
        return {
            "total": self.total,
            "_embedded": {
                "elements": copy.deepcopy(self.sprint_list[start : start + page_size])
            },
        }

    async def get_sprint(self, sprint_id):
        return copy.deepcopy(self.single)

    async def get_work_packages(self, **kwargs):
        return {
            "total": self.wp_total,
            "_embedded": {"elements": copy.deepcopy(self.work_packages)},
        }


# The answer shapes: each status, and one OpenProject may add; no dates, one
# of them; a hidden project; a name of several lines.
SPRINTS = [
    hal.sprint(1, "Sprint 1", "active"),
    hal.sprint(2, "Planned", "in_planning", startDate=None, finishDate=None),
    hal.sprint(3, "Started", "in_planning", finishDate=None),
    hal.sprint(4, "Ending", "completed", startDate=None),
    hal.sprint(5, "Paused", "on_hold"),
    hal.sprint(6, "Shared", "active", _links={"definingWorkspace": UNDISCLOSED}),
    hal.sprint(7, "Two\nlines\r\n  here", "completed"),
]


async def _old_list(client, project_id=None, status=None, offset=0, page_size=25):
    """What list_sprints wrote before it returned a result model."""
    wanted = None if status is None else sprints.sprint_queries.status_value(status)
    warning, at_least = "", False
    if wanted is None:
        result = await fetch_window(
            lambda page, size: client.get_sprints(
                project_id=project_id, offset=page, page_size=size
            ),
            offset,
            page_size,
        )
        found = result["_embedded"]["elements"]
        total = result.get("total", len(found))
    else:
        everything = await sprints._all_sprints(client, project_id)
        matching = [
            s
            for s in everything["_embedded"]["elements"]
            if formatting.sprint_status(s) == wanted
        ]
        found = matching[offset : offset + page_size]
        total = len(matching)
        scanned, reported = everything["count"], everything["total"]
        at_least = scanned < reported
        if at_least:
            warning = formatting.sprint_scan_note(
                scanned=scanned,
                reported=reported,
                wanted=wanted,
                total=total,
                capped=scanned >= sprints._ALL_SPRINTS_CAP,
                narrow=not project_id,
            )
    return formatting.format_sprint_list(
        found,
        project_id=project_id,
        status=status,
        offset=offset,
        total=total,
        at_least=at_least,
        warning=warning,
    )


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"project_id": 3},
        {"offset": 2, "page_size": 3},
        {"offset": 40},
        {"status": "active"},
        {"status": "completed", "project_id": 3},
        {"status": "in_planning", "offset": 1, "page_size": 1},
        {"status": "active", "offset": 9},
    ],
)
async def test_list_sprints_writes_todays_text(arguments, tool_text):
    client = _Client(SPRINTS)
    text = await tool_text("list_sprints", client, **arguments)
    assert text == await _old_list(_Client(SPRINTS), **arguments)


@pytest.mark.parametrize("project_id", [None, 3])
@pytest.mark.parametrize(
    ("cap", "total"),
    [(3, None), (100, 12)],
    ids=["at the safety limit", "the server returned no more"],
)
async def test_a_cut_scan_writes_todays_text(
    project_id, cap, total, monkeypatch, tool_text
):
    monkeypatch.setattr(sprints, "_ALL_SPRINTS_CAP", cap)
    for status, offset in (("active", 0), ("completed", 0), ("active", 9)):
        arguments = {"status": status, "offset": offset, "page_size": 1}
        if project_id:
            arguments["project_id"] = project_id
        text = await tool_text(
            "list_sprints", _Client(SPRINTS, total=total), **arguments
        )
        assert text.startswith("⚠️ Only the first ")
        assert text == await _old_list(_Client(SPRINTS, total=total), **arguments)


async def test_an_empty_list_writes_todays_text(tool_text):
    text = await tool_text("list_sprints", _Client())
    assert text == await _old_list(_Client()) == "No sprints found for all projects."


@pytest.mark.parametrize("raw", SPRINTS, ids=lambda raw: raw["name"].split()[0])
async def test_get_sprint_writes_todays_text(raw, tool_text):
    text = await tool_text("get_sprint", _Client(single=raw), sprint_id=raw["id"])
    assert text == formatting.format_sprint_detail(raw)


# Between them, the rows reach every status and priority label the sprint
# lists' item lines give.
ROWS = [
    hal.listed_work_package(
        101,
        "Calibrate",
        startDate="2026-09-02",
        dueDate="2026-09-10",
        percentageDone=30,
        _links={
            "assignee": {"href": "/api/v3/users/5", "title": "Ada Lovelace"},
            "status": {"href": "/api/v3/statuses/7", "title": "In progress"},
            "priority": {"href": "/api/v3/priorities/9", "title": "High"},
        },
    ),
    hal.listed_work_package(
        102,
        "Beta",
        date="2026-09-12",
        _links={
            "type": {"href": "/api/v3/types/2", "title": "Milestone"},
            "status": {"href": "/api/v3/statuses/12", "title": "Closed"},
            "priority": {"href": "/api/v3/priorities/10", "title": "Immediate"},
        },
    ),
    hal.listed_work_package(
        103,
        "Two\nlines",
        _links={
            "status": {"href": "/api/v3/statuses/4", "title": "Blocked"},
            "priority": {"href": "/api/v3/priorities/7", "title": "Low"},
        },
    ),
]
del ROWS[1]["startDate"], ROWS[1]["dueDate"]


@pytest.mark.parametrize(("rows", "total"), [([], 0), (ROWS, None), (ROWS, 60)])
async def test_the_work_package_lists_write_todays_text(rows, total, tool_text):
    client = _Client(work_packages=rows, wp_total=total)
    wp_total = len(rows) if total is None else total
    in_sprint = await tool_text("list_sprint_work_packages", client, sprint_id=12)
    assert in_sprint == formatting.format_sprint_work_packages(
        copy.deepcopy(rows), sprint_id=12, total=wp_total
    )
    backlog = await tool_text("list_backlog_work_packages", client, project_id=5)
    assert backlog == formatting.format_backlog_work_packages(
        copy.deepcopy(rows), project_id=5, total=wp_total
    )


# --- the structured content -----------------------------------------------------


async def test_list_sprints_publishes_each_sprint(call_tool):
    result = await call_tool("list_sprints", {"project_id": 3}, _Client(SPRINTS))
    data = result.structured_content
    first, planned, started, ending, paused, shared, _ = data["items"]
    assert first == {
        "id": 1,
        "name": "Sprint 1",
        "status": "active",
        "project": {"id": 3, "name": "Demo Project"},
        "start_date": "2026-09-01",
        "due_date": "2026-09-14",
    }
    assert planned["start_date"] is None and planned["due_date"] is None
    assert started["due_date"] is None and ending["start_date"] is None
    assert paused["status"] == "on_hold"
    assert shared["project"] == {"id": None, "name": None}
    assert data["page"] == {
        "offset": 0,
        "count": 7,
        "total": 7,
        "total_exact": True,
        "next_offset": None,
        "truncated": False,
    }
    assert data["notices"] == []
    # The call's project and status are echoed by the text only (#277, Q1 (a)).
    assert set(data) == {"items", "page", "notices"}


async def test_list_sprints_publishes_a_cut_scan(call_tool, monkeypatch):
    monkeypatch.setattr(sprints, "_ALL_SPRINTS_CAP", 3)
    data = (
        await call_tool(
            "list_sprints", {"status": "active", "page_size": 1}, _Client(SPRINTS)
        )
    ).structured_content
    assert [item["id"] for item in data["items"]] == [1]
    assert data["page"] == {
        "offset": 0,
        "count": 1,
        "total": 1,
        "total_exact": False,
        "next_offset": None,
        "truncated": True,
    }
    assert data["notices"] == [
        {
            "code": "scan_capped",
            "field": None,
            "message": "Only the first 3 of 7 sprints were checked for status "
            "'active' (safety limit); 1 of them have it. Pass project_id to "
            "narrow the search.",
        }
    ]


async def test_a_scan_the_server_cut_short_is_no_safety_limit(call_tool):
    data = (
        await call_tool("list_sprints", {"status": "active"}, _Client(SPRINTS, total=9))
    ).structured_content
    assert data["page"]["total_exact"] is False and data["page"]["truncated"] is False
    assert [n["code"] for n in data["notices"]] == ["scan_incomplete"]
    assert "(the server returned no more)" in data["notices"][0]["message"]


async def test_get_sprint_publishes_the_sprint(call_tool):
    data = (
        await call_tool("get_sprint", {"sprint_id": 1}, _Client(single=SPRINTS[0]))
    ).structured_content
    assert data == {
        "id": 1,
        "name": "Sprint 1",
        "status": "active",
        "project": {"id": 3, "name": "Demo Project"},
        "start_date": "2026-09-01",
        "due_date": "2026-09-14",
        "created_at": "2026-08-01T09:00:00Z",
        "updated_at": "2026-08-02T09:00:00Z",
    }


@pytest.mark.parametrize(
    ("tool", "arguments", "owner"),
    [
        ("list_sprint_work_packages", {"sprint_id": 12}, {"sprint_id": 12}),
        ("list_backlog_work_packages", {"project_id": 5}, {"project_id": 5}),
    ],
)
@pytest.mark.parametrize(("total", "truncated"), [(None, False), (60, True)])
async def test_the_work_package_lists_publish_their_first_page(
    tool, arguments, owner, total, truncated, call_tool
):
    """Only the first page, with no next offset: the tools take none
    (#277, Q22 (a))."""
    client = _Client(work_packages=ROWS, wp_total=total)
    data = (await call_tool(tool, arguments, client)).structured_content
    assert {key: data[key] for key in owner} == owner
    assert [item["id"] for item in data["items"]] == [101, 102, 103]
    assert data["items"][0]["assignee"] == {"id": 5, "name": "Ada Lovelace"}
    assert data["items"][1]["is_milestone"] is True
    assert data["page"] == {
        "offset": 0,
        "count": 3,
        "total": total or 3,
        "total_exact": True,
        "next_offset": None,
        "truncated": truncated,
    }
    assert data["notices"] == []


def test_status_of_reads_the_urn_or_nothing():
    assert sprints_mapping.status_of(SPRINTS[0]) == "active"
    assert sprints_mapping.status_of(SPRINTS[4]) == "on_hold"
    for links in (
        {},
        {"status": None},
        {"status": {"title": "Active"}},
        {"status": {"href": sprints_mapping.STATUS_URN}},
        {"status": {"href": "/api/v3/statuses/1"}},
    ):
        assert sprints_mapping.status_of({"_links": links}) is None
    assert sprints_mapping.status_of({}) is None


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s["_links"].pop("status"),
        lambda s: s["_links"].update(status={"href": "/api/v3/statuses/1"}),
        lambda s: s["_links"].pop("definingWorkspace"),
        lambda s: s["_links"].update(definingWorkspace={"href": None}),
        lambda s: s.pop("name"),
        lambda s: s.update(startDate="1 September"),
    ],
    ids=[
        "no status",
        "a status that isn't the URN",
        "no project",
        "a project without href",
        "no name",
        "an unreadable date",
    ],
)
@pytest.mark.parametrize(
    ("tool", "arguments", "failing"),
    [
        ("list_sprints", {}, "list sprints"),
        ("get_sprint", {"sprint_id": 1}, "get sprint #1"),
    ],
)
async def test_a_sprint_openproject_never_sends(
    change, tool, arguments, failing, tool_text
):
    """OpenProject 17.3-18 send every sprint's name, status URN and defining
    project, and dates in ISO form: the strict mapping (#277, Q6 (a))
    refuses an answer without them, where 1.x printed "Unnamed", "unknown"
    or left the line out."""
    raw = hal.sprint(1, "Sprint 1")
    change(raw)
    client = _Client([raw], single=raw)
    with pytest.raises(ToolError, match=rf"^Internal error: Failed to {failing}"):
        await tool_text(tool, client, **arguments)


async def test_get_sprint_without_its_timestamps(tool_text):
    raw = hal.sprint(1, "Sprint 1")
    del raw["createdAt"]
    with pytest.raises(ToolError, match=r"^Internal error: Failed to get sprint #1"):
        await tool_text("get_sprint", _Client(single=raw), sprint_id=1)
