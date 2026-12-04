"""Unit tests for openproject_mcp/tools/weekly_reports.py (generate_weekly_report).

Network-free: the tool module's get_client is replaced by a recording fake.
The report is markdown only (#146); which work packages it covers is read from
what the tool hands to format_weekly_report_markdown.
"""

import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from fixtures.hal import PROJECTS, TIME_ENTRIES, collection

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.server import mcp
from openproject_mcp.tools import weekly_reports
from openproject_mcp.utils.report_formatter import calculate_metrics, group_by_status
from openproject_mcp.utils.tool_docs import EXPERIMENTAL

NOTE = weekly_reports.DEPRECATION_NOTE  # #225: every report starts with it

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


@pytest.fixture
def rendered(monkeypatch):
    """The arguments of every format_weekly_report_markdown call the tool makes."""
    calls = []
    real = weekly_reports.format_weekly_report_markdown

    def spy(**kwargs):
        calls.append(kwargs)
        return real(**kwargs)

    monkeypatch.setattr(weekly_reports, "format_weekly_report_markdown", spy)
    return calls


def freeze_today(monkeypatch, today):
    """Make date.today() in the tool module return `today`."""

    class FrozenDate(date):
        @classmethod
        def today(cls):
            return today

    monkeypatch.setattr(weekly_reports, "date", FrozenDate)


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


async def generate(**kwargs):
    kwargs.setdefault("project_id", 98)
    kwargs.setdefault("from_date", FROM)
    kwargs.setdefault("to_date", TO)
    return await weekly_reports.generate_weekly_report.fn(**kwargs)


async def reported_work_packages(rendered, **kwargs):
    """The work packages the report was built from."""
    await generate(**kwargs)
    (call,) = rendered
    return call["work_packages"]


def ids(work_packages):
    return sorted(w["id"] for w in work_packages)


# --- the tool as clients see it ---------------------------------------------


async def test_tool_is_experimental_and_markdown_only():
    tools = await mcp.get_tools()
    assert not {
        "get_report_data",
        "generate_this_week_report",
        "generate_last_week_report",
    } & set(tools)
    tool = tools["generate_weekly_report"]
    assert EXPERIMENTAL in tool.tags
    properties = tool.parameters["properties"]
    assert "format" not in properties
    assert set(properties) == {
        "project_id",
        "from_date",
        "to_date",
        "weeks_ago",
        "sprint_goal",
        "team_name",
    }
    assert tool.parameters["required"] == ["project_id"]


@pytest.mark.parametrize("weeks_ago", [-1, 53])
async def test_weeks_ago_out_of_range_is_rejected(fake, weeks_ago):
    async with Client(mcp) as client:
        with pytest.raises(ToolError) as caught:
            await client.call_tool(
                "generate_weekly_report", {"project_id": 98, "weeks_ago": weeks_ago}
            )
    assert "weeks_ago" in str(caught.value)
    assert fake.calls == []


async def test_last_week_through_an_mcp_client(fake, monkeypatch):
    freeze_today(monkeypatch, date(2026, 12, 2))
    async with Client(mcp) as client:
        result = await client.call_tool(
            "generate_weekly_report", {"project_id": 98, "weeks_ago": 1}
        )
    text = result.content[0].text
    assert text.startswith(NOTE + "# BÁO CÁO TUẦN")
    assert "| Từ ngày - Đến ngày | 2026-11-23 - 2026-11-29 |" in text


# --- input validation -------------------------------------------------------


@pytest.mark.parametrize(
    "from_date,to_date",
    [("02.11.2026", TO), (FROM, "2026-13-01"), ("", TO), (FROM, "next sunday")],
)
async def test_rejects_bad_date_format(fake, from_date, to_date):
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await generate(from_date=from_date, to_date=to_date)
    assert str(caught.value) == "Invalid input: Invalid date format. Use YYYY-MM-DD"
    assert fake.calls == []


async def test_rejects_reversed_range(fake):
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await generate(from_date=TO, to_date=FROM)
    assert (
        str(caught.value)
        == "Invalid input: from_date must be before or equal to to_date"
    )
    assert fake.calls == []


@pytest.mark.parametrize(
    "dates",
    [{"from_date": FROM}, {"to_date": TO}, {"from_date": FROM, "weeks_ago": 1}],
    ids=["only_from", "only_to", "only_from_with_weeks_ago"],
)
async def test_only_one_date_is_invalid_input(fake, dates):
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await weekly_reports.generate_weekly_report.fn(project_id=98, **dates)
    assert (
        str(caught.value)
        == "Invalid input: Pass both from_date and to_date, or neither"
    )
    assert fake.calls == []


async def test_single_day_range_is_allowed(fake):
    result = await generate(from_date=FROM, to_date=FROM)
    assert result.startswith(NOTE + "# BÁO CÁO TUẦN")


