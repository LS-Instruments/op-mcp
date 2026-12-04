"""Unit tests for openproject_mcp/utils/report_formatter.py (weekly report building blocks).

Network-free: the formatter only takes already-fetched HAL dicts.
"""

import pytest
from fixtures.hal import PROJECTS, WORK_PACKAGES

from openproject_mcp.utils.report_formatter import (
    calculate_metrics,
    detect_blockers,
    format_weekly_report_markdown,
    format_work_package_row,
    group_by_status,
)

PROJECT = PROJECTS[0]  # id 98, "CS Tasks"


def make_wp(
    wp_id,
    status="New",
    type_name="Task",
    subject=None,
    assignee=None,
    due_date="2026-11-20",
    updated_at="2026-11-18T13:06:23Z",
    links_status=None,
):
    """A work package shaped like OpenProject's HAL response."""
    embedded = {"type": {"name": type_name}}
    if status is not None:
        embedded["status"] = {"name": status}
    if assignee is not None:
        embedded["assignee"] = {"name": assignee}
    wp = {
        "id": wp_id,
        "subject": subject if subject is not None else f"Work package {wp_id}",
        "dueDate": due_date,
        "updatedAt": updated_at,
        "_embedded": embedded,
        "_links": {},
    }
    if links_status is not None:
        wp["_links"]["status"] = {"href": "/api/v3/statuses/1", "title": links_status}
    return wp


def make_milestone(wp_id, day, status="New"):
    """A milestone as a collection element: a single ``date``, no
    startDate/dueDate, names only in ``_links`` (#89)."""
    return {
        "id": wp_id,
        "subject": f"Milestone {wp_id}",
        "date": day,
        "updatedAt": "2026-12-02T09:30:00Z",
        "_links": {
            "type": {"href": "/api/v3/types/2", "title": "Milestone"},
            "status": {"href": "/api/v3/statuses/1", "title": status},
            "assignee": {"href": None},
        },
    }


def make_te(hours, activity):
    return {"hours": hours, "_embedded": {"activity": {"name": activity}}}


STATUS_CATEGORIES = [
    ("Closed", "done"),
    ("Done", "done"),
    ("Resolved", "done"),
    ("Completed", "done"),
    ("Finished", "done"),
    ("In progress", "in_progress"),
    ("In development", "in_progress"),
    ("Implementing", "in_progress"),
    ("Blocked", "blocked"),
    ("New", "planned"),
    ("Open", "planned"),
    ("Specified", "planned"),
    ("To do", "planned"),
    ("On hold", "planned"),  # unknown names fall back to planned
    ("", "planned"),
    ("Unknown", "planned"),
]


# --- calculate_metrics ------------------------------------------------------


@pytest.mark.parametrize("status,category", STATUS_CATEGORIES)
def test_metrics_classify_status(status, category):
    metrics = calculate_metrics([make_wp(1, status=status)], [])
    counts = {
        key: metrics[f"{key}_count"]
        for key in ("done", "in_progress", "planned", "blocked")
    }
    assert counts == {key: int(key == category) for key in counts}
    assert metrics["total_wps"] == 1


@pytest.mark.parametrize("status", ["Rejected", "Cancelled"])
def test_metrics_count_de_scoped_as_planned(status):
    # Metrics have no de-scoped bucket: these land in planned.
    metrics = calculate_metrics([make_wp(1, status=status)], [])
    assert metrics["planned_count"] == 1


@pytest.mark.parametrize(
    "links_title,key",
    [
        ("Closed", "done_count"),
        ("In progress", "in_progress_count"),
        ("", "planned_count"),
    ],
)
def test_metrics_fall_back_to_links_status(links_title, key):
    wp = make_wp(1, status=None, links_status=links_title)
    assert calculate_metrics([wp], [])[key] == 1


def test_metrics_status_unknown_uses_links_title():
    wp = make_wp(1, status="Unknown", links_status="Done")
    assert calculate_metrics([wp], [])["done_count"] == 1


