"""Rescheduling and deletions reported by the write tools, against a real
OpenProject (#176, #177).

A chain A -> B -> C ("B follows A", "C follows B"): relating, moving A and
removing a relation make OpenProject move B and C, or change their
scheduling mode. Each step reads A, B and C directly before and after the
tool call, and checks that the answer lists exactly the work packages whose
dates or scheduling mode changed, with the new values. What OpenProject
changes differs between versions (e.g. new work packages are scheduled
manually from 15 on, automatically before), so the expected list comes from
the server, not from the test.

Deleting a parent lists its subtree, the relations to work packages outside
it, the logged time, and the work packages that lost a predecessor; the test
checks each of them is really gone afterwards.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_rescheduling.py -m integration -v
"""

import contextlib
import re
from typing import Any

import pytest

from openproject_mcp.api.errors import NotFound
from openproject_mcp.server import get_client
from openproject_mcp.services.rescheduling import ScheduleState, describe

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
    if "🔁 OpenProject also changed the schedule of" not in answer:
        return {}
    section = answer.split("🔁 OpenProject also changed the schedule of", 1)[1]
    return {
        int(m.group(1)): m.group(0)
        for m in re.finditer(r"^  - #(\d+) .*$", section, re.M)
    }


def _mode(manual: bool | None) -> str:
    return "unknown" if manual is None else str(manual).lower()


def described_in_full(before: ScheduleState, after: ScheduleState) -> str:
    """``describe``'s changes as the relation tools' report gives them
    (#277 area 9): by their published field names, the scheduling mode as
    true or false."""
    parts = [
        f"{name} {old or 'none'} → {new or 'none'}"
        for name, old, new in (
            ("start_date", before.start_date, after.start_date),
            ("due_date", before.due_date, after.due_date),
            ("date", before.date, after.date),
        )
        if old != new
    ]
    if before.manual != after.manual:
        parts.append(
            f"schedule_manually {_mode(before.manual)} → {_mode(after.manual)}"
        )
    return ", ".join(parts)


def assert_report_matches(
    answer: str,
    before: dict[int, ScheduleState],
    after: dict[int, ScheduleState],
    exclude: tuple[int, ...] = (),
    *,
    in_full: bool = False,
) -> dict[int, str]:
    """The answer lists exactly the work packages whose schedule changed.
    ``in_full``: the relation tools' report, which names each change by its
    published field and counts the work packages checked (#277 area 9)."""
    describe_change = described_in_full if in_full else describe
    changed = {
        i: describe_change(before[i], after[i])
        for i in before
        if i not in exclude and describe(before[i], after[i])
    }
    lines = reported(answer)
    assert set(lines) == set(changed), answer
    for wp_id, change in changed.items():
        assert lines[wp_id].endswith(change), (lines[wp_id], change)
    if in_full:
        assert re.search(r"\(\d+ related work packages? checked\)", answer) or (
            re.search(r"\(of \d+ related work packages? checked\):", answer)
        ), answer
    if not changed:
        assert "No other work package's schedule changed" in answer, answer
    assert "Could not check" not in answer, answer
    assert "stopped at its limit" not in answer, answer
    return lines


