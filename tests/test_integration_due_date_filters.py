"""Gated live check: list_work_packages' date filters against a real OpenProject (#95, #140).

Skipped by default. CI runs it on every supported major:

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_due_date_filters.py -v

It creates open work packages due before 2000, yesterday, today, tomorrow, in
two days and after 2099, then checks which of them each filter returns:
"overdue" means due before today (not today), due_within_days runs from today
to today + N with both ends included (and gives way to overdue_only), and the
open-ended due_before / due_after ranges reach past the old 2000-01-01 /
2099-12-31 cut-offs. created_within_days finds what was just created. Cleans up
what it creates.
"""

import re
import secrets
from datetime import date, datetime, timedelta, timezone

import pytest

from openproject_mcp.server import get_client
from openproject_mcp.tools.work_packages import (
    create_work_package,
    delete_work_package,
    list_work_packages,
)

pytestmark = pytest.mark.integration


def _wp_id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse work package id from: {text!r}"
    return int(match.group(1))


def _listed(text: str, marker: str) -> set:
    """Which of our work packages ("<marker> <label>") a listing shows."""
    return set(re.findall(rf"{marker} ([a-z0-9-]+)", text))


async def _set_due(wp_id: int, due_date: str) -> None:
    """Set an exact due date, even on a weekend.

    By default OpenProject moves a date off a non-working day (a Sunday due
    date becomes Monday), which would make these boundary checks depend on the
    weekday they run on.
    """
    client = get_client()
    wp = await client._request("GET", f"/work_packages/{wp_id}")
    saved = await client._request(
        "PATCH",
        f"/work_packages/{wp_id}",
        {
            "lockVersion": wp["lockVersion"],
            "ignoreNonWorkingDays": True,
            "dueDate": due_date,
        },
    )
    assert saved.get("dueDate") == due_date, saved


async def test_due_date_and_created_filters(openproject_target):
    # The disposable server and CI run in UTC; "<t-" is relative to the server,
    # and due_within_days counts from the MCP server's today.
    today = datetime.now(timezone.utc).date()
    if date.today() != today:
        pytest.skip("this machine's date differs from the server's (near midnight)")
    due = {
        "before-2000": "1999-06-01",
        "yesterday": (today - timedelta(days=1)).isoformat(),
        "today": today.isoformat(),
        "tomorrow": (today + timedelta(days=1)).isoformat(),
        "in-2-days": (today + timedelta(days=2)).isoformat(),
        "after-2099": "2100-03-01",
    }
    marker = f"due-filter-{secrets.token_hex(3)}"
    pid, tid = openproject_target.project_id, openproject_target.type_id
    created = []

    async def listed(**filters) -> set:
        text = await list_work_packages.fn(project_id=pid, page_size=100, **filters)
        return _listed(text, marker)

    try:
        for label, due_date in due.items():
            text = await create_work_package.fn(
                project_id=pid,
                subject=f"{marker} {label}",
                type_id=tid,
            )
            assert "created successfully" in text.lower(), text
            created.append(_wp_id(text))
            await _set_due(created[-1], due_date)

        overdue = {"before-2000", "yesterday"}
        assert await listed(overdue_only=True) == overdue
        # overdue_only wins over due_within_days and due_before/due_after.
        assert (
            await listed(overdue_only=True, due_within_days=1, due_after=due["today"])
            == overdue
        )

        assert await listed(due_within_days=0) == {"today"}
        assert await listed(due_within_days=1) == {"today", "tomorrow"}
        # due_within_days wins over due_before/due_after.
        assert await listed(due_within_days=1, due_before=due["yesterday"]) == {
            "today",
            "tomorrow",
        }

        assert await listed(due_before=due["today"]) == {
            "before-2000",
            "yesterday",
            "today",
        }
        assert await listed(due_after=due["today"]) == {
            "today",
            "tomorrow",
            "in-2-days",
            "after-2099",
        }

        # Everything here was created just now.
        assert await listed(created_within_days=1) == set(due)
        # created_within_days wins over created_after.
        assert await listed(created_within_days=1, created_after="2999-01-01") == set(
            due
        )
        assert await listed(created_after="2999-01-01") == set()
    finally:
        for wp_id in created:
            await delete_work_package.fn(work_package_id=wp_id)