@pytest.mark.parametrize(
    "type_name,bug,feature",
    [
        ("Bug", 1, 0),
        ("Defect", 1, 0),
        ("Feature", 0, 1),
        ("User story", 0, 1),
        ("Task", 0, 1),
        ("Milestone", 0, 0),
        ("", 0, 0),
    ],
)
def test_metrics_count_types(type_name, bug, feature):
    metrics = calculate_metrics([make_wp(1, type_name=type_name)], [])
    assert (metrics["bug_count"], metrics["feature_count"]) == (bug, feature)


@pytest.mark.parametrize(
    "activity,bucket",
    [
        ("Development", "dev_hours"),
        ("Implementation", "dev_hours"),
        ("Testing", "qa_hours"),
        ("QA", "qa_hours"),
        ("Management", "management_hours"),
        ("Meeting", "management_hours"),
        ("Support", None),
    ],
)
def test_metrics_split_hours_by_activity(activity, bucket):
    metrics = calculate_metrics([], [make_te(2.5, activity)])
    assert metrics["total_hours"] == 2.5
    for key in ("dev_hours", "qa_hours", "management_hours"):
        assert metrics[key] == (2.5 if key == bucket else 0.0)


def test_metrics_sum_numeric_hours():
    entries = [make_te(1.5, "Development"), make_te("2", "Development"), {"hours": 3}]
    metrics = calculate_metrics([], entries)
    assert metrics["total_hours"] == 6.5
    assert metrics["dev_hours"] == 3.5


def test_metrics_empty_input():
    metrics = calculate_metrics([], [])
    assert metrics["total_wps"] == 0
    assert metrics["total_hours"] == 0.0
    assert sum(v for k, v in metrics.items() if k.endswith("_count")) == 0


def test_metrics_parse_iso8601_hours():
    """OpenProject sends hours as ISO-8601 durations, not numbers (#87)."""
    metrics = calculate_metrics(
        [], [make_te("PT1H30M", "Development"), make_te("PT2H", "Testing")]
    )
    assert metrics["total_hours"] == 3.5
    assert metrics["dev_hours"] == 1.5
    assert metrics["qa_hours"] == 2.0


# --- group_by_status --------------------------------------------------------


@pytest.mark.parametrize(
    "status,category",
    STATUS_CATEGORIES + [("Rejected", "de_scoped"), ("Cancelled", "de_scoped")],
)
def test_group_by_status(status, category):
    groups = group_by_status([make_wp(7, status=status)])
    assert set(groups) == {
        "done",
        "in_progress",
        "planned",
        "blocked",
        "de_scoped",
        "other",
    }
    assert {k: [wp["id"] for wp in v] for k, v in groups.items()} == {
        k: ([7] if k == category else []) for k in groups
    }


def test_group_by_status_uses_links_fallback_and_keeps_order():
    wps = [
        make_wp(1, status=None, links_status="Closed"),
        make_wp(2, status="In progress"),
        make_wp(3, status="Done"),
        make_wp(4, status=None),  # no status anywhere -> planned
    ]
    groups = group_by_status(wps)
    assert [wp["id"] for wp in groups["done"]] == [1, 3]
    assert [wp["id"] for wp in groups["in_progress"]] == [2]
    assert [wp["id"] for wp in groups["planned"]] == [4]


def test_group_by_status_with_hal_fixture():
    groups = group_by_status(WORK_PACKAGES)
    assert [wp["id"] for wp in groups["in_progress"]] == [101]
    assert [wp["id"] for wp in groups["planned"]] == [102]


# --- detect_blockers --------------------------------------------------------


def test_detect_blockers_reports_blocked_only():
    wps = [
        make_wp(
            1, status="Blocked", subject="Waiting for parts", assignee="Ada Lovelace"
        ),
        make_wp(2, status="In progress"),
        make_wp(3, status="Blocked by vendor"),
    ]
    blockers = detect_blockers(wps)
    assert blockers == [
        {
            "id": 1,
            "subject": "Waiting for parts",
            "assignee": "Ada Lovelace",
            "status": "Blocked",
            "reason": "Status marked as blocked",
        },
        {
            "id": 3,
            "subject": "Work package 3",
            "assignee": "Unassigned",
            "status": "Blocked by vendor",
            "reason": "Status marked as blocked",
        },
    ]


