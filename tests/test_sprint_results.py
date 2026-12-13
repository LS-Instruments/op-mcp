"""The sprint tools as result models (#277, area 6): list_sprints,
get_sprint, list_sprint_work_packages and list_backlog_work_packages.
Network-free.

- The text states every fact the structured content carries (ADR 0006; the
  area's parity text change): what the parity check guards, spelled out for
  the answer shapes the unit tests use (a sprint with and without dates or
  with one, in each status and in one OpenProject may add, a name of
  several lines, and the two work-package lists whole, cut at their first
  page and empty), and what it can't see: a project or a parent the API
  key can't see and a milestone without its date (null leaves are
  skipped), and where the lines go. tests/test_sprints.py reads the status
  filter's scan, cut at the safety limit or by the server.
- The structured content: what each tool publishes, list_sprints' project
  and status, the first page of the work-package lists (#277, Q22 (a)),
  and the strict reads (#277, Q6 (a)).
"""

import copy

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal

from openproject_mcp.mapping import sprints as sprints_mapping
from openproject_mcp.tools import sprints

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

    async def get_statuses(self):
        # The rows' statuses: "Closed" is the closed one (#569).
        return hal.collection(
            [
                {"id": 4, "name": "Blocked", "isClosed": False},
                {"id": 7, "name": "In progress", "isClosed": False},
                {"id": 12, "name": "Closed", "isClosed": True},
            ]
        )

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


LISTED = (
    "🏃 **Sprints — Project #3** (7 shown)\n\n"
    "🟢 **Sprint 1** (ID: 1)\n"
    "  Status: active\n"
    "  Project: Demo Project (ID: 3)\n"
    "  Dates: 2026-09-01 → 2026-09-14\n\n"
    "📋 **Planned** (ID: 2)\n"
    "  Status: in_planning\n"
    "  Project: Demo Project (ID: 3)\n\n"
    "📋 **Started** (ID: 3)\n"
    "  Status: in_planning\n"
    "  Project: Demo Project (ID: 3)\n"
    "  Dates: 2026-09-01 → not set\n\n"
    "✅ **Ending** (ID: 4)\n"
    "  Status: completed\n"
    "  Project: Demo Project (ID: 3)\n"
    "  Dates: not set → 2026-09-14\n\n"
    "❓ **Paused** (ID: 5)\n"
    "  Status: on_hold\n"
    "  Project: Demo Project (ID: 3)\n"
    "  Dates: 2026-09-01 → 2026-09-14\n\n"
    "🟢 **Shared** (ID: 6)\n"
    "  Status: active\n"
    "  Project: hidden (a project you can't see)\n"
    "  Dates: 2026-09-01 → 2026-09-14\n\n"
    "✅ **Two lines here** (ID: 7)\n"
    "  Status: completed\n"
    "  Project: Demo Project (ID: 3)\n"
    "  Dates: 2026-09-01 → 2026-09-14\n\n"
    "\n📄 **Pagination**: Showing 1-7 of 7 sprints total: the whole list\n"
)


async def test_list_sprints_states_every_fact_of_each_sprint(tool_text):
    """Each sprint's defining project by name and ID, one the API key can't
    see as hidden, not as the link's title (the parity check skips null
    leaves), and the footer that says the list is whole (#368)."""
    text = await tool_text("list_sprints", _Client(SPRINTS), project_id=3)
    assert text == LISTED
    assert "Undisclosed" not in text


@pytest.mark.parametrize(
    ("arguments", "heading"),
    [
        ({}, "🏃 **Sprints — All Projects** (7 shown)\n"),
        ({"project_id": 3}, "🏃 **Sprints — Project #3** (7 shown)\n"),
        (
            {"status": "completed"},
            "🏃 **Sprints with status 'completed' — All Projects** (2 shown)\n",
        ),
        (
            {"status": "In planning", "project_id": 3},
            "🏃 **Sprints with status 'in_planning' — Project #3** (2 shown)\n",
        ),
    ],
)
async def test_list_sprints_states_what_it_listed(arguments, heading, tool_text):
    """The heading gives the project and the status the result publishes: the
    status as the filter took it (#277 area 6, decision 3), next to
    "Sprints", where it can't read as the projects' status."""
    text = await tool_text("list_sprints", _Client(SPRINTS), **arguments)
    assert text.startswith(heading), text


@pytest.mark.parametrize(
    ("arguments", "text"),
    [
        ({}, "No sprints found for all projects."),
        (
            {"project_id": 3, "status": "active"},
            "No sprints found for project #3 with status 'active'.",
        ),
        (
            {"offset": 20},
            "✅ No sprints for all projects on this page.\n\n📄 **Pagination**: "
            "offset 20 is past the end (0 sprints total)\n",
        ),
    ],
)
async def test_an_empty_list_of_sprints_says_so(arguments, text, tool_text):
    assert await tool_text("list_sprints", _Client(), **arguments) == text