@pytest.mark.parametrize(
    "error,expected",
    [
        (
            OpenProjectAPIError(404, "project not found"),
            "Not found: Failed to generate weekly report: project not found",
        ),
        (
            RuntimeError("boom"),
            "Internal error: Failed to generate weekly report: boom",
        ),
    ],
    ids=["api_error", "unexpected"],
)
@pytest.mark.parametrize(
    "period",
    [{"from_date": FROM, "to_date": TO}, {"weeks_ago": 1}],
    ids=["dates", "weeks_ago"],
)
async def test_client_errors_become_tool_errors(
    fake, monkeypatch, error, expected, period
):
    freeze_today(monkeypatch, date(2026, 12, 2))
    fake.fail = error
    with pytest.raises(ToolError) as caught:
        await weekly_reports.generate_weekly_report.fn(project_id=98, **period)
    # one category prefix and one "Failed to ..." prefix, not wrapped twice
    assert str(caught.value) == expected


# --- what is asked of OpenProject -------------------------------------------


async def test_client_calls(fake):
    await generate()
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


async def test_fetches_every_work_package_page(fake, rendered):
    fake.work_packages = [
        wp(i, updated_at="2026-11-04T10:00:00Z") for i in range(1, 1102)
    ]
    work_packages = await reported_work_packages(rendered)
    assert [c["offset"] for c in fake.calls_to("get_work_packages")] == [1, 2, 3]
    assert len(work_packages) == 1101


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
    "case,item,included", RELEVANCE_CASES, ids=[c[0] for c in RELEVANCE_CASES]
)
async def test_relevance_filter(fake, rendered, case, item, included):
    fake.work_packages = [item]
    assert ids(await reported_work_packages(rendered)) == ([1] if included else [])


async def test_relevance_filter_keeps_relevant_subset(fake, rendered):
    fake.work_packages = [
        wp(1, updated_at="2026-11-03T10:00:00Z"),
        wp(2, updated_at="2026-06-01T10:00:00Z"),
        wp(3, "Closed", updated_at="2026-10-20T10:00:00Z"),
        wp(4, "New", created_at="2026-11-06T10:00:00Z"),
    ]
    work_packages = await reported_work_packages(rendered)
    assert ids(work_packages) == [1, 3, 4]
    groups = group_by_status(work_packages)
    assert ids(groups["done"]) == [3]
    assert ids(groups["planned"]) == [4]


async def test_relevance_includes_whole_last_day(fake, rendered):
    """Work updated during the last day of the range is in the report (#90)."""
    fake.work_packages = [wp(1, updated_at=f"{TO}T13:00:00Z")]
    assert ids(await reported_work_packages(rendered)) == [1]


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
async def test_relevance_range_boundaries(fake, rendered, item, included):
    """The range covers whole days, from FROM 00:00 up to, not including, the day after TO (#90)."""
    fake.work_packages = [item]
    assert ids(await reported_work_packages(rendered)) == ([1] if included else [])


async def test_relevance_closed_status_from_links(fake, rendered):
    """Recently closed items whose status is only in _links are kept (#89)."""
    item = wp(1, "Closed", updated_at="2026-10-19T12:00:00Z")
    del item["_embedded"]["status"]
    fake.work_packages = [item]
    assert ids(await reported_work_packages(rendered)) == [1]


# --- output -----------------------------------------------------------------


async def test_markdown_report(fake):
    fake.work_packages = [wp(1, "Done", updated_at="2026-11-04T09:30:00Z")]
    fake.time_entries = collection([numeric_te(1, 3), numeric_te(2, 1, "Testing")])
    report = await generate(sprint_goal="Ship calibration", team_name="Optics")
    assert report.startswith(NOTE + "# BÁO CÁO TUẦN")
    assert f"| Từ ngày - Đến ngày | {FROM} - {TO} |" in report
    assert "| Team/Squad | Optics |" in report
    assert "| Sprint Goal | Ship calibration |" in report
    assert "| Product/Module | CS Tasks |" in report
    assert "1. #1 - Work package 1" in report
    assert "**Quy mô team:** 2 người" in report
    assert "**Capacity tuần:** 4.0 person-hours" in report
    assert "⚠️" not in report.removeprefix(NOTE)


async def test_report_gets_no_relations(fake, rendered):
    await generate()
    (call,) = rendered
    assert call["relations"] == []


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
    report = await generate()
    assert report.startswith(NOTE + "⚠️")
    head = report.split("# BÁO CÁO TUẦN")[0]
    for text in expected:
        assert text in head


async def test_both_truncation_warnings_come_first(fake):
    fake.members = collection([{"id": 1}], total=2)
    fake.time_entries = collection([numeric_te(1, 2)], total=9)
    report = await generate()
    head = report.split("# BÁO CÁO TUẦN")[0]
    assert head.index("Showing 1 of 9 time entries") < head.index(
        "Showing 1 of 2 members"
    )


