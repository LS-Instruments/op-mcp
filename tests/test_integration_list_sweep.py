"""Every list_work_packages filter and sort_by value, once, against a real OpenProject (#179).

The production test of 2026-12-02 found a filter that had never run against a
real server (no_parent_only, #173): unit tests only check the query we build,
not whether OpenProject accepts it. This sweep runs each filter parameter and
each sort_by value once and checks that the call is not an error and that the
results meet the filter.

It guards itself against drift: the filters and sort values come from the
registered tool's parameter schema, so a filter or sort value added later
without a case here fails (test_every_filter_has_a_live_case, which also runs
in the unit suite, and the sweep itself).

How a case is checked: a small dataset of work packages with known fields is
created once per module (subjects carry a random marker). Each case lists with
one filter, and the work packages of the dataset in the answer must be exactly
those whose state, read back from the server, meets the filter. Sort cases
check the order of the dataset's work packages against their stored values.

Runs only against a disposable container (CI: OpenProject 15-18):

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_list_sweep.py -m integration -v
"""

import asyncio
import contextlib
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

import openproject_mcp.server as server
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.server import get_client

integration = pytest.mark.integration

# Parameters of list_work_packages that are not filters: the scope every case
# uses, paging, and the order (swept on its own below).
NOT_FILTERS = {"project_id", "offset", "page_size", "sort_by"}


def _tool_params() -> dict[str, Any]:
    tool = asyncio.run(server.mcp.get_tool("list_work_packages"))
    assert tool is not None
    return dict(tool.parameters["properties"])


def _filter_params() -> list[str]:
    return [name for name in _tool_params() if name not in NOT_FILTERS]


def _sort_values() -> list[str]:
    schema = _tool_params()["sort_by"]
    for option in schema.get("anyOf", [schema]):
        if "enum" in option:
            return list(option["enum"])
    raise AssertionError(f"sort_by lists no values: {schema}")


# --- the dataset ------------------------------------------------------------


def _href_id(link: dict[str, Any] | None) -> int | None:
    href = (link or {}).get("href")
    return int(str(href).rstrip("/").rsplit("/", 1)[-1]) if href else None


def _link(wp: dict[str, Any], name: str) -> int | None:
    return _href_id((wp.get("_links") or {}).get(name))


def _version(wp: dict[str, Any]) -> int | None:
    """The ``version`` link, or on 17.9+ the first of ``targetVersions`` (#161)."""
    links = wp.get("_links") or {}
    if "version" in links:
        return _href_id(links["version"])
    targets = links.get("targetVersions") or []
    return _href_id(targets[0]) if targets else None


def _wp_id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse a work package id from: {text!r}"
    return int(match.group(1))


@dataclass
class Dataset:
    """Work packages with known fields, keyed by label."""

    project_id: int
    marker: str
    today: date  # the server's (UTC) date when the dataset was made
    ids: dict[str, int] = field(default_factory=dict)
    closed_status: int = 0
    other_type: int = 0
    high_priority: int = 0
    assignee: int = 0
    author: int = 0
    non_author: int = 0  # a member who created none of the dataset
    version: int = 0
    category: int = 0
    memberships: list[int] = field(default_factory=list)
    users: list[int] = field(default_factory=list)
    priority_position: dict[int, int] = field(default_factory=dict)
    closed_statuses: set[int] = field(default_factory=set)

    def label(self, wp_id: int) -> str | None:
        return next((k for k, v in self.ids.items() if v == wp_id), None)

    async def state(self) -> dict[str, dict[str, Any]]:
        """Each work package as the server stores it now."""
        client = get_client()
        read = await asyncio.gather(
            *(client.get_work_package(i) for i in self.ids.values())
        )
        return dict(zip(self.ids, read, strict=True))

    def is_open(self, wp: dict[str, Any]) -> bool:
        return _link(wp, "status") not in self.closed_statuses


# Labels and what the dataset gives each (besides the defaults: open, Normal
# priority, the project's first type, no dates, unassigned, no version):
#   top     a parent; kid1, kid2 its children
#   late    due 10 days ago, highest priority, assigned, 30 % done
#   soon    due in 5 days, another type, the version, the category, 80 %
#           done
#   later   due in 60 days, lowest priority
#   done    closed, due 10 days ago
#   byuser  created by another user (the author_id case); everything else
#           is created by the API user, the seeded admin (#249)
#   old     created and last updated OLD_DAYS days ago (the created/updated
#           cases: everything else was made just now)
_DATASETS: dict[int, Dataset] = {}

OLD_DAYS = 10


