"""Unit tests for openproject_mcp/tools/weekly_reports.py (the four weekly-report tools).

Network-free: the tool module's get_client is replaced by a recording fake.
"""

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastmcp.exceptions import ToolError
from fixtures.hal import PROJECTS, TIME_ENTRIES, collection

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.tools import weekly_reports

CONTRACT_FIXTURES = Path(__file__).parent / "contract" / "fixtures"
MAJORS = ["14", "15", "16", "17"]

FROM, TO = "2026-11-02", "2026-11-08"  # a Monday-Sunday week
PROJECT = PROJECTS[0]  # id 98


class FakeClient:
    """Records every call; serves work packages in pages of `page_size`."""

    def __init__(
        self, work_packages=(), members=None, time_entries=None, project=None, fail=None
    ):
        self.work_packages = list(work_packages)
        self.members = (
            members if members is not None else collection([{"id": 1}, {"id": 2}])
        )
        self.time_entries = time_entries if time_entries is not None else collection([])
        self.project = project if project is not None else PROJECT
        self.fail = fail
        self.calls = []

    async def get_project(self, project_id):
        self.calls.append(("get_project", {"project_id": project_id}))
        if self.fail:
            raise self.fail
        return self.project

    async def get_work_packages(
        self, project_id=None, filters=None, offset=None, page_size=None
    ):
        self.calls.append(
            (
                "get_work_packages",
                {
                    "project_id": project_id,
                    "filters": filters,
                    "offset": offset,
                    "page_size": page_size,
                },
            )
        )
        start = (offset - 1) * page_size
        page = self.work_packages[start : start + page_size]
        return collection(page, total=len(self.work_packages))

    async def get_memberships(self, project_id=None):
        self.calls.append(("get_memberships", {"project_id": project_id}))
        return self.members

    async def get_time_entries(self, filters=None):
        self.calls.append(("get_time_entries", {"filters": filters}))
        return self.time_entries

    def calls_to(self, name):
        return [kwargs for called, kwargs in self.calls if called == name]


@pytest.fixture
def fake(monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(weekly_reports, "get_client", lambda: client)
    return client


def wp(wp_id, status="In progress", updated_at=None, created_at=None, **extra):
    item = {
        "id": wp_id,
        "subject": f"Work package {wp_id}",
        "_embedded": {"status": {"name": status}, "type": {"name": "Task"}},
        "_links": {"status": {"href": "/api/v3/statuses/1", "title": status}},
    }
    if updated_at is not None:
        item["updatedAt"] = updated_at
    if created_at is not None:
        item["createdAt"] = created_at
    item.update(extra)
    return item


def numeric_te(te_id, hours, activity="Development"):
    return {
        "id": te_id,
        "hours": hours,
        "spentOn": FROM,
        "_embedded": {"activity": {"name": activity}},
    }


async def generate_json(**kwargs):
    kwargs.setdefault("project_id", 98)
    kwargs.setdefault("from_date", FROM)
    kwargs.setdefault("to_date", TO)
    return json.loads(
        await weekly_reports.generate_weekly_report.fn(format="json", **kwargs)
    )


async def report_data(**kwargs):
    kwargs.setdefault("project_id", 98)
    kwargs.setdefault("from_date", FROM)
    kwargs.setdefault("to_date", TO)
    return json.loads(await weekly_reports.get_report_data.fn(**kwargs))


def included_ids(data):
    return sorted(w["id"] for group in data["work_packages"].values() for w in group)


# --- input validation -------------------------------------------------------

TOOLS = [weekly_reports.generate_weekly_report, weekly_reports.get_report_data]


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.name)
@pytest.mark.parametrize(
    "from_date,to_date",
    [("02.11.2026", TO), (FROM, "2026-13-01"), ("", TO), (FROM, "next sunday")],
)
async def test_rejects_bad_date_format(fake, tool, from_date, to_date):
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool.fn(project_id=98, from_date=from_date, to_date=to_date)
    assert str(caught.value) == "Invalid input: Invalid date format. Use YYYY-MM-DD"
    assert fake.calls == []


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.name)
async def test_rejects_reversed_range(fake, tool):
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool.fn(project_id=98, from_date=TO, to_date=FROM)
    assert (
        str(caught.value)
        == "Invalid input: from_date must be before or equal to to_date"
    )
    assert fake.calls == []


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.name)
async def test_single_day_range_is_allowed(fake, tool):
    result = await tool.fn(project_id=98, from_date=FROM, to_date=FROM)
    assert not result.startswith("❌")


