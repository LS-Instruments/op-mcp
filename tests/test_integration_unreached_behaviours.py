"""Behaviours the 2026-12-02 production test relied on but didn't reach (#179).

Each test reads the result back from OpenProject with the raw client instead
of reading the tool's answer, whose wording 1.0.1 changes. Covered:

- status_id on create: a status the workflow allows is set; one it refuses
  leaves the work package in its default status, and the call still succeeds.
- A ``precedes`` relation is stored as ``follows`` the other way round.
- ``lag`` on create_work_package_relation and update_work_package_relation.
- Assignee and version set on create and both cleared in one update (the
  assignee needs a project membership, made here).
- The duplicate check: a closed work package is found only with
  active_only=false.
- A child created without dates under a parent with dates.
- A work package without dates that gets a predecessor switches to automatic
  scheduling and starts after it.
- From 15 on, so does a dated, manually scheduled one, which moves after it;
  14 leaves it manual with its dates (#183).

Where OpenProject versions may differ, the test asserts what holds on every
version, and asserts the scheduling details on the majors where they were
confirmed: 14.6.3, 15.5.1, 16.6.10 (CI) and 17.9.8 all give the same values.
On a major outside that set, or a server whose version is unknown (non-admin
key), it records what it saw as a warning instead of guessing. A major that
turns out to differ is documented in openproject_mcp/compat.py and asserted
per version.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_unreached_behaviours.py -m integration -v
"""

import asyncio
import contextlib
import json
import re
import secrets
import warnings
from typing import Any
from urllib.parse import quote

import pytest

import openproject_mcp.server as server
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.server import get_client
from openproject_mcp.tools.relations import (
    create_work_package_relation,
    update_work_package_relation,
)
from openproject_mcp.tools.work_packages import (
    create_work_package,
    delete_work_package,
    list_work_packages,
    search_work_packages,
    update_work_package,
)

integration = pytest.mark.integration

# Majors whose scheduling details CI has confirmed (all give the same values);
# others record what they do (see _confirmed_or_record).
CONFIRMED_MAJORS = frozenset({14, 15, 16, 17})
# New work packages are manually scheduled from this major on (only checked
# on 17).
MANUAL_BY_DEFAULT_MAJOR = 17

# A Monday-to-Friday week far from today, so non-working days and "today"
# don't move anything: the predecessor finishes on Friday 2026-09-04.
PRED_START, PRED_DUE = "2026-08-31", "2026-09-04"


def _wp_id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse a work package id from: {text!r}"
    return int(match.group(1))


def _href_id(link: dict[str, Any] | None) -> int | None:
    href = (link or {}).get("href")
    return int(str(href).rstrip("/").rsplit("/", 1)[-1]) if href else None


def _link(resource: dict[str, Any], name: str) -> int | None:
    return _href_id((resource.get("_links") or {}).get(name))


def _version(wp: dict[str, Any]) -> int | None:
    """The ``version`` link, or on 17.9+ the first of ``targetVersions`` (#161)."""
    links = wp.get("_links") or {}
    if "version" in links:
        return _href_id(links["version"])
    targets = links.get("targetVersions") or []
    return _href_id(targets[0]) if targets else None


def _major(target) -> int | None:
    match = re.match(r"(\d+)\.", target.core_version or "")
    return int(match.group(1)) if match else None


def _confirmed_or_record(target, what: str, observed: Any, confirmed: Any) -> None:
    """Assert ``observed == confirmed`` on CONFIRMED_MAJORS. On another or an
    unknown major a difference is recorded as a warning (like
    test_integration_compat does; CI shows them in the warnings summary)
    instead of failing."""
    if observed == confirmed:
        return
    if _major(target) in CONFIRMED_MAJORS:
        raise AssertionError(f"{what}: expected {confirmed!r}, got {observed!r}")
    majors = ", ".join(str(m) for m in sorted(CONFIRMED_MAJORS))
    warnings.warn(
        f"OpenProject {target.core_version or '?'}: {what} is {observed!r} "
        f"(OpenProject {majors} give {confirmed!r}); recorded, not asserted",
        stacklevel=2,
    )