async def test_report_with_real_time_entries(fake):
    """Logged time (ISO-8601 hours) no longer breaks the whole report (#87)."""
    fake.time_entries = collection(TIME_ENTRIES)
    report = await generate()
    assert report.startswith(NOTE + "# BÁO CÁO TUẦN"), report
    assert "**Capacity tuần:** 3.5 person-hours" in report


# --- recorded OpenProject responses (majors 14-17) ---------------------------


def load_fixture(major, name):
    return json.loads((CONTRACT_FIXTURES / major / f"{name}.json").read_text())["body"]


@pytest.mark.parametrize("major", MAJORS)
async def test_report_with_recorded_responses(fake, rendered, major):
    project = load_fixture(major, "project")
    wps = load_fixture(major, "work_packages_collection")["_embedded"]["elements"]
    fake.project, fake.work_packages = project, wps
    created = date.fromisoformat(wps[0]["createdAt"][:10])
    report = await generate(
        project_id=project["id"],
        from_date=created.isoformat(),
        to_date=(created + timedelta(days=1)).isoformat(),
    )
    (call,) = rendered
    assert call["project"] is project
    # Status "New" comes only from _links.status.title in a collection element
    assert ids(group_by_status(call["work_packages"])["planned"]) == ids(wps)
    assert calculate_metrics(call["work_packages"], [])["planned_count"] == len(wps)
    assert f"| Product/Module | {project['name']} |" in report
    assert f"| Project ID | #{project['id']} |" in report
    assert f"#{wps[0]['id']}] | {wps[0]['subject']}" in report


@pytest.mark.parametrize("major", MAJORS)
async def test_recorded_work_packages_outside_range_are_dropped(fake, rendered, major):
    fake.work_packages = load_fixture(major, "work_packages_collection")["_embedded"][
        "elements"
    ]
    work_packages = await reported_work_packages(
        rendered, from_date="2020-01-06", to_date="2020-01-12"
    )
    assert work_packages == []


# --- weeks_ago: a Monday-Sunday week -----------------------------------------

# today -> (this week's Monday, Sunday), (last week's Monday, Sunday)
WEEKS = [
    (date(2026, 12, 2), ("2026-11-30", "2026-12-06"), ("2026-11-23", "2026-11-29")),
    (date(2026, 11, 30), ("2026-11-30", "2026-12-06"), ("2026-11-23", "2026-11-29")),
    (date(2026, 12, 6), ("2026-11-30", "2026-12-06"), ("2026-11-23", "2026-11-29")),
    (date(2027, 1, 1), ("2026-12-28", "2027-01-03"), ("2026-12-21", "2026-12-27")),
]


@pytest.mark.parametrize(
    "weeks_ago,which", [(0, 1), (1, 2)], ids=["this_week", "last_week"]
)
@pytest.mark.parametrize(
    "week", WEEKS, ids=[w[0].strftime("%a-%Y-%m-%d") for w in WEEKS]
)
async def test_weeks_ago_uses_monday_to_sunday(
    fake, monkeypatch, weeks_ago, which, week
):
    freeze_today(monkeypatch, week[0])
    start, end = week[which]
    report = await weekly_reports.generate_weekly_report.fn(
        project_id=98, weeks_ago=weeks_ago, team_name="Optics"
    )
    (te_call,) = fake.calls_to("get_time_entries")
    assert json.loads(te_call["filters"])[0]["spentOn"]["values"] == [start, end]
    assert f"| Từ ngày - Đến ngày | {start} - {end} |" in report
    assert "| Team/Squad | Optics |" in report
    assert "| Sprint Goal | N/A |" in report
    assert date.fromisoformat(start).weekday() == 0
    assert date.fromisoformat(end) - date.fromisoformat(start) == timedelta(days=6)


async def test_this_week_is_the_default(fake, monkeypatch):
    freeze_today(monkeypatch, date(2026, 12, 2))
    report = await weekly_reports.generate_weekly_report.fn(project_id=98)
    assert "| Từ ngày - Đến ngày | 2026-11-30 - 2026-12-06 |" in report


async def test_weeks_ago_counts_back_whole_weeks(fake, monkeypatch):
    freeze_today(monkeypatch, date(2026, 12, 2))
    report = await weekly_reports.generate_weekly_report.fn(project_id=98, weeks_ago=52)
    assert "| Từ ngày - Đến ngày | 2025-12-01 - 2025-12-07 |" in report


async def test_dates_win_over_weeks_ago(fake, monkeypatch):
    freeze_today(monkeypatch, date(2026, 12, 2))
    report = await generate(weeks_ago=3)
    assert f"| Từ ngày - Đến ngày | {FROM} - {TO} |" in report


async def test_deprecation_is_announced_in_description_and_output():
    """#225: the tool is removed in 1.1.0 (#224); clients learn it from both."""
    tool = (await mcp.get_tools())["generate_weekly_report"]
    assert (tool.description or "").startswith("Experimental and deprecated")
    assert "removed in op-mcp 1.1.0" in (tool.description or "")
    assert NOTE.startswith("> ⚠️ **Deprecated:**")
    assert "1.1.0" in NOTE