@pytest.mark.parametrize(
    "tool,message",
    [
        (weekly_reports.generate_weekly_report, "Failed to generate weekly report"),
        (weekly_reports.get_report_data, "Failed to get report data"),
    ],
    ids=["generate_weekly_report", "get_report_data"],
)
async def test_client_errors_become_error_text(fake, tool, message):
    fake.fail = OpenProjectAPIError(404, "project not found")
    with pytest.raises(ToolError, match=r"^Not found: ") as caught:
        await tool.fn(project_id=98, from_date=FROM, to_date=TO)
    assert str(caught.value) == f"Not found: {message}: project not found"


# --- what is asked of OpenProject -------------------------------------------


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.name)
async def test_client_calls(fake, tool):
    await tool.fn(project_id=98, from_date=FROM, to_date=TO)
    assert fake.calls_to("get_project") == [{"project_id": 98}]
    (wp_call,) = fake.calls_to("get_work_packages")
    assert wp_call["project_id"] == 98
    assert wp_call["offset"] == 1 and wp_call["page_size"] == 500
    # status "*" so closed work packages are included too
    assert json.loads(wp_call["filters"]) == [
        {"status": {"operator": "*", "values": []}}
    ]
    assert fake.calls_to("get_memberships") == [{"project_id": 98}]
    (te_call,) = fake.calls_to("get_time_entries")
    assert json.loads(te_call["filters"]) == [
        {"spentOn": {"operator": "<>d", "values": [FROM, TO]}},
        {"project": {"operator": "=", "values": ["98"]}},
    ]


async def test_fetches_every_work_package_page(fake):
    fake.work_packages = [
        wp(i, updated_at="2026-11-04T10:00:00Z") for i in range(1, 1102)
    ]
    data = await report_data()
    assert [c["offset"] for c in fake.calls_to("get_work_packages")] == [1, 2, 3]
    assert data["metadata"]["work_packages_count"] == 1101


# --- which work packages count as "this week" -------------------------------

RELEVANCE_CASES = [
    # (description, work package, included?)
    ("updated in range", wp(1, updated_at="2026-11-04T09:30:00Z"), True),
    ("updated on first day", wp(1, updated_at="2026-11-02T00:00:00Z"), True),
    ("updated before range", wp(1, updated_at="2026-10-30T09:00:00Z"), False),
    ("updated after range", wp(1, updated_at="2026-11-12T09:00:00Z"), False),
    (
        "created in range, updated later",
        wp(1, created_at="2026-11-03T08:00:00Z", updated_at="2026-11-20T08:00:00Z"),
        True,
    ),
    (
        "created before, updated after",
        wp(1, created_at="2026-10-01T08:00:00Z", updated_at="2026-11-20T08:00:00Z"),
        False,
    ),
    ("no dates at all", wp(1), False),
    (
        "closed 20 days before end",
        wp(1, "Closed", updated_at="2026-10-19T12:00:00Z"),
        True,
    ),
    ("done 29 days before end", wp(1, "Done", updated_at="2026-10-10T12:00:00Z"), True),
    (
        "closed 40 days before end",
        wp(1, "Closed", updated_at="2026-09-29T12:00:00Z"),
        False,
    ),
    (
        "open 20 days before end",
        wp(1, "In progress", updated_at="2026-10-19T12:00:00Z"),
        False,
    ),
    (
        "closed, closedOn in range",
        wp(
            1,
            "Resolved",
            updated_at="2026-08-01T00:00:00Z",
            closedOn="2026-11-05T00:00:00Z",
        ),
        True,
    ),
    (
        "closed, closedAt in range",
        wp(1, "Finished", closedAt="2026-11-05T00:00:00Z"),
        True,
    ),
    (
        "closed, closedOn out of range",
        wp(1, "Completed", closedOn="2026-08-05T00:00:00Z"),
        False,
    ),
    (
        "open with closedOn in range",
        wp(1, "New", closedOn="2026-11-05T00:00:00Z"),
        False,
    ),
    ("closed, unparseable date", wp(1, "Closed", updated_at="yesterday"), True),
    ("open, unparseable date", wp(1, "New", updated_at="yesterday"), False),
]