async def _read(wp_id: int) -> dict[str, Any]:
    return await get_client().get_work_package(wp_id)


@pytest.fixture
async def new_wp(openproject_target):
    """create(subject, **kwargs) -> id via the tool; deletes them all afterwards."""
    created: list[int] = []

    async def create(subject: str, **kwargs: Any) -> int:
        kwargs.setdefault("type_id", openproject_target.type_id)
        text = await create_work_package.fn(
            project_id=openproject_target.project_id,
            subject=f"[unreached] {subject}",
            **kwargs,
        )
        created.append(_wp_id(text))
        return created[-1]

    yield create
    for wp_id in reversed(created):
        with contextlib.suppress(Exception):
            await delete_work_package.fn(wp_id)


async def _set_dates(wp_id: int, start: str, due: str) -> dict[str, Any]:
    """Exact dates, kept even on non-working days."""
    client = get_client()
    wp = await client.get_work_package(wp_id)
    saved = await client._request(
        "PATCH",
        f"/work_packages/{wp_id}",
        {
            "lockVersion": wp["lockVersion"],
            "ignoreNonWorkingDays": True,
            "startDate": start,
            "dueDate": due,
        },
    )
    assert (saved.get("startDate"), saved.get("dueDate")) == (start, due), saved
    return saved


async def _relations_of(wp_id: int) -> list[dict[str, Any]]:
    involved = json.dumps([{"involved": {"operator": "=", "values": [str(wp_id)]}}])
    result = await get_client().list_work_package_relations(involved)
    return list((result.get("_embedded") or {}).get("elements") or [])


async def _only_relation(a: int, b: int) -> dict[str, Any]:
    """The one relation between a and b, as stored."""
    found = [
        r
        for r in await _relations_of(a)
        if {_link(r, "from"), _link(r, "to")} == {a, b}
    ]
    assert len(found) == 1, found
    return found[0]


async def _role_id(name: str = "Member") -> int:
    roles = (await get_client()._request("GET", "/roles"))["_embedded"]["elements"]
    role = next((r["id"] for r in roles if r.get("name") == name), None)
    if role is None:
        pytest.skip(f"no '{name}' role: {[r.get('name') for r in roles]}")
    return role


async def _admin_user_id() -> int:
    """A real user: the API user, or the seeded 'admin' when the container's
    token belongs to OpenProject's System user (no login)."""
    client = get_client()
    me = await client._request("GET", "/users/me")
    if me.get("login"):
        return int(me["id"])
    login = json.dumps([{"login": {"operator": "=", "values": ["admin"]}}])
    users = await client._request("GET", f"/users?filters={quote(login)}")
    elements = (users.get("_embedded") or {}).get("elements") or []
    if not elements:
        pytest.skip("the API user is not a real user and there is no 'admin' user")
    return int(elements[0]["id"])


def _allowed_ids(field_schema: dict[str, Any]) -> list[int]:
    """IDs a form schema field allows, when they are listed inline."""
    embedded = (field_schema.get("_embedded") or {}).get("allowedValues")
    if isinstance(embedded, list):
        return [int(v["id"]) for v in embedded if "id" in v]
    linked = (field_schema.get("_links") or {}).get("allowedValues")
    if isinstance(linked, list):
        return [i for i in (_href_id(v) for v in linked) if i is not None]
    return []


# --- status_id on create ----------------------------------------------------


