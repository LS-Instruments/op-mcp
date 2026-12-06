"""Sprint and backlog tools: status parsing, formatting, filters. Network-free.

Version gating of the sprint tools is covered in tests/test_version_detection.py.
"""

import json

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.server import mcp
from openproject_mcp.tools import sprints
from openproject_mcp.tools.sprints import _format_sprint, _norm_status, _sprint_status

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
        "_links": {
            "status": {
                "href": _STATUS_URN + status,
                "title": _ENGLISH[status] if title is None else title,
            },
            "definingWorkspace": {"title": "Demo Project"},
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
        (_sprint(1, "S", "active"), "active"),
        (_sprint(1, "S", "in_planning"), "in_planning"),
        (_sprint(1, "S", "completed"), "completed"),
        # The title is translated; the URN isn't (#351).
        (_sprint(1, "S", "in_planning", _GERMAN["in_planning"]), "in_planning"),
        (_sprint(1, "S", "active", _GERMAN["active"]), "active"),
        (_sprint(1, "S", "completed", _GERMAN["completed"]), "completed"),
        (_sprint(1, "S", "active", "Actif"), "active"),
        # A value OpenProject adds later is shown as sent.
        ({"_links": {"status": {"href": _STATUS_URN + "on_hold"}}}, "on_hold"),
        # No usable href: "unknown", never the translated title.
        ({"_links": {"status": {"title": "Active"}}}, "unknown"),
        ({"_links": {"status": {"href": None, "title": "Active"}}}, "unknown"),
        ({"_links": {"status": {"href": _STATUS_URN}}}, "unknown"),
        ({"_links": {"status": {"href": "/api/v3/statuses/1"}}}, "unknown"),
        ({"_links": {"status": None}}, "unknown"),
        ({"_links": None}, "unknown"),
        ({"status": "completed"}, "unknown"),  # no representer sends this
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


def test_format_sprint_in_german():
    """A German API user gets the same status line as an English one (#351)."""
    sprint = _sprint(7, "Sprint 7", "active", _GERMAN["active"])
    assert _format_sprint(sprint).splitlines()[:2] == [
        "🟢 **Sprint 7** (ID: 7)",
        "  Status: active",
    ]


def test_format_sprint_without_project_or_dates():
    assert (
        _format_sprint({"id": 3, "name": "Bare"})
        == "❓ **Bare** (ID: 3)\n  Status: unknown\n"
    )


@pytest.mark.parametrize(
    "links",
    [None, {"definingWorkspace": None}, {"status": None, "definingWorkspace": None}],
)
def test_format_sprint_with_null_links(links):
    """_format_sprint accepts every input _sprint_status does."""
    assert (
        _format_sprint({"id": 3, "name": "Bare", "_links": links})
        == "❓ **Bare** (ID: 3)\n  Status: unknown\n"
    )


async def test_list_sprints_filters_status_client_side(use_client):
    client = use_client(
        sprint_list=[
            _sprint(1, "Planning one", "in_planning"),
            _sprint(2, "Active one", "active"),
        ]
    )
    result = await sprints.list_sprints(project_id=5, status="active")
    assert "Active one" in result
    assert "Planning one" not in result
    assert "(1 shown)" in result
    # every sprint is read (100 per page), then filtered
    assert client.sprint_queries == [{"project_id": 5, "offset": 1, "page_size": 100}]


@pytest.mark.parametrize("status", ["in_planning", "active", "completed"])
async def test_list_sprints_filters_by_status_in_german(use_client, status):
    """The filter matched the translated title, so it found nothing in German."""
    use_client(
        sprint_list=[
            _sprint(i, f"S{i}", value, _GERMAN[value])
            for i, value in enumerate(("in_planning", "active", "completed"), 1)
        ]
    )
    result = await sprints.list_sprints(status=status)
    assert "(1 shown)" in result
    shown = [s for s in ("S1", "S2", "S3") if f"**{s}**" in result]
    assert len(shown) == 1
    assert f"  Status: {status}\n" in result
    assert "❓" not in result


async def test_list_sprints_status_filter_reads_every_page(use_client):
    """An active sprint on page 2 used to be reported as "No sprints found"."""
    planning = [_sprint(i, f"Plan {i}", "in_planning") for i in range(1, 151)]
    client = use_client(
        sprint_list=[*planning, _sprint(151, "Current", "active")], paged=True
    )
    result = await sprints.list_sprints(status="active")
    assert "Current" in result
    assert "(1 shown)" in result
    assert "Pagination" not in result  # one match: nothing more to page through
    assert [q["offset"] for q in client.sprint_queries] == [1, 2]


async def test_list_sprints_status_filter_pages_over_the_matches(use_client):
    sprint_list = [
        _sprint(i, f"S{i}", "active" if i % 2 else "completed") for i in range(1, 11)
    ]  # actives: S1, S3, S5, S7, S9
    use_client(sprint_list=sprint_list, paged=True)
    result = await sprints.list_sprints(status="active", offset=2, page_size=2)
    assert "**S5**" in result and "**S7**" in result
    assert "**S1**" not in result and "**S9**" not in result
    assert "Showing 3-4 of 5 total" in result
    assert "`offset=4` to see the next page" in result

    past_end = await sprints.list_sprints(status="active", offset=5)
    assert past_end.startswith("No sprints found for all projects with status")
    assert "offset 5 is past the end (5 total)" in past_end


async def test_list_sprints_status_filter_warns_at_the_cap(use_client, monkeypatch):
    monkeypatch.setattr(sprints, "_ALL_SPRINTS_CAP", 3)
    use_client(
        sprint_list=[_sprint(i, f"S{i}", "active") for i in range(1, 6)], paged=True
    )
    result = await sprints.list_sprints(status="active")
    assert result.startswith("⚠️ Showing 3 of 5 sprints")
    assert "(3 shown)" in result


async def test_list_sprints_no_match(use_client):
    use_client(sprint_list=[_sprint(1, "Planning one", "in_planning")])
    result = await sprints.list_sprints(project_id=5, status="completed")
    assert result == "No sprints found for project #5 with status 'completed'."


async def test_list_sprints_pagination_hint(use_client):
    client = use_client(
        sprint_list=[_sprint(i, f"S{i}", "active") for i in range(1, 3)], total=5
    )
    result = await sprints.list_sprints(offset=2, page_size=2)
    assert "Showing 3-4 of 5 total" in result
    assert "`offset=4` to see the next page" in result
    # item offset 2 with page_size 2 is OpenProject page 2
    assert client.sprint_queries == [{"project_id": None, "offset": 2, "page_size": 2}]


@pytest.mark.parametrize(
    "kwargs,message",
    [
        ({"status": "bogus"}, "Invalid status 'bogus'"),
        ({"offset": -1}, "offset must be >= 0"),
        ({"page_size": 0}, "page_size must be between 1 and 100"),
        ({"page_size": 101}, "page_size must be between 1 and 100"),
    ],
)
async def test_list_sprints_rejects_bad_arguments(use_client, kwargs, message):
    client = use_client()
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await sprints.list_sprints(**kwargs)
    assert message in str(caught.value)
    assert client.sprint_queries == []


@pytest.mark.parametrize("active_only,status_op", [(False, "*"), (True, "o")])
async def test_sprint_work_packages_filter(use_client, active_only, status_op):
    client = use_client()
    result = await sprints.list_sprint_work_packages(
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
    result = await sprints.list_backlog_work_packages(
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


class _ClientWithWorkPackages(_Client):
    def __init__(self, total=7, **kwargs):
        super().__init__(**kwargs)
        self.wp_total = total

    async def get_work_packages(self, *args, **kwargs):
        await super().get_work_packages(*args, **kwargs)
        elements = [
            {
                "id": i,
                "subject": f"Item {i}",
                "percentageDone": done,
                "_links": {"status": {"title": "New"}},
            }
            for i, done in ((101, 30), (102, None))
        ]
        return {"_embedded": {"elements": elements}, "total": self.wp_total}


@pytest.mark.parametrize(
    "call,heading",
    [
        (
            lambda: sprints.list_sprint_work_packages(sprint_id=12, page_size=2),
            "📋 **Sprint #12 Work Packages**: 7 work package(s)\n\n### ",
        ),
        (
            lambda: sprints.list_backlog_work_packages(project_id=5, page_size=2),
            "📥 **Product Backlog — Project #5**: 7 work package(s)\n\n### ",
        ),
    ],
)
async def test_sprint_lists_have_one_header(monkeypatch, call, heading):
    """The title carries the count; no second "Found N" line (#194)."""
    monkeypatch.setattr(sprints, "get_client", lambda: _ClientWithWorkPackages())
    result = await call()
    assert result.startswith(heading)
    assert "Found" not in result
    assert "#101: Item 101" in result
    assert "Showing first 2 of 7." in result
    # Each entry shows % complete, "not set" for null (#237).
    assert "  Progress: 30%\n" in result
    assert "  Progress: not set\n" in result


async def test_list_sprints_status_schema(mcp_session, use_client):
    """status is an enum in the schema; the old spellings still validate."""
    tool = await mcp.get_tool("list_sprints")
    schema = tool.parameters["properties"]["status"]
    enum = next(option["enum"] for option in schema["anyOf"] if "enum" in option)
    assert sorted(enum) == ["active", "completed", "in_planning"]

    use_client(sprint_list=[_sprint(1, "Planned", "in_planning")])
    async with mcp_session() as client:
        result = await client.call_tool("list_sprints", {"status": "In planning"})
        assert "Planned" in result.content[0].text
        with pytest.raises(ToolError):
            await client.call_tool("list_sprints", {"status": "bogus"})


_WORK_PACKAGE_LISTS = [
    lambda size: sprints.list_sprint_work_packages(sprint_id=12, page_size=size),
    lambda size: sprints.list_backlog_work_packages(project_id=5, page_size=size),
]


@pytest.mark.parametrize("call", _WORK_PACKAGE_LISTS)
@pytest.mark.parametrize("page_size,total", [(50, 60), (50, 30), (5, 7)])
async def test_sprint_lists_count_the_work_packages_returned(
    monkeypatch, call, page_size, total
):
    """A page shorter than page_size (an admin lowered the API's maximum page
    size) said "Showing first <page_size>", or nothing when total <= page_size
    (#351). It counts the work packages that came back."""
    monkeypatch.setattr(
        sprints, "get_client", lambda: _ClientWithWorkPackages(total=total)
    )
    result = await call(page_size)
    assert result.endswith(f"\n📄 Showing first 2 of {total}.\n")


@pytest.mark.parametrize("call", _WORK_PACKAGE_LISTS)
async def test_sprint_lists_complete_page_says_nothing_more(monkeypatch, call):
    monkeypatch.setattr(sprints, "get_client", lambda: _ClientWithWorkPackages(total=2))
    result = await call(50)
    assert "Showing first" not in result