def test_detect_blockers_none():
    assert detect_blockers(WORK_PACKAGES, relations=[]) == []


def test_detect_blockers_uses_links_status_like_grouping():
    """A collection element carries its status only in _links (#89)."""
    wp = make_wp(1, status=None, links_status="Blocked")
    assert len(group_by_status([wp])["blocked"]) == 1
    assert [b["id"] for b in detect_blockers([wp])] == [1]


# --- format_work_package_row ------------------------------------------------


def test_row_full_fields():
    row = format_work_package_row(WORK_PACKAGES[0])
    assert (
        row
        == "| [Task #101] | Calibrate laser module | Ada Lovelace | 2026-11-20 | In progress |"
    )


def test_row_truncates_subject_to_50_chars():
    row = format_work_package_row(make_wp(1, subject="x" * 80))
    assert f"| {'x' * 50} |" in row
    assert "x" * 51 not in row


@pytest.mark.parametrize(
    "due_date,updated_at,expected",
    [
        ("2026-11-20", "2026-11-18T13:06:23Z", "2026-11-20"),
        # No due date: TBD, never the last update standing in as ETA (#197)
        (None, "2026-11-18T13:06:23Z", "TBD"),
        (None, "", "TBD"),
    ],
)
def test_row_eta_column(due_date, updated_at, expected):
    row = format_work_package_row(make_wp(1, due_date=due_date, updated_at=updated_at))
    assert row.split(" | ")[3] == expected


@pytest.mark.parametrize(
    "due_date,updated_at,expected",
    [
        # The Done table dates by the last update, not the due date (#197)
        ("2027-01-14", "2026-12-02T09:30:00Z", "2026-12-02"),
        (None, "2026-11-18T13:06:23Z", "2026-11-18"),
        ("2027-01-14", "not a date", "N/A"),
        ("2027-01-14", "", "N/A"),
        ("2027-01-14", None, "N/A"),
    ],
)
def test_row_done_date_column(due_date, updated_at, expected):
    wp = make_wp(1, status="Closed", due_date=due_date, updated_at=updated_at)
    assert format_work_package_row(wp, done=True).split(" | ")[3] == expected


def test_row_milestone_eta_is_its_date():
    # A milestone has a single "date" and no dueDate (#174, #197)
    row = format_work_package_row(make_milestone(1, "2027-01-25"))
    assert row == "| [Milestone #1] | Milestone 1 | Unassigned | 2027-01-25 | New |"


def test_row_milestone_without_date_is_tbd():
    assert "| TBD |" in format_work_package_row(make_milestone(1, None))


def test_row_defaults_for_missing_fields():
    row = format_work_package_row({})
    assert row == "| [Task #N/A] | No subject | Unassigned | TBD | Unknown |"
    done = format_work_package_row({}, done=True)
    assert done == "| [Task #N/A] | No subject | Unassigned | N/A | Unknown |"


def test_row_null_assignee_is_unassigned():
    wp = make_wp(1)
    wp["_embedded"]["assignee"] = None
    assert "| Unassigned |" in format_work_package_row(wp)


# --- format_weekly_report_markdown ------------------------------------------


def render(work_packages=(), time_entries=(), members=(), **kwargs):
    return format_weekly_report_markdown(
        project=PROJECT,
        work_packages=list(work_packages),
        time_entries=list(time_entries),
        members=list(members),
        from_date=kwargs.pop("from_date", "2026-11-02"),
        to_date=kwargs.pop("to_date", "2026-11-08"),
        **kwargs,
    )


def test_markdown_general_information():
    report = render(sprint_goal="Ship calibration", team_name="Optics")
    assert report.startswith("# BÁO CÁO TUẦN - AGILE SCRUM")
    assert "| Từ ngày - Đến ngày | 2026-11-02 - 2026-11-08 |" in report
    assert "| Team/Squad | Optics |" in report
    assert "| Product/Module | CS Tasks |" in report
    assert "| Project ID | #98 |" in report
    assert "| Sprint Goal | Ship calibration |" in report
    sections = [line for line in report.splitlines() if line.startswith("## ")]
    assert [s.split(".")[0] for s in sections[:8]] == [f"## {c}" for c in "ABCDEFGH"]