@pytest.fixture
async def new_wp(openproject_target, op_tool):
    created: list[int] = []

    async def create(subject: str, **kwargs: Any) -> int:
        text = await op_tool(
            "create_work_package",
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
            await op_tool("delete_work_package", work_package_id=wp_id)


async def test_chain_with_dates(new_wp, op_tool):
    a = await new_wp("A", start_date="2027-01-04", due_date="2027-01-08")
    b = await new_wp("B", start_date="2027-01-04", due_date="2027-01-06")
    c = await new_wp("C", start_date="2027-01-04", due_date="2027-01-05")
    chain = [a, b, c]

    # C follows B: C can't start before B ends.
    before = await _schedules(chain)
    answer = await op_tool(
        "create_work_package_relation", from_id=c, to_id=b, type="follows"
    )
    assert_report_matches(answer, before, await _schedules(chain), in_full=True)

    # B follows A: B moves after A, and C after B.
    before = await _schedules(chain)
    answer = await op_tool(
        "create_work_package_relation", from_id=b, to_id=a, type="follows"
    )
    after = await _schedules(chain)
    assert_report_matches(answer, before, after, in_full=True)
    relation_ab = _id(answer.split("**ID**", 1)[1])
    assert after[b].start_date is not None and after[b].start_date > "2027-01-08"

    # Moving A a month later pushes B and C (now scheduled automatically).
    before = await _schedules(chain)
    answer = await op_tool(
        "update_work_package",
        work_package_id=a,
        start_date="2027-02-01",
        due_date="2027-02-05",
    )
    after = await _schedules(chain)
    lines = assert_report_matches(answer, before, after, exclude=(a,))
    assert set(lines) == {b, c}, answer
    assert after[b].start_date is not None and after[b].start_date > "2027-02-05"
    assert after[c].start_date is not None
    assert after[b].due_date is not None and after[c].start_date > after[b].due_date

    # Removing "B follows A" frees B (16+ switch it to manual scheduling).
    before = await _schedules(chain)
    answer = await op_tool("delete_work_package_relation", relation_id=relation_ab)
    assert_report_matches(answer, before, await _schedules(chain), in_full=True)


async def test_chain_without_dates(new_wp, openproject_target, op_tool):
    a = await new_wp("A")
    b = await new_wp("B")
    c = await new_wp("C")
    chain = [a, b, c]

    before = await _schedules(chain)
    answer = await op_tool(
        "create_work_package_relation", from_id=b, to_id=a, type="follows"
    )
    assert_report_matches(answer, before, await _schedules(chain), in_full=True)

    # "B precedes C" is stored as "C follows B"; C is the successor.
    before = await _schedules(chain)
    answer = await op_tool(
        "create_work_package_relation", from_id=b, to_id=c, type="precedes"
    )
    assert_report_matches(answer, before, await _schedules(chain), in_full=True)

    # Giving A dates schedules B and C after it.
    before = await _schedules(chain)
    answer = await op_tool(
        "update_work_package",
        work_package_id=a,
        start_date="2027-03-01",
        due_date="2027-03-03",
    )
    after = await _schedules(chain)
    lines = assert_report_matches(answer, before, after, exclude=(a,))
    if (openproject_target.core_version or "").startswith("17."):
        # Checked on 17.9: successors without dates get a start date. Older
        # versions are held to the comparison with the direct reads above.
        assert set(lines) == {b, c}, answer
        assert after[b].start_date and after[b].start_date > "2027-03-03"
        assert after[c].start_date and after[c].start_date > "2027-03-03"


async def test_parent_dates_follow_a_child(new_wp, op_tool):
    """A parent scheduled from its children moves when a child does."""
    parent = await new_wp("parent")
    child = await new_wp("child", start_date="2027-04-05", due_date="2027-04-07")

    before = await _schedules([parent, child])
    answer = await op_tool(
        "update_work_package", work_package_id=child, parent_id=parent
    )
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
    answer = await op_tool(
        "update_work_package",
        work_package_id=child,
        start_date="2027-04-12",
        due_date="2027-04-14",
    )
    after = await _schedules([parent, child])
    lines = assert_report_matches(answer, before, after, exclude=(child,))
    if derived:
        assert set(lines) == {parent}, answer
        assert after[parent].due_date == "2027-04-14"
    else:
        assert lines == {}, answer


async def test_create_child_reports_the_parent(new_wp, openproject_target, op_tool):
    """Creating a dated child under a dateless parent changes the parent's
    schedule, and the create answer says so, as a direct read of the parent
    shows it (#176).

    The parent is left at the scheduling mode OpenProject creates it with:
    15-18 create it scheduled manually and switch it to automatic when it gets
    its first child, so it takes the child's dates."""
    grandparent = await new_wp("grandparent")
    parent = await new_wp("parent", parent_id=grandparent)
    ancestors = [grandparent, parent]

    before = await _schedules(ancestors)
    assert before[parent].start_date is None and before[parent].due_date is None
    answer = await op_tool(
        "create_work_package",
        project_id=openproject_target.project_id,
        subject="[resched] child",
        type_id=openproject_target.type_id,
        parent_id=parent,
        start_date="2027-05-03",
        due_date="2027-05-07",
    )
    child = _id(answer)  # deleted with its parent by new_wp's cleanup
    after = await _schedules(ancestors)
    lines = assert_report_matches(answer, before, after, exclude=(child,))
    assert child not in lines, answer
    # The manual parent is switched to automatic and follows its child; the
    # grandparent takes the child's dates too.
    assert parent in lines, answer
    for wp_id in ancestors:
        assert after[wp_id].start_date == "2027-05-03", after[wp_id]
        assert after[wp_id].due_date == "2027-05-07", after[wp_id]
    assert before[parent].manual is True and after[parent].manual is False
    assert "scheduling manual → automatic" in lines[parent], answer
    assert set(lines) == set(ancestors), answer


async def test_no_report_for_other_fields(new_wp, op_tool):
    """Updates that can't move other work packages don't check for it."""
    a = await new_wp("A", start_date="2027-01-04", due_date="2027-01-08")
    answer = await op_tool(
        "update_work_package", work_package_id=a, subject="[resched] A2"
    )
    assert "🔁" not in answer and "schedule changed" not in answer, answer
    answer = await op_tool(
        "update_work_package", work_package_id=a, due_date="2027-01-11"
    )
    assert "No other work package's schedule changed: none depend on it" in answer


async def _activity(wp_id: int) -> int | None:
    """A time entry activity OpenProject allows on this work package."""
    form = await get_client()._request(
        "POST",
        "/time_entries/form",
        {"_links": {"workPackage": {"href": f"/api/v3/work_packages/{wp_id}"}}},
    )
    schema = (form.get("_embedded") or {}).get("schema") or {}
    allowed = ((schema.get("activity") or {}).get("_embedded") or {}).get(
        "allowedValues"
    ) or []
    return allowed[0]["id"] if allowed else None


async def _gone(path: str) -> bool:
    try:
        await get_client()._request("GET", path)
    except NotFound:
        return True
    return False


async def test_delete_lists_what_goes_with_it(new_wp, op_tool):
    parent = await new_wp("P")
    k1 = await new_wp(
        "K1", parent_id=parent, start_date="2027-05-03", due_date="2027-05-05"
    )
    k2 = await new_wp("K2", parent_id=parent)
    k21 = await new_wp("K21", parent_id=k2)
    outside = await new_wp("O", start_date="2027-01-04", due_date="2027-01-05")
    other = await new_wp("O2")
    subtree = (parent, k1, k2, k21)

    # O follows K1 (O is pushed after K1); K21 relates to O2; K1 relates to K2.
    follows = _id(
        (
            await op_tool(
                "create_work_package_relation",
                from_id=outside,
                to_id=k1,
                type="follows",
            )
        ).split("**ID**", 1)[1]
    )
    relates = _id(
        (
            await op_tool(
                "create_work_package_relation", from_id=k21, to_id=other, type="relates"
            )
        ).split("**ID**", 1)[1]
    )
    inner = _id(
        (
            await op_tool(
                "create_work_package_relation", from_id=k1, to_id=k2, type="relates"
            )
        ).split("**ID**", 1)[1]
    )
    activity = await _activity(k21)
    entry = None
    if activity is not None:
        entry = _id(
            await op_tool(
                "create_time_entry",
                work_package_id=k21,
                hours=1.5,
                spent_on="2026-12-01",
                activity_id=activity,
            )
        )

    before = await _schedules([outside, other])
    answer = await op_tool("delete_work_package", work_package_id=parent)
    after = await _schedules([outside, other])

    assert answer.startswith(f"✅ Work package #{parent} deleted successfully\n"), (
        answer
    )
    deleted = answer.split("Deleted with it:\n", 1)[1]
    assert "  - 3 descendant work packages:\n" in deleted, answer
    for wp_id, name in ((k1, "K1"), (k2, "K2"), (k21, "K21")):
        assert f"    - #{wp_id} [resched] {name}\n" in deleted, answer
    assert "  - 2 relations to work packages outside it:\n" in deleted, answer
    assert (
        f"    - #{follows}: #{outside} [resched] O follows #{k1} [resched] K1\n"
        in deleted
    )
    assert (
        f"    - #{relates}: #{k21} [resched] K21 relates #{other} [resched] O2\n"
        in deleted
    )
    assert "  - 1 relation between the deleted work packages\n" in deleted, answer
    assert (
        f"  - #{outside} [resched] O lost a predecessor: #{k1} [resched] K1 "
        f"(relation #{follows})\n" in answer
    ), answer
    if entry is not None:
        assert "  - logged time: 1 time entry, 1.5 h in total\n" in deleted, answer
    assert_report_matches(answer, before, after)

    # All of it is really gone.
    for wp_id in subtree:
        assert await _gone(f"/work_packages/{wp_id}"), wp_id
    for rel_id in (follows, relates, inner):
        assert await _gone(f"/relations/{rel_id}"), rel_id
    if entry is not None:
        assert await _gone(f"/time_entries/{entry}"), entry


async def test_delete_a_lone_work_package(new_wp, op_tool):
    lone = await new_wp("lone")
    answer = await op_tool("delete_work_package", work_package_id=lone)
    assert "Nothing else was deleted with it" in answer, answer
    assert "none depend on it" in answer, answer


async def test_delete_keeps_descendants_it_may_not_delete(
    new_wp,
    openproject_instance,
    openproject_target,
    op_tool,
):
    """17.7+ keep the descendants the API key may not delete, detached.

    The key may delete work packages in the test project (Project admin), not
    in a second project (Member). Parent P in the test project has children D
    (same project) and C (second project); C has a child G, and C relates to
    D. Deleting P deletes D and the relation, and keeps C (its parent removed)
    with G under it. The answer must say so.
    """
    if openproject_instance is None:
        pytest.skip("needs the disposable container (creates a user)")
    version = tuple(
        int(p) for p in (openproject_target.core_version or "0.0").split(".")[:2]
    )
    if version < (17, 7):
        pytest.skip("OpenProject before 17.7 deletes every descendant")
    from openproject_mcp.client import OpenProjectClient

    roles = {
        r["name"]: r["id"]
        for r in openproject_instance.request("GET", "/roles")["_embedded"]["elements"]
    }
    other = openproject_instance.create_scratch_project("mcp-detach")
    other_type = openproject_instance.type_id(other["id"])
    user = openproject_instance.create_user_with_token()
    for project_id, role in (
        (openproject_target.project_id, roles["Project admin"]),
        (other["id"], roles["Member"]),  # may view, not delete
    ):
        openproject_instance.request(
            "POST",
            "/memberships",
            {
                "_links": {
                    "principal": {"href": f"/api/v3/users/{user['id']}"},
                    "project": {"href": f"/api/v3/projects/{project_id}"},
                    "roles": [{"href": f"/api/v3/roles/{role}"}],
                }
            },
        )

    def make(subject: str, project: int, type_id: int, parent: int | None) -> int:
        links: dict[str, Any] = {
            "project": {"href": f"/api/v3/projects/{project}"},
            "type": {"href": f"/api/v3/types/{type_id}"},
        }
        if parent is not None:
            links["parent"] = {"href": f"/api/v3/work_packages/{parent}"}
        return int(
            openproject_instance.request(
                "POST",
                "/work_packages",
                {"subject": f"[resched] {subject}", "_links": links},
            )["id"]
        )

    here, here_type = openproject_target.project_id, openproject_target.type_id
    parent = make("P", here, here_type, None)
    d = make("D", here, here_type, parent)
    c = make("C", other["id"], other_type, parent)
    g = make("G", other["id"], other_type, c)
    relation = openproject_instance.request(
        "POST",
        f"/work_packages/{c}/relations",
        {"type": "relates", "_links": {"to": {"href": f"/api/v3/work_packages/{d}"}}},
    )["id"]

    as_user = OpenProjectClient(openproject_instance.url, user["api_key"])
    try:
        answer = await op_tool("delete_work_package", as_user, work_package_id=parent)
        # What OpenProject did, read as admin.
        d_status = openproject_instance.call("GET", f"/work_packages/{d}")[0]
        c_now = openproject_instance.request("GET", f"/work_packages/{c}")
        g_now = openproject_instance.request("GET", f"/work_packages/{g}")
    finally:
        await as_user.aclose()
        for wp_id in (g, c):
            with contextlib.suppress(Exception):
                openproject_instance.request("DELETE", f"/work_packages/{wp_id}")
    assert d_status == 404
    assert not (c_now["_links"].get("parent") or {}).get("href"), c_now["_links"]
    assert g_now["_links"]["parent"]["href"].endswith(f"/{c}")

    assert answer.startswith(f"✅ Work package #{parent} deleted successfully\n")
    deleted, kept = answer.split("Deleted with it:\n", 1)[1].split("Kept", 1)
    assert "  - 1 descendant work package:\n" in deleted, answer
    assert f"    - #{d} [resched] D\n" in deleted, answer
    assert f"#{g} " not in deleted, answer
    # The relation C-D went with D; C is outside what was deleted.
    assert f"    - #{relation}: #{c} [resched] C relates #{d} " in deleted, answer
    assert "between the deleted work packages" not in deleted, answer
    assert f"  - #{c} [resched] C (parent removed)\n" in kept, answer
    assert f"  - #{g} [resched] G\n" in kept, answer
