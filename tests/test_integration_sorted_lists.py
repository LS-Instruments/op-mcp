"""Gated live check: the shortcut lists' server-side sort (#124).

Skipped by default. CI runs it on every supported major:

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_sorted_lists.py -v

list_overdue_work_packages, list_work_packages_due_soon and
list_work_packages_nearly_complete return one page. They must ask the server
to sort before paging, or a cut list can miss its most urgent items. Each test
creates three matching work packages in an order where neither ascending nor
descending ID order gives the expected page of two; only the requested sort
does. Runs only against a disposable container: on a live instance other
matching work packages would change the page. Cleans up what it creates.
"""

import re
import secrets
from datetime import datetime, timedelta, timezone

import pytest

from openproject_mcp.tools.work_packages import (
    create_work_package,
    delete_work_package,
    list_overdue_work_packages,
    list_work_packages_due_soon,
    list_work_packages_nearly_complete,
    update_work_package,
)

pytestmark = pytest.mark.integration


def _wp_id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse work package id from: {text!r}"
    return int(match.group(1))


def _listed(text: str, marker: str) -> list:
    """Our work packages' labels in the order the listing first shows them
    (some lists repeat items in a summary below)."""
    return list(dict.fromkeys(re.findall(rf"{marker} ([a-z0-9+-]+)", text)))


@pytest.fixture
def created(openproject_target):
    if openproject_target.source != "docker":
        pytest.skip("needs a disposable instance: other work could change the page")
    return []  # the IDs a test creates; each test deletes them in its finally


async def _create(target, marker, label, ids, **fields):
    text = await create_work_package.fn(
        project_id=target.project_id,
        subject=f"{marker} {label}",
        type_id=target.type_id,
        **fields,
    )
    assert "created successfully" in text.lower(), text
    ids.append(_wp_id(text))
    return ids[-1]


async def _cleanup(ids):
    for wp_id in ids:
        await delete_work_package.fn(work_package_id=wp_id)


def _today():
    return datetime.now(timezone.utc).date()  # the disposable server runs in UTC


async def test_overdue_page_holds_the_most_overdue(openproject_target, created):
    marker = f"sort-overdue-{secrets.token_hex(3)}"
    try:
        for days in (10, 1, 30):  # created out of order on purpose
            due = (_today() - timedelta(days=days)).isoformat()
            await _create(openproject_target, marker, f"d{days}", created, due_date=due)
        text = await list_overdue_work_packages.fn(
            project_id=openproject_target.project_id, page_size=2
        )
        assert _listed(text, marker) == ["d30", "d10"], text
    finally:
        await _cleanup(created)


async def test_due_soon_page_holds_the_soonest(openproject_target, created):
    marker = f"sort-soon-{secrets.token_hex(3)}"
    try:
        for days in (2, 5, 1):  # created out of order on purpose
            due = (_today() + timedelta(days=days)).isoformat()
            await _create(openproject_target, marker, f"d{days}", created, due_date=due)
        text = await list_work_packages_due_soon.fn(
            project_id=openproject_target.project_id, days=7, page_size=2
        )
        assert _listed(text, marker) == ["d1", "d2"], text
    finally:
        await _cleanup(created)


async def test_nearly_complete_page_holds_the_most_complete(
    openproject_target, created
):
    marker = f"sort-complete-{secrets.token_hex(3)}"
    try:
        for pct in (90, 85, 95):  # created out of order on purpose
            wp_id = await _create(openproject_target, marker, f"p{pct}", created)
            updated = await update_work_package.fn(
                work_package_id=wp_id, percentage_done=pct
            )
            assert "updated successfully" in updated.lower(), updated
        text = await list_work_packages_nearly_complete.fn(
            project_id=openproject_target.project_id, min_percentage=80, page_size=2
        )
        assert _listed(text, marker) == ["p95", "p90"], text
    finally:
        await _cleanup(created)