async def test_a_page_past_the_end_does_not_say_none_were_found(tool_text):
    """A page past the end of a list that has sprints says it is empty, and
    the footer gives the total: "No sprints found" would deny the sprints
    the total counts. The other lists word it so too."""
    text = await tool_text("list_sprints", _Client(SPRINTS), project_id=3, offset=20)
    assert text == (
        "✅ No sprints for project #3 on this page.\n\n📄 **Pagination**: "
        "offset 20 is past the end (7 sprints total)\n"
    )


async def test_one_sprint_is_counted_in_the_singular(tool_text):
    """#418, as the other lists count one."""
    text = await tool_text("list_sprints", _Client(SPRINTS[:1]))
    assert "(1 shown)" in text
    assert text.endswith(
        "\n📄 **Pagination**: Showing 1-1 of 1 sprint total: the whole list\n"
    )
    past = await tool_text("list_sprints", _Client(SPRINTS[:1]), offset=40)
    assert past.endswith("offset 40 is past the end (1 sprint total)\n"), past


@pytest.mark.parametrize(
    ("raw", "project"),
    [
        (SPRINTS[0], "  Project: Demo Project (ID: 3)\n"),
        (SPRINTS[5], "  Project: hidden (a project you can't see)\n"),
    ],
    ids=["seen", "hidden"],
)
async def test_get_sprint_states_every_fact(raw, project, tool_text):
    text = await tool_text("get_sprint", _Client(single=raw), sprint_id=raw["id"])
    assert text == (
        "🏃 **Sprint Details**\n\n"
        f"🟢 **{raw['name']}** (ID: {raw['id']})\n"
        "  Status: active\n"
        f"{project}"
        "  Dates: 2026-09-01 → 2026-09-14\n\n"
        "**Created**: 2026-08-01T09:00:00.000Z\n"
        "**Updated**: 2026-08-02T09:00:00.000Z\n"
    )


async def test_get_sprint_prints_a_name_as_sent(tool_text):
    raw = SPRINTS[6]
    text = await tool_text("get_sprint", _Client(single=raw), sprint_id=7)
    assert f"**{raw['name']}** (ID: 7)\n" in text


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


# The work-package lists' items, as list_work_packages prints them: every
# reference with its ID (#277 area 5).
ITEMS = (
    "### 🔄 #101: Calibrate\n"
    "**Status**: In progress (ID: 7)\n"
    "  Type: Task (ID: 1)\n"
    "  Priority: 🟠 High (ID: 9)\n"
    "  Assignee: Ada Lovelace (ID: 5)\n"
    "  Progress: 30%\n"
    "  Start: 2026-09-02\n"
    "  Due: 2026-09-10\n\n"
    "### ✅ #102: Beta\n"
    "**Status**: Closed (ID: 12) (CLOSED)\n"
    "  Type: Milestone (ID: 2)\n"
    "  Priority: 🔴 Immediate (ID: 10)\n"
    "  Assignee: Unassigned\n"
    "  Progress: not set\n"
    "  Date: 2026-09-12\n\n"
    "### 🚫 #103: Two lines\n"
    "**Status**: Blocked (ID: 4)\n"
    "  Type: Task (ID: 1)\n"
    "  Priority: 🟢 Low (ID: 7)\n"
    "  Assignee: Unassigned\n"
    "  Progress: not set\n\n"
)
WORK_PACKAGE_LISTS = [
    (
        "list_sprint_work_packages",
        {"sprint_id": 12},
        "📋 **Sprint #12 Work Packages**: ",
        "No work packages found in sprint #12.",
    ),
    (
        "list_backlog_work_packages",
        {"project_id": 5},
        "📥 **Product Backlog — Project #5**: ",
        "No work packages found in the product backlog of project #5.",
    ),
]


@pytest.mark.parametrize(("tool", "arguments", "heading", "empty"), WORK_PACKAGE_LISTS)
async def test_the_work_package_lists_state_every_fact_of_each_item(
    tool, arguments, heading, empty, tool_text
):
    """The items as list_work_packages gives them, and the footer that says
    the list is whole (#368)."""
    text = await tool_text(tool, _Client(work_packages=ROWS), **arguments)
    assert text == (
        f"{heading}Found 3 work packages\n\n{ITEMS}"
        "\n📄 **Pagination**: Showing 1-3 of 3 work packages total: the whole list\n"
    )


