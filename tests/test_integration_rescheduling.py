"""Rescheduling reported by the write tools, against a real OpenProject (#176).

A chain A -> B -> C ("B follows A", "C follows B"): relating, moving A and
removing a relation make OpenProject move B and C, or change their
scheduling mode. Each step reads A, B and C directly before and after the
tool call, and checks that the answer lists exactly the work packages whose
dates or scheduling mode changed, with the new values. What OpenProject
changes differs between versions (e.g. new work packages are scheduled
manually from 16 on, automatically before), so the expected list comes from
the server, not from the test.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_rescheduling.py -m integration -v
"""

import contextlib
import re
from typing import Any

import pytest

from openproject_mcp.server import get_client
from openproject_mcp.services.rescheduling import ScheduleState, describe
from openproject_mcp.tools.relations import (
    create_work_package_relation,
    delete_work_package_relation,
)
from openproject_mcp.tools.work_packages import (
    create_work_package,
    delete_work_package,
    update_work_package,
)

pytestmark = pytest.mark.integration


def _id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"no ID in {text!r}"
    return int(match.group(1))


async def _schedules(ids: list[int]) -> dict[int, ScheduleState]:
    client = get_client()
    return {i: ScheduleState.of(await client.get_work_package(i)) for i in ids}


def reported(answer: str) -> dict[int, str]:
    """Work package ID -> its line in the answer's rescheduling section."""
    if "🔁 OpenProject also rescheduled" not in answer:
        return {}
    section = answer.split("🔁 OpenProject also rescheduled", 1)[1]
    return {
        int(m.group(1)): m.group(0)
        for m in re.finditer(r"^  - #(\d+) .*$", section, re.M)
    }


def assert_report_matches(
    answer: str,
    before: dict[int, ScheduleState],
    after: dict[int, ScheduleState],
    exclude: tuple[int, ...] = (),
) -> dict[int, str]:
    """The answer lists exactly the work packages whose schedule changed."""
    changed = {
        i: describe(before[i], after[i])
        for i in before
        if i not in exclude and describe(before[i], after[i])
    }
    lines = reported(answer)
    assert set(lines) == set(changed), answer
    for wp_id, change in changed.items():
        assert lines[wp_id].endswith(change), (lines[wp_id], change)
    if not changed:
        assert "No other work packages were rescheduled" in answer, answer
    assert "Could not check" not in answer, answer
    assert "stopped at its limit" not in answer, answer
    return lines


@pytest.fixture
async def new_wp(openproject_target):
    created: list[int] = []

    async def create(subject: str, **kwargs: Any) -> int:
        text = await create_work_package.fn(
            project_id=openproject_target.project_id,
            subject=f"[resched] {subject}",
            type_id=openproject_target.type_id,
            **kwargs,
        )
        created.append(_id(text))
        return created[-1]

    yield create
    for wp_id in reversed(created):
        with contextlib.suppress(Exception):  # best-effort cleanup
            await delete_work_package.fn(work_package_id=wp_id)


async def test_chain_with_dates(new_wp):
    a = await new_wp("A", start_date="2027-01-04", due_date="2027-01-08")
    b = await new_wp("B", start_date="2027-01-04", due_date="2027-01-06")
    c = await new_wp("C", start_date="2027-01-04", due_date="2027-01-05")
    chain = [a, b, c]

    # C follows B: C can't start before B ends.
    before = await _schedules(chain)
    answer = await create_work_package_relation.fn(from_id=c, to_id=b, type="follows")
    assert_report_matches(answer, before, await _schedules(chain))

    # B follows A: B moves after A, and C after B.
    before = await _schedules(chain)
    answer = await create_work_package_relation.fn(from_id=b, to_id=a, type="follows")
    after = await _schedules(chain)
    assert_report_matches(answer, before, after)
    relation_ab = _id(answer.split("**ID**", 1)[1])
    assert after[b].start_date is not None and after[b].start_date > "2027-01-08"

    # Moving A a month later pushes B and C (now scheduled automatically).
    before = await _schedules(chain)
    answer = await update_work_package.fn(
        work_package_id=a, start_date="2027-02-01", due_date="2027-02-05"
    )
    after = await _schedules(chain)
    lines = assert_report_matches(answer, before, after, exclude=(a,))
    assert set(lines) == {b, c}, answer
    assert after[b].start_date is not None and after[b].start_date > "2027-02-05"
    assert after[c].start_date is not None
    assert after[b].due_date is not None and after[c].start_date > after[b].due_date

    # Removing "B follows A" frees B (16+ switch it to manual scheduling).
    before = await _schedules(chain)
    answer = await delete_work_package_relation.fn(relation_id=relation_ab)
    assert_report_matches(answer, before, await _schedules(chain))


async def test_chain_without_dates(new_wp, openproject_target):
    a = await new_wp("A")
    b = await new_wp("B")
    c = await new_wp("C")
    chain = [a, b, c]

    before = await _schedules(chain)
    answer = await create_work_package_relation.fn(from_id=b, to_id=a, type="follows")
    assert_report_matches(answer, before, await _schedules(chain))

    # "B precedes C" is stored as "C follows B"; C is the successor.
    before = await _schedules(chain)
    answer = await create_work_package_relation.fn(from_id=b, to_id=c, type="precedes")
    assert_report_matches(answer, before, await _schedules(chain))

    # Giving A dates schedules B and C after it.
    before = await _schedules(chain)
    answer = await update_work_package.fn(
        work_package_id=a, start_date="2027-03-01", due_date="2027-03-03"
    )
    after = await _schedules(chain)
    lines = assert_report_matches(answer, before, after, exclude=(a,))
    if (openproject_target.core_version or "").startswith("17."):
        # Checked on 17.9: successors without dates get a start date. Older
        # versions are held to the comparison with the direct reads above.
        assert set(lines) == {b, c}, answer
        assert after[b].start_date and after[b].start_date > "2027-03-03"
        assert after[c].start_date and after[c].start_date > "2027-03-03"


async def test_parent_dates_follow_a_child(new_wp):
    """A parent scheduled from its children moves when a child does."""
    parent = await new_wp("parent")
    child = await new_wp("child", start_date="2027-04-05", due_date="2027-04-07")

    before = await _schedules([parent, child])
    answer = await update_work_package.fn(work_package_id=child, parent_id=parent)
    after = await _schedules([parent, child])
    assert_report_matches(answer, before, after, exclude=(child,))
    # A parent scheduled automatically takes its dates from its children (17.9
    # switches it to automatic on its first child). One still scheduled
    # manually keeps its own dates, and nothing may be reported for it.
    derived = after[parent].manual is False
    if derived:
        assert after[parent].start_date == "2027-04-05"
        assert after[parent].due_date == "2027-04-07"

    before = after
    answer = await update_work_package.fn(
        work_package_id=child, start_date="2027-04-12", due_date="2027-04-14"
    )
    after = await _schedules([parent, child])
    lines = assert_report_matches(answer, before, after, exclude=(child,))
    if derived:
        assert set(lines) == {parent}, answer
        assert after[parent].due_date == "2027-04-14"
    else:
        assert lines == {}, answer


async def test_no_report_for_other_fields(new_wp):
    """Updates that can't move other work packages don't check for it."""
    a = await new_wp("A", start_date="2027-01-04", due_date="2027-01-08")
    answer = await update_work_package.fn(work_package_id=a, subject="[resched] A2")
    assert "rescheduled" not in answer, answer
    answer = await update_work_package.fn(work_package_id=a, due_date="2027-01-11")
    assert "No other work packages were rescheduled: none depend on it" in answer