@pytest.fixture
async def as_member(openproject_target, openproject_instance, monkeypatch):
    """Point the tools at a new non-admin project member (role Member), who,
    unlike the admin, is bound by the workflow. Yields the admin's client for
    the clean-up."""
    if openproject_instance is None:
        pytest.skip("needs a disposable instance to create a user with a token")
    admin = get_client()
    user = await asyncio.to_thread(openproject_instance.create_user_with_token)
    membership = await admin.create_membership(
        {
            "project_id": openproject_target.project_id,
            "user_id": user["id"],
            "role_ids": [await _role_id()],
        }
    )
    member = OpenProjectClient(openproject_instance.url, user["api_key"])
    monkeypatch.setattr(server, "_client", member)
    try:
        yield admin
    finally:
        await member.aclose()
        with contextlib.suppress(Exception):
            await admin.delete_membership(membership["id"])
        with contextlib.suppress(Exception):
            await admin._request("DELETE", f"/users/{user['id']}")


@integration
async def test_status_id_on_create_allowed_and_refused(openproject_target, as_member):
    client = get_client()  # the member's
    pid, tid = openproject_target.project_id, openproject_target.type_id
    created: list[int] = []

    async def create(subject: str, **kwargs: Any) -> int:
        # A refused status is not an error: no ToolError here.
        text = await create_work_package.fn(
            project_id=pid, subject=f"[unreached] {subject}", type_id=tid, **kwargs
        )
        created.append(_wp_id(text))
        return created[-1]

    try:
        # The statuses the member's workflow allows from the type's default.
        probe = await create("status probe")
        probe_wp = await client.get_work_package(probe)
        default = _link(probe_wp, "status")
        form = await client.get_work_package_form(probe, current=probe_wp)
        schema = (form.get("_embedded") or {}).get("schema") or {}
        allowed = set(_allowed_ids(schema.get("status") or {})) - {default}
        statuses = await client._request("GET", "/statuses")
        refused = {s["id"] for s in statuses["_embedded"]["elements"]} - allowed
        refused -= {default}
        if not allowed or not refused:
            pytest.skip(
                f"the Member workflow allows {sorted(allowed)} from #{default}; "
                "the test needs one allowed and one refused status"
            )

        allowed_status = min(allowed)
        wp = await create("allowed status", status_id=allowed_status)
        assert _link(await client.get_work_package(wp), "status") == allowed_status

        refused_status = min(refused)
        wp = await create("refused status", status_id=refused_status)
        stored = await client.get_work_package(wp)
        # Created anyway, in the default status (the answer's wording about it
        # is not checked here: 1.0.1 changes it).
        assert _link(stored, "status") == default, stored["_links"]["status"]
    finally:
        for wp_id in created:  # the member may not delete
            with contextlib.suppress(Exception):
                await as_member.delete_work_package(wp_id)


# --- relations ----------------------------------------------------------------


@integration
async def test_precedes_is_stored_as_follows_the_other_way_round(new_wp):
    a = await new_wp("precedes a")
    b = await new_wp("precedes b")

    await create_work_package_relation.fn(from_id=a, to_id=b, type="precedes")

    stored = await _only_relation(a, b)
    # "a precedes b" is stored as "b follows a".
    assert stored["type"] == "follows", stored
    assert (_link(stored, "from"), _link(stored, "to")) == (b, a), stored["_links"]
    read_back = await get_client().get_work_package_relation(stored["id"])
    assert read_back["type"] == "follows", read_back
    assert (_link(read_back, "from"), _link(read_back, "to")) == (b, a)


@integration
async def test_lag_on_create_and_update(openproject_target, new_wp):
    a = await new_wp("lag predecessor")
    await _set_dates(a, PRED_START, PRED_DUE)
    b = await new_wp("lag successor")  # no dates: scheduled from a

    await create_work_package_relation.fn(from_id=b, to_id=a, type="follows", lag=2)
    relation = await _only_relation(a, b)
    assert relation["lag"] == 2, relation
    start_lag_2 = (await _read(b)).get("startDate")

    await update_work_package_relation.fn(relation_id=relation["id"], lag=5)
    assert (await get_client().get_work_package_relation(relation["id"]))["lag"] == 5
    start_lag_5 = (await _read(b)).get("startDate")

    await update_work_package_relation.fn(relation_id=relation["id"], lag=0)
    stored = await get_client().get_work_package_relation(relation["id"])
    assert stored.get("lag") in (0, None), stored  # 0 removes the lag

    # The lag is in working days after a finishes on Friday: 2 days -> starts
    # Wednesday, 5 days -> the Monday after.
    _confirmed_or_record(
        openproject_target,
        "the successor's start with lag 2 and lag 5",
        (start_lag_2, start_lag_5),
        ("2026-09-09", "2026-09-14"),
    )


