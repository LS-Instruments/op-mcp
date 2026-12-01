"""Gated live check: overdue and due-date filters against a real OpenProject (#95).

Skipped by default. CI runs it on every supported major:

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_due_date_filters.py -v

It creates open work packages due before 2000, yesterday, today and tomorrow,
then checks which of them each filter returns: "overdue" means due before
today (not today), and the open-ended due_before / due_after ranges reach past
the old 2000-01-01 / 2099-12-31 cut-offs. Cleans up what it creates.
"""

import re
import secrets
from datetime import datetime, timedelta, timezone

import pytest

from openproject_mcp.tools.work_packages import (
    create_work_package,
    delete_work_package,
    list_overdue_work_packages,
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


async def test_overdue_and_open_ended_due_date_filters(openproject_target):
    # The disposable server and CI run in UTC; "<t-" is relative to the server.
    today = datetime.now(timezone.utc).date()
    due = {
        "before-2000": "1999-06-01",
        "yesterday": (today - timedelta(days=1)).isoformat(),
        "today": today.isoformat(),
        "tomorrow": (today + timedelta(days=1)).isoformat(),
        "after-2099": "2100-03-01",
    }
    marker = f"due-filter-{secrets.token_hex(3)}"
    pid, tid = openproject_target.project_id, openproject_target.type_id
    created = []
    try:
        for label, due_date in due.items():
            text = await create_work_package.fn(
                project_id=pid,
                subject=f"{marker} {label}",
                type_id=tid,
                due_date=due_date,
            )
            assert "created successfully" in text.lower(), text
            created.append(_wp_id(text))

        overdue = await list_work_packages.fn(
            project_id=pid, overdue_only=True, page_size=100
        )
        assert _listed(overdue, marker) == {"before-2000", "yesterday"}, overdue

        overdue_tool = await list_overdue_work_packages.fn(
            project_id=pid, page_size=100
        )
        assert _listed(overdue_tool, marker) == {"before-2000", "yesterday"}, (
            overdue_tool
        )

        before = await list_work_packages.fn(
            project_id=pid, due_before=due["today"], page_size=100
        )
        assert _listed(before, marker) == {"before-2000", "yesterday", "today"}, before

        after = await list_work_packages.fn(
            project_id=pid, due_after=due["today"], page_size=100
        )
        assert _listed(after, marker) == {"today", "tomorrow", "after-2099"}, after
    finally:
        for wp_id in created:
            await delete_work_package.fn(work_package_id=wp_id)