@pytest.mark.parametrize(
    "fetch",
    [generate_json, report_data],
    ids=["generate_weekly_report", "get_report_data"],
)
@pytest.mark.parametrize(
    "case,item,included", RELEVANCE_CASES, ids=[c[0] for c in RELEVANCE_CASES]
)
async def test_relevance_filter(fake, fetch, case, item, included):
    fake.work_packages = [item]
    data = await fetch()
    if fetch is report_data:
        data = data["data"]
    assert included_ids(data) == ([1] if included else [])


async def test_relevance_filter_keeps_relevant_subset(fake):
    fake.work_packages = [
        wp(1, updated_at="2026-11-03T10:00:00Z"),
        wp(2, updated_at="2026-06-01T10:00:00Z"),
        wp(3, "Closed", updated_at="2026-10-20T10:00:00Z"),
        wp(4, "New", created_at="2026-11-06T10:00:00Z"),
    ]
    data = await generate_json()
    assert included_ids(data) == [1, 3, 4]
    assert [w["id"] for w in data["work_packages"]["done"]] == [3]
    assert [w["id"] for w in data["work_packages"]["planned"]] == [4]


@pytest.mark.parametrize(
    "fetch",
    [generate_json, report_data],
    ids=["generate_weekly_report", "get_report_data"],
)
async def test_relevance_includes_whole_last_day(fake, fetch):
    """Work updated during the last day of the range is in the report (#90)."""
    fake.work_packages = [wp(1, updated_at=f"{TO}T13:00:00Z")]
    data = await fetch()
    if fetch is report_data:
        data = data["data"]
    assert included_ids(data) == [1]


@pytest.mark.parametrize(
    "fetch",
    [generate_json, report_data],
    ids=["generate_weekly_report", "get_report_data"],
)
@pytest.mark.parametrize(
    "item,included",
    [
        (wp(1, updated_at=f"{FROM}T00:00:00Z"), True),  # first instant of the range
        (wp(1, updated_at=f"{TO}T23:59:59Z"), True),  # last second of the range
        (wp(1, updated_at="2026-11-09T00:00:00Z"), False),  # next day's midnight
        (wp(1, updated_at="2026-11-01T23:59:59Z"), False),  # day before the range
        (wp(1, created_at=f"{TO}T18:00:00Z"), True),  # created on the last day
        (wp(1, "Closed", updated_at=f"{TO}T22:00:00Z"), True),
        # closed, updated within 30 days before the range end
        (wp(1, "Closed", updated_at="2026-10-09T00:00:00Z"), True),
        (wp(1, "Closed", updated_at="2026-10-08T23:59:59Z"), False),
        (wp(1, "Closed", updated_at="2026-11-09T00:00:01Z"), False),  # after the range
        (wp(1, "Closed", closedOn=f"{TO}T21:00:00Z"), True),
    ],
)
async def test_relevance_range_boundaries(fake, fetch, item, included):
    """The range covers whole days, from FROM 00:00 up to, not including, the day after TO (#90)."""
    fake.work_packages = [item]
    data = await fetch()
    if fetch is report_data:
        data = data["data"]
    assert included_ids(data) == ([1] if included else [])


async def test_relevance_closed_status_from_links(fake):
    """Recently closed items whose status is only in _links are kept (#89)."""
    item = wp(1, "Closed", updated_at="2026-10-19T12:00:00Z")
    del item["_embedded"]["status"]
    fake.work_packages = [item]
    assert included_ids(await generate_json()) == [1]


# --- output -----------------------------------------------------------------


async def test_markdown_report_by_default(fake):
    fake.work_packages = [wp(1, "Done", updated_at="2026-11-04T09:30:00Z")]
    fake.time_entries = collection([numeric_te(1, 3), numeric_te(2, 1, "Testing")])
    report = await weekly_reports.generate_weekly_report.fn(
        project_id=98,
        from_date=FROM,
        to_date=TO,
        sprint_goal="Ship calibration",
        team_name="Optics",
    )
    assert report.startswith("# BÁO CÁO TUẦN")
    assert f"| Từ ngày - Đến ngày | {FROM} - {TO} |" in report
    assert "| Team/Squad | Optics |" in report
    assert "| Sprint Goal | Ship calibration |" in report
    assert "| Product/Module | CS Tasks |" in report
    assert "1. #1 - Work package 1" in report
    assert "**Quy mô team:** 2 người" in report
    assert "**Capacity tuần:** 4.0 person-hours" in report
    assert "⚠️" not in report