@integration
async def test_dateless_work_package_switches_to_automatic_with_predecessor(
    openproject_target, new_wp
):
    a = await new_wp("predecessor")
    await _set_dates(a, PRED_START, PRED_DUE)
    b = await new_wp("dateless successor")
    before = await _read(b)
    assert (before.get("startDate"), before.get("dueDate")) == (None, None)

    await create_work_package_relation.fn(from_id=b, to_id=a, type="follows")
    after = await _read(b)

    # Whatever else differs, a successor never starts before its predecessor
    # finishes.
    if after.get("startDate"):
        assert after["startDate"] > PRED_DUE, after["startDate"]
    if _major(openproject_target) == MANUAL_BY_DEFAULT_MAJOR:
        # 17 creates work packages manually scheduled: the switch is real.
        assert before.get("scheduleManually") is True, before.get("scheduleManually")
    _confirmed_or_record(
        openproject_target,
        "the dateless successor's (scheduleManually, start, due) after the relation",
        (after.get("scheduleManually"), after.get("startDate"), after.get("dueDate")),
        (False, "2026-09-07", None),  # automatic, the next working day after Friday
    )


@integration
async def test_manual_dated_work_package_switches_to_automatic_with_predecessor(
    openproject_target, new_wp
):
    """The server instructions (#183): from OpenProject 15 on, a new
    predecessor switches even a dated, manually scheduled successor to
    automatic and moves it; 14 leaves it manual with its dates."""
    a = await new_wp("predecessor of a manual one")
    await _set_dates(a, PRED_START, PRED_DUE)
    b = await new_wp("manual successor")
    # Monday to Wednesday of the predecessor's week: 3 working days.
    await _set_dates(b, PRED_START, "2026-09-02")
    await update_work_package.fn(work_package_id=b, schedule_manually=True)
    before = await _read(b)
    assert before.get("scheduleManually") is True, before.get("scheduleManually")

    await create_work_package_relation.fn(from_id=b, to_id=a, type="follows")
    after = await _read(b)

    if _major(openproject_target) == 14:
        confirmed = (True, PRED_START, "2026-09-02")  # manual, dates kept
    else:
        # Automatic, moved after Friday. _set_dates ignores non-working days,
        # so B keeps a 3-calendar-day span starting on Saturday.
        confirmed = (False, "2026-09-05", "2026-09-07")
    _confirmed_or_record(
        openproject_target,
        "the manual successor's (scheduleManually, start, due) after the relation",
        (after.get("scheduleManually"), after.get("startDate"), after.get("dueDate")),
        confirmed,
    )


# --- hierarchy ----------------------------------------------------------------


@integration
async def test_child_created_without_dates_under_a_parent_with_dates(
    openproject_target, new_wp
):
    parent = await new_wp("dated parent")
    await _set_dates(parent, PRED_START, PRED_DUE)

    child = await new_wp("dateless child", parent_id=parent)

    stored_parent = await _read(parent)
    stored_child = await _read(child)
    assert _link(stored_child, "parent") == parent
    # 14-17: the child takes the parent's dates and the parent keeps them.
    _confirmed_or_record(
        openproject_target,
        "(parent start, parent due, child start, child due) after creating the child",
        (
            stored_parent.get("startDate"),
            stored_parent.get("dueDate"),
            stored_child.get("startDate"),
            stored_child.get("dueDate"),
        ),
        (PRED_START, PRED_DUE, PRED_START, PRED_DUE),
    )