async def _set(wp_id: int, **attributes: Any) -> dict[str, Any]:
    """PATCH plain attributes; dates on non-working days stay where they are."""
    client = get_client()
    wp = await client.get_work_package(wp_id)
    body = {"lockVersion": wp["lockVersion"], **attributes}
    if "dueDate" in attributes or "startDate" in attributes:
        body["ignoreNonWorkingDays"] = True
    saved = await client._request("PATCH", f"/work_packages/{wp_id}", body)
    for key, value in attributes.items():
        assert saved.get(key) == value, (key, saved.get(key))
    return saved


async def _build(op_tool: Any, ds: Dataset, type_id: int, instance: Any) -> None:
    client = get_client()
    pid = ds.project_id

    statuses = (await client._request("GET", "/statuses"))["_embedded"]["elements"]
    ds.closed_statuses = {s["id"] for s in statuses if s.get("isClosed")}
    assert ds.closed_statuses, "OpenProject has no closed status"
    ds.closed_status = min(ds.closed_statuses)

    priorities = (await client.get_priorities())["_embedded"]["elements"]
    ds.priority_position = {p["id"]: p["position"] for p in priorities}
    by_position = sorted(priorities, key=lambda p: p["position"])
    lowest, highest = by_position[0]["id"], by_position[-1]["id"]
    ds.high_priority = highest

    types = (await client._request("GET", f"/projects/{pid}/types"))["_embedded"][
        "elements"
    ]
    others = [t["id"] for t in types if t["id"] != type_id and not t.get("isMilestone")]
    assert others, f"the project has no second non-milestone type: {types}"
    ds.other_type = others[0]

    # The assignee, the API user, must be a project member with an
    # assignable role: OpenProject makes no admin a member of the projects
    # it creates.
    ds.assignee = int((await client._request("GET", "/users/me"))["id"])
    roles = (await client._request("GET", "/roles"))["_embedded"]["elements"]
    role = next((r["id"] for r in roles if r.get("name") == "Member"), None)
    assert role, f"no 'Member' role: {[r.get('name') for r in roles]}"
    with contextlib.suppress(Exception):  # already a member: fine
        membership = await client.create_membership(
            {"project_id": pid, "user_id": ds.assignee, "role_ids": [role]}
        )
        ds.memberships.append(membership["id"])

    # The author_id case needs work by another user than the API user, who
    # creates the rest; its none-match case needs a member who created none.
    # The author filter accepts project members only ("Author filter has
    # invalid values"). The bystander's key is never used, so it gets none.
    user = await asyncio.to_thread(instance.create_user_with_token)
    bystander = await asyncio.to_thread(instance.create_user_with_token, token=False)
    for member in (user, bystander):
        ds.users.append(member["id"])
        membership = await client.create_membership(
            {"project_id": pid, "user_id": member["id"], "role_ids": [role]}
        )
        ds.memberships.append(membership["id"])
    ds.author, ds.non_author = user["id"], bystander["id"]

    version = await client.create_version(pid, {"name": f"{ds.marker} v"})
    ds.version = version["id"]
    # The API only reads categories (#571): the harness makes one.
    name = f"{ds.marker} category"
    ds.category = (await asyncio.to_thread(instance.create_categories, pid, name))[name]

    async def create(label: str, **kwargs: Any) -> int:
        kwargs.setdefault("type_id", type_id)
        text = await op_tool(
            "create_work_package",
            project_id=pid,
            subject=f"{ds.marker} {label}",
            **kwargs,
        )
        ds.ids[label] = _wp_id(text)
        return ds.ids[label]

    late = (ds.today - timedelta(days=10)).isoformat()
    top = await create("top")
    await create("kid1", parent_id=top)
    await create("kid2", parent_id=top)
    await create("late", priority_id=highest, assignee_id=ds.assignee)
    await _set(ds.ids["late"], dueDate=late)
    await op_tool(
        "update_work_package", work_package_id=ds.ids["late"], percentage_done=30
    )
    await create(
        "soon", version_id=ds.version, type_id=ds.other_type, category_id=ds.category
    )
    await _set(ds.ids["soon"], dueDate=(ds.today + timedelta(days=5)).isoformat())
    await op_tool(
        "update_work_package", work_package_id=ds.ids["soon"], percentage_done=80
    )
    await create("later", priority_id=lowest)
    await _set(ds.ids["later"], dueDate=(ds.today + timedelta(days=60)).isoformat())
    await create("done")
    await _set(ds.ids["done"], dueDate=late)
    await op_tool(
        "update_work_package",
        work_package_id=ds.ids["done"],
        status_id=ds.closed_status,
    )
    user_client = OpenProjectClient(instance.url, user["api_key"])
    try:
        by_user = await user_client.create_work_package(
            {"project": pid, "subject": f"{ds.marker} byuser", "type": type_id}
        )
    finally:
        await user_client.aclose()
    ds.ids["byuser"] = by_user["id"]
    # Last, so nothing after it updates it again. The API can't set either
    # timestamp, so the harness writes them inside the container.
    await create("old")
    await asyncio.to_thread(instance.backdate_work_package, ds.ids["old"], OLD_DAYS)

    # The fields the cases rely on, as stored.
    state = await ds.state()
    assert _link(state["byuser"], "author") == ds.author
    assert _link(state["top"], "author") == ds.assignee  # the API user
    assert _link(state["done"], "status") == ds.closed_status
    assert _link(state["late"], "assignee") == ds.assignee
    assert _version(state["soon"]) == ds.version
    assert _link(state["soon"], "category") == ds.category
    assert _link(state["soon"], "type") == ds.other_type
    assert _link(state["kid1"], "parent") == top
    old = ds.today - timedelta(days=OLD_DAYS)
    assert _created(state["old"]) <= old, state["old"]["createdAt"]
    assert _updated(state["old"]) <= old, state["old"]["updatedAt"]
    assert all(
        _created(wp) >= ds.today - timedelta(days=1)
        for wp in state.values()
        if wp is not state["old"]
    )


