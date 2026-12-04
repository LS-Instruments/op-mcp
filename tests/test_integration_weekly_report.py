"""The dates generate_weekly_report shows, against a real OpenProject (#197).

- The Done table dates a closed work package by its last update (OpenProject
  has no closing date), not by its due date.
- A work package without a due date has the ETA "TBD" in every section,
  never today's date.
- A milestone's ETA is its single date.

Each test reads the state back from the server rather than trusting the
tool's answer, and deletes what it created.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_weekly_report.py -m integration -v
"""

import contextlib
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from openproject_mcp.server import get_client
from openproject_mcp.tools.weekly_reports import generate_weekly_report
from openproject_mcp.tools.work_packages import (
    create_work_package,
    delete_work_package,
    update_work_package,
)

pytestmark = pytest.mark.integration


def _wp_id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse a work package id from: {text!r}"
    return int(match.group(1))


@pytest.fixture
async def new_wp(openproject_target):
    """create(subject, **kwargs) -> id via the tool; deletes them afterwards."""
    created: list[int] = []

    async def create(subject: str, **kwargs: Any) -> int:
        kwargs.setdefault("type_id", openproject_target.type_id)
        text = await create_work_package.fn(
            project_id=openproject_target.project_id,
            subject=f"[weekly-report] {subject}",
            **kwargs,
        )
        assert "created successfully" in text.lower(), text
        wp_id = _wp_id(text)
        created.append(wp_id)
        return wp_id

    yield create
    for wp_id in reversed(created):
        with contextlib.suppress(Exception):
            await delete_work_package.fn(wp_id)


async def _status_id(word: str, closed: bool) -> int:
    """A status whose name contains ``word`` (the report sorts by name)."""
    statuses = (await get_client().get_statuses())["_embedded"]["elements"]
    for status in statuses:
        if word in status["name"].lower() and bool(status.get("isClosed")) is closed:
            return int(status["id"])
    pytest.skip(f"no {'closed' if closed else 'open'} status named like {word!r}")


async def _milestone_type(project_id: int) -> int:
    types = await get_client().get_types(project_id)
    for work_type in types["_embedded"]["elements"]:
        if work_type.get("isMilestone"):
            return int(work_type["id"])
    pytest.skip("the scratch project has no milestone type")


def _row(report: str, wp_id: int) -> str:
    """The Section C table row of a work package."""
    delivery = report.split("## C.", 1)[1].split("## D.", 1)[0]
    rows = [line for line in delivery.splitlines() if f" #{wp_id}] |" in line]
    assert len(rows) == 1, delivery
    return rows[0]


async def test_report_dates_closed_dateless_and_milestone(openproject_target, new_wp):
    project_id = openproject_target.project_id
    closed_status = await _status_id("closed", closed=True)
    progress_status = await _status_id("progress", closed=False)

    closed = await new_wp("closed with a future due date", due_date="2027-01-14")
    await update_work_package.fn(work_package_id=closed, status_id=closed_status)
    in_progress = await new_wp("in progress, no dates")
    await update_work_package.fn(work_package_id=in_progress, status_id=progress_status)
    planned = await new_wp("planned, no dates")
    milestone = await new_wp(
        "milestone",
        type_id=await _milestone_type(project_id),
        start_date="2027-01-25",
    )

    client = get_client()
    stored_closed = await client.get_work_package(closed)
    stored_milestone = await client.get_work_package(milestone)
    assert stored_closed["dueDate"] == "2027-01-14", stored_closed
    assert stored_milestone.get("date") == "2027-01-25", stored_milestone
    for wp_id in (in_progress, planned):
        assert (await client.get_work_package(wp_id)).get("dueDate") is None

    # A period around now in UTC, whatever the local time zone.
    now = datetime.now(timezone.utc)
    report = await generate_weekly_report.fn(
        project_id=project_id,
        from_date=(now - timedelta(days=1)).date().isoformat(),
        to_date=(now + timedelta(days=1)).date().isoformat(),
    )

    updated_day = stored_closed["updatedAt"][:10]
    done_row = _row(report, closed)
    assert done_row.split(" | ")[3] == updated_day, done_row
    assert "2027-01-14" not in report  # a due date is not a done date
    assert "| Owner | Updated | Status |" in report

    for wp_id in (in_progress, planned):
        assert _row(report, wp_id).split(" | ")[3] == "TBD", report
    next_week = report.split("## G.", 1)[1].split("## H.", 1)[0]
    planned_line = re.search(rf"#{planned} .*$", next_week, re.MULTILINE)
    if planned_line:  # section G lists the first five planned work packages
        assert planned_line.group(0).endswith("ETA: TBD)"), next_week

    assert _row(report, milestone).split(" | ")[3] == "2027-01-25", report
    milestone_line = re.search(rf"#{milestone} .*$", next_week, re.MULTILINE)
    if milestone_line:
        assert milestone_line.group(0).endswith("ETA: 2027-01-25)"), next_week