@pytest.mark.parametrize("fmt", ["json", "JSON", "Json"])
async def test_json_format_is_case_insensitive(fake, fmt):
    result = await weekly_reports.generate_weekly_report.fn(
        project_id=98, from_date=FROM, to_date=TO, format=fmt
    )
    data = json.loads(result)
    assert data["project"]["id"] == 98
    assert data["relations"] == []
    assert set(data) == {
        "project",
        "metrics",
        "work_packages",
        "time_entries",
        "members",
        "blockers",
        "relations",
    }


@pytest.mark.parametrize("fmt", ["markdown", "html", ""])
async def test_other_formats_render_markdown(fake, fmt):
    result = await weekly_reports.generate_weekly_report.fn(
        project_id=98, from_date=FROM, to_date=TO, format=fmt
    )
    assert result.startswith("# BÁO CÁO TUẦN")


@pytest.mark.parametrize(
    "members,time_entries,expected",
    [
        (
            collection([{"id": 1}], total=3),
            collection([]),
            ["⚠️ Showing 1 of 3 members"],
        ),
        (
            collection([]),
            collection([numeric_te(1, 2)], total=1500),
            [
                "⚠️ Showing 1 of 1500 time entries",
                "Hours in this report are incomplete.",
            ],
        ),
    ],
    ids=["members", "time_entries"],
)
async def test_markdown_truncation_warnings(fake, members, time_entries, expected):
    fake.members, fake.time_entries = members, time_entries
    report = await weekly_reports.generate_weekly_report.fn(
        project_id=98, from_date=FROM, to_date=TO
    )
    assert report.startswith("⚠️")
    head = report.split("# BÁO CÁO TUẦN")[0]
    for text in expected:
        assert text in head


async def test_report_data_metadata(fake, monkeypatch):
    monkeypatch.setattr(
        weekly_reports, "datetime", frozen_datetime(datetime(2026, 11, 9, 8, 0))
    )
    fake.work_packages = [
        wp(1, updated_at="2026-11-04T09:30:00Z"),
        wp(2, updated_at="2025-01-01T00:00:00Z"),
    ]
    fake.time_entries = collection([numeric_te(1, 2.5)])
    result = await report_data()
    assert result["metadata"] == {
        "project_id": 98,
        "from_date": FROM,
        "to_date": TO,
        "generated_at": "2026-11-09T08:00:00",
        "work_packages_count": 1,
        "time_entries_count": 1,
        "members_count": 2,
    }
    assert result["data"]["project"]["name"] == "CS Tasks"
    assert result["data"]["metrics"]["total_hours"] == 2.5
    assert result["data"]["relations"] == []


async def test_report_data_truncation_warnings(fake):
    fake.members = collection([{"id": 1}], total=2)
    fake.time_entries = collection([numeric_te(1, 2)], total=9)
    result = await report_data()
    assert result["metadata"]["warnings"] == [
        "⚠️ Showing 1 of 9 time entries: the list was cut at the safety limit. Hours are incomplete.",
        "⚠️ Showing 1 of 2 members: the list was cut at the safety limit.",
    ]


async def test_report_with_real_time_entries(fake):
    """Logged time (ISO-8601 hours) no longer breaks the whole report (#87)."""
    fake.time_entries = collection(TIME_ENTRIES)
    report = await weekly_reports.generate_weekly_report.fn(
        project_id=98, from_date=FROM, to_date=TO
    )
    assert not report.startswith("❌"), report
    assert "**Capacity tuần:** 3.5 person-hours" in report


# --- recorded OpenProject responses (majors 14-17) ---------------------------


def load_fixture(major, name):
    return json.loads((CONTRACT_FIXTURES / major / f"{name}.json").read_text())["body"]


@pytest.mark.parametrize("major", MAJORS)
async def test_report_with_recorded_responses(fake, major):
    project = load_fixture(major, "project")
    wps = load_fixture(major, "work_packages_collection")["_embedded"]["elements"]
    fake.project, fake.work_packages = project, wps
    created = date.fromisoformat(wps[0]["createdAt"][:10])
    data = await generate_json(
        project_id=project["id"],
        from_date=created.isoformat(),
        to_date=(created + timedelta(days=1)).isoformat(),
    )
    assert data["project"] == {
        "id": project["id"],
        "name": project["name"],
        "description": "",
    }
    # Status "New" comes only from _links.status.title in a collection element
    assert [w["id"] for w in data["work_packages"]["planned"]] == [w["id"] for w in wps]
    assert data["metrics"]["planned_count"] == len(wps)

    report = await weekly_reports.generate_weekly_report.fn(
        project_id=project["id"],
        from_date=created.isoformat(),
        to_date=(created + timedelta(days=1)).isoformat(),
    )
    assert f"| Product/Module | {project['name']} |" in report
    assert f"#{wps[0]['id']}] | {wps[0]['subject']}" in report