@pytest.mark.parametrize(("tool", "arguments", "heading", "empty"), WORK_PACKAGE_LISTS)
async def test_a_first_page_with_more_says_how_to_see_them(
    tool, arguments, heading, empty, tool_text
):
    """The tools take no offset (#277, Q22 (a)): the footer gives the total
    without a next offset, and the warning that follows says the page was
    cut, not at a safety limit, and how to see more."""
    client = _Client(work_packages=ROWS, wp_total=60)
    text = await tool_text(tool, client, **arguments)
    assert text == (
        f"{heading}Found 60 work packages\n\n{ITEMS}"
        "\n📄 **Pagination**: Showing 1-3 of 60 work packages total\n"
        "\n⚠️ Showing 3 of 60 work packages: only the first page is returned. A "
        "larger page_size (up to 100) returns more; past 100, narrow the "
        "filters.\n"
    )


@pytest.mark.parametrize(("tool", "arguments", "heading", "empty"), WORK_PACKAGE_LISTS)
async def test_the_work_package_lists_count_one_and_none(
    tool, arguments, heading, empty, tool_text
):
    """One work package in the singular, in the heading as in the footer
    (#418); an empty list says so alone."""
    text = await tool_text(tool, _Client(work_packages=ROWS[:1]), **arguments)
    assert text.startswith(f"{heading}Found 1 work package\n\n### 🔄 #101: ")
    assert text.endswith(
        "\n📄 **Pagination**: Showing 1-1 of 1 work package total: the whole list\n"
    )
    assert await tool_text(tool, _Client(), **arguments) == empty


# A parent link as OpenProject sends one the API key can't see: the
# undisclosed URN, titled with an explanation, not the parent's subject.
UNDISCLOSED_PARENT = {
    "href": "urn:openproject-org:api:v3:undisclosed",
    "title": "Undisclosed - The selected parent is invisible because of "
    "lacking permissions.",
}


@pytest.mark.parametrize(("tool", "arguments", "heading", "empty"), WORK_PACKAGE_LISTS)
async def test_the_work_package_lists_give_what_the_parity_check_cant_see(
    tool, arguments, heading, empty, tool_text
):
    """What null leaves hide from the parity check, as list_work_packages
    prints it: a parent the API key can't see as hidden, a parent by ID and
    subject, none without a line, the ID OpenProject shows, and a milestone
    without its date as one."""
    rows = [
        hal.listed_work_package(1, "Hidden", _links={"parent": UNDISCLOSED_PARENT}),
        hal.listed_work_package(
            2,
            "Child",
            displayId="OPT-2",
            _links={"parent": {"href": "/api/v3/work_packages/9", "title": "Bench"}},
        ),
        hal.listed_work_package(
            3,
            "Launch",
            date=None,
            _links={"type": {"href": "/api/v3/types/2", "title": "Milestone"}},
        ),
    ]
    del rows[2]["startDate"], rows[2]["dueDate"]
    text = await tool_text(tool, _Client(work_packages=rows), **arguments)
    assert "### 📋 #1: Hidden\n" in text
    assert "  Parent: hidden (a work package you can't see)\n" in text
    assert "### 📋 OPT-2 (#2): Child\n" in text
    assert "  Parent: #9 Bench\n" in text
    assert text.count("Parent:") == 2
    assert "  Date: not set (milestone)\n" in text
    assert "Undisclosed" not in text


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
    # The call's project and status, which the text states (#277 area 6,
    # decision 3).
    assert (data["project_id"], data["status"]) == (3, None)
    assert set(data) == {"items", "page", "notices", "project_id", "status"}


async def test_list_sprints_publishes_its_status_filter_as_taken(call_tool):
    """The status the call filtered by, in the form the filter took it; not a
    sprint's status."""
    data = (
        await call_tool("list_sprints", {"status": "In planning"}, _Client(SPRINTS))
    ).structured_content
    assert (data["project_id"], data["status"]) == (None, "in_planning")
    assert [item["status"] for item in data["items"]] == ["in_planning"] * 2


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


async def test_a_cut_scan_of_one_sprint_counts_it_in_the_singular(
    tool_text, monkeypatch
):
    """The safety limit's warning names a total of 1 with the singular, as
    the footer does (#418)."""
    monkeypatch.setattr(sprints, "_ALL_SPRINTS_CAP", 3)
    text = await tool_text("list_sprints", _Client(SPRINTS), status="active")
    assert text.startswith(
        "⚠️ Showing 1 of at least 1 sprint: the list was cut at the safety limit.\n\n"
    ), text
    assert "1 sprints" not in text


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