# --- assignee and version -----------------------------------------------------


@integration
async def test_assignee_and_version_set_on_create_and_cleared(
    openproject_target, new_wp
):
    client = get_client()
    pid = openproject_target.project_id
    user = await _admin_user_id()
    # Assignable only as a project member with an assignable role.
    membership = None
    memberships = await client._request(
        "GET",
        "/memberships?filters="
        + quote(
            json.dumps(
                [
                    {"project": {"operator": "=", "values": [str(pid)]}},
                    {"principal": {"operator": "=", "values": [str(user)]}},
                ]
            )
        ),
    )
    if not (memberships.get("_embedded") or {}).get("elements"):
        membership = await client.create_membership(
            {"project_id": pid, "user_id": user, "role_ids": [await _role_id()]}
        )
    version = await client.create_version(
        pid, {"name": f"[unreached] {secrets.token_hex(3)}"}
    )
    wp = None
    try:
        wp = await new_wp(
            "assignee and version", assignee_id=user, version_id=version["id"]
        )
        stored = await _read(wp)
        assert _link(stored, "assignee") == user, stored["_links"].get("assignee")
        assert _version(stored) == version["id"], stored["_links"]

        await update_work_package.fn(work_package_id=wp, clear=["assignee", "version"])
        cleared = await _read(wp)
        assert _link(cleared, "assignee") is None, cleared["_links"].get("assignee")
        assert _version(cleared) is None, cleared["_links"]
    finally:
        if wp is not None:  # the version can only go once nothing uses it
            await delete_work_package.fn(wp)
        with contextlib.suppress(Exception):
            await client._request("DELETE", f"/versions/{version['id']}")
        if membership is not None:
            await client.delete_membership(membership["id"])


# --- duplicate check ----------------------------------------------------------


@integration
async def test_duplicate_check_finds_closed_work_only_with_active_only_false(
    openproject_target, new_wp
):
    client = get_client()
    token = f"dupcheck-{secrets.token_hex(4)}"
    wp = await new_wp(f"{token} already done")
    statuses = (await client._request("GET", "/statuses"))["_embedded"]["elements"]
    closed = min(s["id"] for s in statuses if s.get("isClosed"))
    await update_work_package.fn(work_package_id=wp, status_id=closed)
    assert _link(await _read(wp), "status") == closed

    def shows(text: str) -> bool:
        return re.search(rf"#{wp}\b", text) is not None

    assert not shows(await search_work_packages.fn(query=token))
    assert shows(await search_work_packages.fn(query=token, active_only=False))

    pid = openproject_target.project_id
    listing = {"project_id": pid, "page_size": 100, "sort_by": "-created_at"}
    assert not shows(await list_work_packages.fn(**listing))
    assert shows(await list_work_packages.fn(active_only=False, **listing))


# --- the recording helper (no server needed) ----------------------------------


class _Target:
    def __init__(self, core_version: str | None) -> None:
        self.core_version = core_version


@pytest.mark.parametrize("version", ["14.6.3", "15.5.1", "16.6.10", "17.9.8"])
def test_confirmed_or_record_asserts_on_every_confirmed_major(version):
    target = _Target(version)
    _confirmed_or_record(target, "x", 1, 1)  # a match passes
    with pytest.raises(AssertionError, match="x: expected 1, got 2"):
        _confirmed_or_record(target, "x", 2, 1)


@pytest.mark.parametrize("version", ["13.4.0", "18.0.0", None, "nightly"])
def test_confirmed_or_record_warns_on_other_or_unknown_versions(version):
    target = _Target(version)
    _confirmed_or_record(target, "x", 1, 1)
    with pytest.warns(UserWarning, match=r": x is 2 .*recorded, not asserted"):
        _confirmed_or_record(target, "x", 2, 1)