def test_markdown_defaults_when_optional_info_missing():
    report = format_weekly_report_markdown({}, [], [], [], "2026-11-02", "2026-11-08")
    assert "| Team/Squad | N/A |" in report
    assert "| Product/Module | N/A |" in report
    assert "| Project ID | #N/A |" in report
    assert "| Sprint Goal | N/A |" in report


@pytest.mark.parametrize(
    "statuses,expected",
    [
        (["Blocked", "Done", "Done"], "🔴 Off track"),
        (["In progress", "In progress", "Done"], "🟡 At risk"),
        (["Done", "In progress"], "🟢 On track"),
        ([], "🟢 On track"),
    ],
)
def test_markdown_health_indicator(statuses, expected):
    report = render([make_wp(i, status=s) for i, s in enumerate(statuses, 1)])
    assert f"**Tiến độ so với Sprint Goal:** {expected}" in report
    assert f"**Status:** {expected}" in report


def test_markdown_empty_report():
    report = render()
    assert "- Chưa có work package nào hoàn thành" in report
    assert "**Vướng mắc lớn nhất:** Không có" in report
    assert "_Không có work package nào hoàn thành trong tuần._" in report
    assert "_Không có work package đang in progress._" in report
    assert "_Không có work package planned._" in report
    assert "De-scoped" not in report
    assert "Phân bổ theo loại việc" not in report
    assert "_Không có impediments._" in report
    assert "_(Cần lập kế hoạch)_" in report
    assert "**Quy mô team:** 0 người" in report
    assert "**Hours logged:** 0.0h" in report


def test_markdown_top_three_deliverables():
    done = [
        make_wp(i, status="Closed", subject=f"Deliverable {i}") for i in range(1, 6)
    ]
    report = render(done)
    assert "1. #1 - Deliverable 1" in report
    assert "3. #3 - Deliverable 3" in report
    assert "4. #4 - Deliverable 4" not in report
    # ...but every done item is in the Done table
    assert sum("| Deliverable" in line for line in report.splitlines()) == 5
    assert "**Done:** 5 work packages" in report


def test_markdown_tables_per_status():
    wps = [
        make_wp(1, status="Done", subject="Finished thing"),
        make_wp(2, status="In progress", subject="Ongoing thing"),
        make_wp(3, status="New", subject="Future thing"),
    ]
    report = render(wps)
    done_section = report.split("### 1)")[1].split("### 2)")[0]
    progress_section = report.split("### 2)")[1].split("### 3)")[0]
    planned_section = report.split("### 3)")[1].split("## D.")[0]
    assert "[Task #1] | Finished thing" in done_section
    assert "[Task #2] | Ongoing thing" in progress_section
    assert "[Task #3] | Future thing" in planned_section
    assert "**In progress:** 1 work packages" in report
    assert "**Planned:** 1 work packages" in report


def test_markdown_de_scoped_section():
    report = render([make_wp(9, status="Rejected", subject="y" * 60)])
    assert "### 4) Công việc bị dừng/đổi ưu tiên (De-scoped)" in report
    assert f"| #9 {'y' * 40} | _(Cần cập nhật)_ | Rejected |" in report


def test_markdown_appendix_status_is_the_project_health_not_a_work_package():
    """#217: the De-scoped table used to overwrite the health indicator."""
    report = render([make_wp(9, status="Rejected")])
    section_b = report.split("## B.")[1].split("## C.")[0]
    health = next(
        h for h in ("🔴 Off track", "🟡 At risk", "🟢 On track") if h in section_b
    )
    assert f"**Status:** {health}" in report
    assert "**Status:** Rejected" not in report


def test_markdown_blockers_section():
    wps = [
        make_wp(
            5, status="Blocked", subject="Waiting for parts", assignee="Alan Turing"
        )
    ]
    report = render(wps)
    assert "**Vướng mắc lớn nhất:** 1 work package đang bị blocked" in report
    assert "| #5 Waiting for parts | H | Alan Turing | Blocked |" in report
    assert "**Main blockers:** 1 blocked items" in report