@pytest.fixture(scope="module")
def _dataset_cleanup(openproject_instance):
    """Delete the datasets this module made (synchronously, at module end)."""
    yield
    if openproject_instance is None:
        return
    for ds in _DATASETS.values():
        for wp_id in reversed(list(ds.ids.values())):
            with contextlib.suppress(Exception):
                openproject_instance.request("DELETE", f"/work_packages/{wp_id}")
        paths = [f"/versions/{ds.version}"] if ds.version else []
        paths += [f"/memberships/{m}" for m in ds.memberships]
        paths += [f"/users/{u}" for u in ds.users]
        for path in paths:
            with contextlib.suppress(Exception):
                openproject_instance.request("DELETE", path)
    _DATASETS.clear()


@pytest.fixture
async def dataset(
    openproject_target, openproject_instance, _dataset_cleanup, op_tool
) -> Dataset:
    if openproject_target.source != "docker":
        pytest.skip("needs a disposable instance: other work could match the filters")
    ds = _DATASETS.get(openproject_target.project_id)
    if ds is None:
        ds = Dataset(
            project_id=openproject_target.project_id,
            marker=f"sweep-{secrets.token_hex(3)}",
            today=datetime.now(UTC).date(),
        )
        _DATASETS[ds.project_id] = ds  # registered first: cleanup sees partial builds
        await _build(op_tool, ds, openproject_target.type_id, openproject_instance)
    return ds


# --- the filter cases -------------------------------------------------------

# A case: (extra arguments for list_work_packages, predicate over a stored
# work package that says whether it meets the filter). Most cases leave
# active_only at its default (true), so their predicates include is_open.
Predicate = Callable[[Dataset, dict[str, Any]], bool]
Case = Callable[[Dataset], tuple[dict[str, Any], Predicate]]


def _due(wp: dict[str, Any]) -> date | None:
    return date.fromisoformat(wp["dueDate"]) if wp.get("dueDate") else None


def _created(wp: dict[str, Any]) -> date:
    return datetime.fromisoformat(wp["createdAt"].replace("Z", "+00:00")).date()


def _updated(wp: dict[str, Any]) -> date:
    return datetime.fromisoformat(wp["updatedAt"].replace("Z", "+00:00")).date()


def _pct(wp: dict[str, Any]) -> int | None:
    return wp.get("percentageDone")


