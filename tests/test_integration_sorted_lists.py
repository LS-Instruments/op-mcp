"""Gated live check: list_work_packages' server-side sort (#124, #140).

Skipped by default. CI runs it on every supported major:

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_sorted_lists.py -v

list_work_packages returns one page. A sorted list must ask the server to sort
before paging, or a cut list can miss its most urgent items: overdue_only and
due_within_days sort by due date by default, and sort_by picks any other
order. Each test creates matching work packages in an order where neither
ascending nor descending ID order gives the expected page of two; only the
requested sort does. Runs only against a disposable container: on a live
instance other matching work packages would change the page. Cleans up what
it creates.
"""

import re
import secrets
from datetime import UTC, date, datetime, timedelta

import pytest

from openproject_mcp.server import get_client

pytestmark = pytest.mark.integration


def _wp_id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse work package id from: {text!r}"
    return int(match.group(1))


def _listed(text: str, marker: str) -> list:
    """Our work packages' labels in the order the listing first shows them."""
    return list(dict.fromkeys(re.findall(rf"{marker} ([a-z0-9+-]+)", text)))


@pytest.fixture
def created(openproject_target):
    if openproject_target.source != "docker":
        pytest.skip("needs a disposable instance: other work could change the page")
    return []  # the IDs a test creates; each test deletes them in its finally


async def _create(op_tool, target, marker, label, ids, due_date=None, **fields):
    text = await op_tool(
        "create_work_package",
        project_id=target.project_id,
        subject=f"{marker} {label}",
        type_id=target.type_id,
        **fields,
    )
    assert "created successfully" in text.lower(), text
    ids.append(_wp_id(text))
    if due_date:
        await _set_due(ids[-1], due_date)
    return ids[-1]


async def _set_due(wp_id: int, due_date: str) -> None:
    """Set an exact due date, even on a weekend.

    By default OpenProject moves a date off a non-working day (a Sunday due
    date becomes Monday), which would make these date-relative checks depend
    on the weekday they run on.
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


async def _cleanup(op_tool, ids):
    for wp_id in ids:
        await op_tool("delete_work_package", work_package_id=wp_id)


def _today():
    return datetime.now(UTC).date()  # the disposable server runs in UTC


async def test_overdue_page_holds_the_most_overdue(
    openproject_target, created, op_tool
):
    marker = f"sort-overdue-{secrets.token_hex(3)}"
    try:
        for days in (10, 1, 30):  # created out of order on purpose
            due = (_today() - timedelta(days=days)).isoformat()
            await _create(
                op_tool, openproject_target, marker, f"d{days}", created, due_date=due
            )
        # No sort_by: overdue_only sorts by due date, oldest (most overdue) first.
        text = await op_tool(
            "list_work_packages",
            project_id=openproject_target.project_id,
            overdue_only=True,
            page_size=2,
        )
        assert _listed(text, marker) == ["d30", "d10"], text
        # Days overdue count from the MCP server's today, like the tool does.
        local_today = date.today()
        for days in (30, 10):
            due = (_today() - timedelta(days=days)).isoformat()
            shown = (local_today - date.fromisoformat(due)).days
            assert f"Due: {due} ⚠️ **{shown} days overdue**" in text, text
        assert "offset=2" in text, text  # the cut is announced, with the next page
    finally:
        await _cleanup(op_tool, created)


async def test_due_soon_page_holds_the_soonest(openproject_target, created, op_tool):
    marker = f"sort-soon-{secrets.token_hex(3)}"
    try:
        for days in (2, 5, 1):  # created out of order on purpose
            due = (_today() + timedelta(days=days)).isoformat()
            await _create(
                op_tool, openproject_target, marker, f"d{days}", created, due_date=due
            )
        # No sort_by: due_within_days sorts by due date, soonest first.
        text = await op_tool(
            "list_work_packages",
            project_id=openproject_target.project_id,
            due_within_days=7,
            page_size=2,
        )
        assert _listed(text, marker) == ["d1", "d2"], text
        if date.today() == _today():  # days left count from the MCP server's today
            assert "Due tomorrow" in text and "Due in 2 days" in text, text
    finally:
        await _cleanup(op_tool, created)


async def test_nearly_complete_page_holds_the_most_complete(
    openproject_target,
    created,
    op_tool,
):
    marker = f"sort-complete-{secrets.token_hex(3)}"
    try:
        for pct in (90, 85, 95):  # created out of order on purpose
            wp_id = await _create(
                op_tool, openproject_target, marker, f"p{pct}", created
            )
            updated = await op_tool(
                "update_work_package", work_package_id=wp_id, percentage_done=pct
            )
            assert "updated successfully" in updated.lower(), updated
        text = await op_tool(
            "list_work_packages",
            project_id=openproject_target.project_id,
            percentage_done_min=80,
            sort_by="-percentage_done",
            page_size=2,
        )
        assert _listed(text, marker) == ["p95", "p90"], text
    finally:
        await _cleanup(op_tool, created)


async def test_priority_sort_both_ways(openproject_target, created, op_tool):
    """'-priority' puts the highest priority first, 'priority' the lowest."""
    priorities = (await get_client().get_priorities())["_embedded"]["elements"]
    by_position = sorted(priorities, key=lambda p: p["position"])
    assert len(by_position) >= 3, priorities
    lowest, middle, highest = by_position[0], by_position[1], by_position[-1]

    marker = f"sort-priority-{secrets.token_hex(3)}"
    # A due date nobody else uses keeps the page to our work packages.
    due = "1981-03-03"
    try:
        for label, priority in (("mid", middle), ("high", highest), ("low", lowest)):
            await _create(
                op_tool,
                openproject_target,
                marker,
                label,
                created,
                priority_id=priority["id"],
                due_date=due,
            )
        window = {
            "project_id": openproject_target.project_id,
            "due_after": due,
            "due_before": due,
            "page_size": 2,
        }
        descending = await op_tool("list_work_packages", sort_by="-priority", **window)
        assert _listed(descending, marker) == ["high", "mid"], descending
        ascending = await op_tool("list_work_packages", sort_by="priority", **window)
        assert _listed(ascending, marker) == ["low", "mid"], ascending
    finally:
        await _cleanup(op_tool, created)