def test_markdown_time_distribution():
    entries = [
        make_te(6, "Development"),
        make_te(2, "Testing"),
        make_te(1, "Meeting"),
        make_te(1, "Support"),
    ]
    report = render(time_entries=entries, members=[{"id": 1}, {"id": 2}, {"id": 3}])
    assert "**Quy mô team:** 3 người" in report
    assert "**Capacity tuần:** 10.0 person-hours" in report
    assert "| Development | 6.0 | 60.0% |" in report
    assert "| QA/Testing | 2.0 | 20.0% |" in report
    assert "| Management | 1.0 | 10.0% |" in report
    assert "**Hours logged:** 10.0h" in report


def test_markdown_bug_count():
    wps = [make_wp(1, type_name="Bug"), make_wp(2, type_name="Defect"), make_wp(3)]
    assert "**Bug phát sinh tuần:** 2" in render(wps)


def test_markdown_next_week_priorities_top_five():
    planned = [
        make_wp(
            i,
            status="New",
            subject=f"Plan {i}",
            assignee="Ada Lovelace",
            due_date=f"2026-11-1{i}",
        )
        for i in range(1, 8)
    ]
    report = render(planned)
    next_week = report.split("## G.")[1].split("## H.")[0]
    assert "1. #1 Plan 1 (Ada Lovelace - ETA: 2026-11-11)" in next_week
    assert "5. #5 Plan 5" in next_week
    assert "#6 Plan 6" not in next_week


def test_markdown_next_week_defaults():
    wp = make_wp(1, status="New")
    del wp["dueDate"]
    report = render([wp])
    assert "1. #1 Work package 1 (Unassigned - ETA: TBD)" in report


def test_markdown_next_week_null_due_date_is_tbd():
    report = render([make_wp(1, status="New", due_date=None)])
    assert "ETA: None" not in report
    assert "ETA: TBD" in report


def test_markdown_dates_milestone_dateless_and_closed():
    """#197: the end-to-end run's project, as the report sees it."""
    closed = make_wp(
        1,
        status="Closed",
        subject="A1 - Requirements",
        due_date="2027-01-14",
        updated_at="2026-12-02T09:30:00Z",
    )
    in_progress = make_wp(
        2,
        status="In progress",
        subject="B1 - Build",
        due_date=None,
        updated_at="2026-12-02T10:00:00Z",
    )
    planned = make_wp(
        3,
        status="New",
        subject="B2 - Test",
        due_date=None,
        updated_at="2026-12-02T10:00:00Z",
    )
    milestone = make_milestone(4, "2027-01-25")
    report = render([closed, in_progress, planned, milestone])
    delivery = report.split("## C.")[1].split("## D.")[0]
    next_week = report.split("## G.")[1].split("## H.")[0]

    # Done: the day it was last updated (closed), under an honest heading
    assert "| Ticket/Story | Mô tả ngắn | Owner | Updated | Status |" in delivery
    assert "| [Task #1] | A1 - Requirements | Unassigned | 2026-12-02 | Closed |" in (
        delivery
    )
    assert "2027-01-14" not in report  # its due date is not a done date
    # No due date: TBD in section C and in section G alike, never today
    assert "| [Task #2] | B1 - Build | Unassigned | TBD | In progress |" in delivery
    assert "| [Task #3] | B2 - Test | Unassigned | TBD | New |" in delivery
    assert "#3 B2 - Test (Unassigned - ETA: TBD)" in next_week
    # Milestone: its single date, in both sections
    assert "| [Milestone #4] | Milestone 4 | Unassigned | 2027-01-25 | New |" in (
        delivery
    )
    assert "#4 Milestone 4 (Unassigned - ETA: 2027-01-25)" in next_week
    assert "N/A |" not in delivery


def test_markdown_with_hal_fixture():
    report = render(WORK_PACKAGES, team_name="CS")
    assert (
        "[Task #101] | Calibrate laser module | Ada Lovelace | 2026-11-20 | In progress |"
        in report
    )
    assert "🟡 At risk" in report  # 0 done < 1 in progress


# --- format_report_data_json ------------------------------------------------