CASES: dict[str, Case] = {
    "active_only": lambda ds: ({"active_only": False}, lambda ds, wp: True),
    "assignee_id": lambda ds: (
        {"assignee_id": ds.assignee},
        lambda ds, wp: ds.is_open(wp) and _link(wp, "assignee") == ds.assignee,
    ),
    "priority_ids": lambda ds: (
        {"priority_ids": [ds.high_priority]},
        lambda ds, wp: ds.is_open(wp) and _link(wp, "priority") == ds.high_priority,
    ),
    "type_ids": lambda ds: (
        {"type_ids": [ds.other_type]},
        lambda ds, wp: ds.is_open(wp) and _link(wp, "type") == ds.other_type,
    ),
    "status_ids": lambda ds: (
        {"status_ids": [ds.closed_status]},
        lambda ds, wp: _link(wp, "status") == ds.closed_status,
    ),
    "version_ids": lambda ds: (
        {"version_ids": [ds.version]},
        lambda ds, wp: ds.is_open(wp) and _version(wp) == ds.version,
    ),
    "category_ids": lambda ds: (
        {"category_ids": [ds.category]},
        lambda ds, wp: ds.is_open(wp) and _link(wp, "category") == ds.category,
    ),
    "due_before": lambda ds: (
        {"due_before": (ds.today - timedelta(days=1)).isoformat()},
        lambda ds, wp: (
            ds.is_open(wp) and (_due(wp) or date.max) <= ds.today - timedelta(days=1)
        ),
    ),
    "due_after": lambda ds: (
        {"due_after": (ds.today + timedelta(days=1)).isoformat()},
        lambda ds, wp: (
            ds.is_open(wp) and (_due(wp) or date.min) >= ds.today + timedelta(days=1)
        ),
    ),
    "due_within_days": lambda ds: (
        {"due_within_days": 30},
        lambda ds, wp: (
            ds.is_open(wp)
            and ds.today <= (_due(wp) or date.min) <= ds.today + timedelta(days=30)
        ),
    ),
    "created_after": lambda ds: (
        # A day back: the server's date and the filter's day boundary may
        # differ from this machine's near midnight.
        {"created_after": (ds.today - timedelta(days=1)).isoformat()},
        lambda ds, wp: ds.is_open(wp) and _created(wp) >= ds.today - timedelta(days=1),
    ),
    "created_within_days": lambda ds: (
        {"created_within_days": 1},
        lambda ds, wp: ds.is_open(wp) and _created(wp) >= ds.today - timedelta(days=1),
    ),
    "updated_after": lambda ds: (
        {"updated_after": (ds.today - timedelta(days=1)).isoformat()},
        lambda ds, wp: ds.is_open(wp) and _updated(wp) >= ds.today - timedelta(days=1),
    ),
    "unassigned_only": lambda ds: (
        {"unassigned_only": True},
        lambda ds, wp: ds.is_open(wp) and _link(wp, "assignee") is None,
    ),
    "overdue_only": lambda ds: (
        {"overdue_only": True},
        lambda ds, wp: ds.is_open(wp) and (_due(wp) or date.max) < ds.today,
    ),
    # A null % complete (without work) meets neither bound.
    "percentage_done_min": lambda ds: (
        {"percentage_done_min": 50},
        lambda ds, wp: ds.is_open(wp) and _pct(wp) is not None and _pct(wp) >= 50,
    ),
    "percentage_done_max": lambda ds: (
        {"percentage_done_max": 50},
        lambda ds, wp: ds.is_open(wp) and _pct(wp) is not None and _pct(wp) <= 50,
    ),
    "author_id": lambda ds: (
        {"author_id": ds.author},
        lambda ds, wp: ds.is_open(wp) and _link(wp, "author") == ds.author,
    ),
    "parent_id": lambda ds: (
        {"parent_id": ds.ids["top"]},
        lambda ds, wp: ds.is_open(wp) and _link(wp, "parent") == ds.ids["top"],
    ),
    # The server's own filter answers HTTP 400 (#173), so the tool picks the
    # top-level rows itself; checked here on every supported version.
    "no_parent_only": lambda ds: (
        {"no_parent_only": True},
        lambda ds, wp: ds.is_open(wp) and _link(wp, "parent") is None,
    ),
}

# Extra calls whose answer must hold none of the dataset: a filter that
# matched everything would pass its case above, but not these. (The
# created/updated cases also fail on such a filter: they must leave out "old".)
NONE_MATCH: dict[str, Callable[[Dataset], dict[str, Any] | None]] = {
    "created_after": lambda ds: {"created_after": "2999-01-01"},
    "updated_after": lambda ds: {"updated_after": "2999-01-01"},
    "author_id": lambda ds: {"author_id": ds.non_author},
}


def test_every_filter_has_a_live_case():
    """A filter added to list_work_packages needs a live case here (#179)."""
    params = set(_tool_params())
    assert params >= NOT_FILTERS, NOT_FILTERS - params
    assert set(_filter_params()) == set(CASES), (
        f"no live case for {sorted(set(_filter_params()) - set(CASES))}; "
        f"case for a parameter that no longer exists: "
        f"{sorted(set(CASES) - set(_filter_params()))}"
    )
    assert set(NONE_MATCH) <= set(CASES)
    # Every sort value maps to a stored attribute (see _SORT_KEYS).
    assert {v.removeprefix("-") for v in _sort_values()} == set(_SORT_KEYS)