@pytest.mark.parametrize("major", MAJORS)
async def test_recorded_work_packages_outside_range_are_dropped(fake, major):
    fake.work_packages = load_fixture(major, "work_packages_collection")["_embedded"][
        "elements"
    ]
    data = await generate_json(from_date="2020-01-06", to_date="2020-01-12")
    assert included_ids(data) == []


# --- this week / last week ---------------------------------------------------


def frozen_datetime(now):
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    return FrozenDatetime


# today -> (this week's Monday, Sunday), (last week's Monday, Sunday)
WEEKS = [
    (
        datetime(2026, 12, 2, 15, 30),
        ("2026-11-30", "2026-12-06"),
        ("2026-11-23", "2026-11-29"),
    ),  # Wed
    (
        datetime(2026, 11, 30, 0, 5),
        ("2026-11-30", "2026-12-06"),
        ("2026-11-23", "2026-11-29"),
    ),  # Mon
    (
        datetime(2026, 12, 6, 23, 59),
        ("2026-11-30", "2026-12-06"),
        ("2026-11-23", "2026-11-29"),
    ),  # Sun
    (
        datetime(2027, 1, 1, 9, 0),
        ("2026-12-28", "2027-01-03"),
        ("2026-12-21", "2026-12-27"),
    ),  # Fri, new year
]


@pytest.mark.parametrize(
    "tool,which",
    [
        (weekly_reports.generate_this_week_report, 1),
        (weekly_reports.generate_last_week_report, 2),
    ],
    ids=["this_week", "last_week"],
)
@pytest.mark.parametrize(
    "week", WEEKS, ids=[w[0].strftime("%a-%Y-%m-%d") for w in WEEKS]
)
async def test_week_shortcuts_use_monday_to_sunday(
    fake, monkeypatch, tool, which, week
):
    monkeypatch.setattr(weekly_reports, "datetime", frozen_datetime(week[0]))
    start, end = week[which]
    report = await tool.fn(project_id=98, team_name="Optics")
    (te_call,) = fake.calls_to("get_time_entries")
    assert json.loads(te_call["filters"])[0]["spentOn"]["values"] == [start, end]
    assert f"| Từ ngày - Đến ngày | {start} - {end} |" in report
    assert "| Team/Squad | Optics |" in report
    assert "| Sprint Goal | N/A |" in report
    assert date.fromisoformat(start).weekday() == 0
    assert date.fromisoformat(end) - date.fromisoformat(start) == timedelta(days=6)


@pytest.mark.parametrize(
    "tool,message",
    [
        (
            weekly_reports.generate_this_week_report,
            "Failed to generate this week's report",
        ),
        (
            weekly_reports.generate_last_week_report,
            "Failed to generate last week's report",
        ),
    ],
    ids=["this_week", "last_week"],
)
async def test_week_shortcuts_report_unexpected_errors(
    fake, monkeypatch, tool, message
):
    class BrokenClock(datetime):
        @classmethod
        def now(cls, tz=None):
            raise OSError("clock unavailable")

    monkeypatch.setattr(weekly_reports, "datetime", BrokenClock)
    with pytest.raises(ToolError, match=r"^Internal error: ") as caught:
        await tool.fn(project_id=98)
    assert str(caught.value) == f"Internal error: {message}: clock unavailable"
    assert fake.calls == []


@pytest.mark.parametrize(
    "tool",
    [
        weekly_reports.generate_this_week_report,
        weekly_reports.generate_last_week_report,
    ],
    ids=["this_week", "last_week"],
)
async def test_week_shortcuts_pass_client_errors_through(fake, monkeypatch, tool):
    monkeypatch.setattr(
        weekly_reports, "datetime", frozen_datetime(datetime(2026, 12, 2))
    )
    fake.fail = RuntimeError("boom")
    with pytest.raises(ToolError, match=r"^Internal error: ") as caught:
        await tool.fn(project_id=98)
    # the inner report's error passes through unchanged, not wrapped twice
    assert str(caught.value) == "Internal error: Failed to generate weekly report: boom"