def _listed_ids(text: str) -> list[int]:
    """Work package IDs in the order the listing shows them (one heading each)."""
    return [int(i) for i in dict.fromkeys(re.findall(r"#(\d+):", text))]


async def _list(op_tool: Any, ds: Dataset, **kwargs: Any) -> list[str]:
    """The dataset's labels in a list_work_packages answer, in its order."""
    text = await op_tool(
        "list_work_packages", project_id=ds.project_id, page_size=100, **kwargs
    )
    labels = [ds.label(i) for i in _listed_ids(text)]
    return [label for label in labels if label is not None]


@integration
@pytest.mark.parametrize("name", _filter_params())
async def test_filter_runs_live_and_results_meet_it(name, dataset, op_tool):
    case = CASES.get(name)
    assert case, f"list_work_packages.{name} has no live case in CASES (#179)"
    kwargs, meets = case(dataset)
    listed = await _list(op_tool, dataset, **kwargs)  # a ToolError fails the test

    state = await dataset.state()
    expected = {label for label, wp in state.items() if meets(dataset, wp)}
    assert expected, f"{name}: the dataset has nothing the filter should find"
    assert set(listed) == expected, (name, kwargs, sorted(listed), sorted(expected))
    assert len(listed) == len(set(listed)), listed

    if name in NONE_MATCH and (none_kwargs := NONE_MATCH[name](dataset)):
        assert await _list(op_tool, dataset, **none_kwargs) == [], none_kwargs


@integration
async def test_created_within_days_wins_over_created_after(dataset, op_tool):
    """created_after is ignored when created_within_days is set (as documented):
    a created_after no work meets doesn't empty the answer."""
    listed = await _list(
        op_tool,
        dataset,
        created_within_days=1,
        created_after="2999-01-01",
        active_only=False,
    )
    state = await dataset.state()
    assert set(listed) == set(state) - {"old"}, sorted(listed)


@integration
async def test_each_listed_work_package_says_whether_it_is_closed(dataset, op_tool):
    """Closed or open is the status's own setting, read from the statuses
    list (#569): "(CLOSED)" follows exactly the dataset's closed ones."""
    text = await op_tool(
        "list_work_packages",
        project_id=dataset.project_id,
        page_size=100,
        active_only=False,
    )
    state = await dataset.state()
    for block in re.split(r"^(?=### )", text, flags=re.M)[1:]:
        head = re.match(r"### \S+ (?:\S+ \()?#(\d+)\)?: ", block)
        assert head, block
        label = dataset.label(int(head.group(1)))
        if label is None:
            continue
        status = re.search(r"^\*\*Status\*\*: (.*)$", block, re.M)
        assert status, block
        closed = not dataset.is_open(state[label])
        assert status.group(1).endswith(" (CLOSED)") is closed, (label, block)
        assert "unknown" not in status.group(1), block


# --- sort_by ----------------------------------------------------------------


def _timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# sort_by value (without "-") -> the stored value it orders by. None (no due
# date, no % complete) is left out: where OpenProject puts empty values
# differs between databases and versions, and isn't part of the contract.
_SORT_KEYS: dict[str, Callable[[Dataset, dict[str, Any]], Any]] = {
    "due_date": lambda ds, wp: _due(wp),
    "created_at": lambda ds, wp: _timestamp(wp["createdAt"]),
    "updated_at": lambda ds, wp: _timestamp(wp["updatedAt"]),
    "priority": lambda ds, wp: ds.priority_position[_link(wp, "priority") or 0],
    "percentage_done": lambda ds, wp: _pct(wp),
}


@integration
@pytest.mark.parametrize("sort_by", _sort_values())
async def test_sort_by_runs_live_and_orders_results(sort_by, dataset, op_tool):
    field_name = sort_by.removeprefix("-")
    key = _SORT_KEYS.get(field_name)
    assert key, f"sort_by={sort_by!r} has no live case in _SORT_KEYS (#179)"

    listed = await _list(op_tool, dataset, active_only=False, sort_by=sort_by)
    state = await dataset.state()
    assert set(listed) == set(state), (sort_by, listed)

    keys = [key(dataset, state[label]) for label in listed]
    present = [
        (label, k) for label, k in zip(listed, keys, strict=True) if k is not None
    ]
    values = [k for _, k in present]
    assert len(set(values)) >= 2, f"{sort_by}: the dataset doesn't vary in it"
    ordered = sorted(values, reverse=sort_by.startswith("-"))
    assert values == ordered, (sort_by, present)
