"""Whether a work package's status is closed, and its parent's project-based
ID (#569). Network-free.

- Closed-ness is the status's own setting (isClosed), not its name: a
  status named "Done" can be open, and "Rejected" closed. A single work
  package embeds it; a list reads it from GET /statuses, kept per client
  (``services.statuses``), and an unreadable one is null, not a failure.
- The parent link carries the parent's displayId from OpenProject 17.5 on:
  published next to its ID, and printed where it differs from it.
"""

import copy

import pytest
from fixtures import hal

from openproject_mcp.api.errors import ServerError
from openproject_mcp.mapping import work_packages as wp_mapping
from openproject_mcp.services import statuses as status_queries

# A status named as done that is open, and one named otherwise that is
# closed: the name says nothing either way (#569).
STATUSES = [
    {"id": 1, "name": "New", "position": 1, "isClosed": False, "isDefault": True},
    {"id": 12, "name": "Done", "position": 2, "isClosed": False, "isDefault": False},
    {
        "id": 14,
        "name": "Rejected",
        "position": 3,
        "isClosed": True,
        "isDefault": False,
    },
]


def _listed(wp_id, status_id, title, **links):
    return hal.listed_work_package(
        wp_id,
        f"Work {wp_id}",
        _links={
            "status": {"href": f"/api/v3/statuses/{status_id}", "title": title},
            **links,
        },
    )


ROWS = [_listed(1, 12, "Done"), _listed(2, 14, "Rejected"), _listed(3, 1, "New")]


def _single(status, **fields):
    """A work package as GET /work_packages/{id} sends it, embedding
    ``status``."""
    wp = hal.work_package(7, "Single", **fields)
    wp["_embedded"]["status"] = status
    return wp


class _Client:
    """Serves ``rows`` to the list tools and ``statuses`` to GET /statuses,
    counting its reads; ``failing`` makes that read fail."""

    def __init__(self, rows=ROWS, statuses=STATUSES, failing=False):
        self.rows = [copy.deepcopy(row) for row in rows]
        self.statuses = statuses
        self.failing = failing
        self.status_reads = 0

    async def get_work_packages(self, **kwargs):
        return hal.collection(copy.deepcopy(self.rows))

    async def get_statuses(self):
        self.status_reads += 1
        if self.failing:
            raise ServerError(503, "Service Unavailable")
        return hal.collection(copy.deepcopy(self.statuses))


# --- the lists: read from the statuses, not the name ---------------------------


async def test_a_listed_status_is_closed_by_its_setting_not_its_name(tool_text):
    """Fails without #569: "Done" read as closed, "Rejected" as open."""
    text = await tool_text("list_work_packages", _Client(), active_only=False)
    assert "**Status**: Done (ID: 12)\n" in text
    assert "### ✅ #1" not in text
    assert "### ✅ #2: Work 2\n**Status**: Rejected (ID: 14) (CLOSED)\n" in text
    assert "**Status**: New (ID: 1)\n" in text


async def test_a_list_publishes_whether_each_status_is_closed(call_tool):
    result = await call_tool("list_work_packages", {"active_only": False}, _Client())
    items = result.structured_content["items"]
    assert [item["is_closed"] for item in items] == [False, True, False]


async def test_an_unreadable_status_list_leaves_closedness_unknown(call_tool):
    """A failed read doesn't fail the list: whether each is closed is null,
    and the text says it is unknown."""
    client = _Client(failing=True)
    result = await call_tool("list_work_packages", {"active_only": False}, client)
    assert not result.is_error
    items = result.structured_content["items"]
    assert [item["is_closed"] for item in items] == [None, None, None]
    text = result.content[0].text
    assert "**Status**: Done (ID: 12) (open or closed: not known)\n" in text
    assert "✅ #" not in text


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("search_work_packages", {"query": "Work"}),
        ("list_work_package_children", {"work_package_id": 9}),
    ],
)
async def test_every_list_reads_whether_its_statuses_are_closed(
    tool, arguments, call_tool
):
    client = _Client()

    async def children(parent_id, offset=None, page_size=None):
        return await client.get_work_packages()

    client.list_work_package_children = children
    result = await call_tool(tool, arguments, client)
    items = result.structured_content["items"]
    assert [item["is_closed"] for item in items] == [False, True, False]
    assert "Rejected (ID: 14) (CLOSED)" in result.content[0].text


# --- the statuses read: kept 5 minutes per client, again for a new status --------


class _Clock:
    """A monotonic clock the test moves by hand."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    fake = _Clock()
    monkeypatch.setattr(status_queries, "_clock", fake)
    return fake


async def test_the_statuses_are_read_once_per_client_while_kept(clock):
    client = _Client()
    first = await status_queries.closed_statuses(client, ROWS)
    clock.now += status_queries.KEPT_SECONDS - 1
    second = await status_queries.closed_statuses(client, ROWS)
    assert first == second == {1: False, 12: False, 14: True}
    assert client.status_reads == 1


async def test_an_older_answer_is_read_again(clock):
    """An administrator's change to a status's closed setting shows once the
    kept answer is 5 minutes old."""
    assert status_queries.KEPT_SECONDS == 300
    client = _Client()
    assert (await status_queries.closed_statuses(client, ROWS))[12] is False
    client.statuses = [{**STATUSES[1], "isClosed": True}, STATUSES[0], STATUSES[2]]
    clock.now += status_queries.KEPT_SECONDS
    assert (await status_queries.closed_statuses(client, ROWS))[12] is True
    assert client.status_reads == 2
    # The new answer is kept from its own read on.
    clock.now += status_queries.KEPT_SECONDS - 1
    await status_queries.closed_statuses(client, ROWS)
    assert client.status_reads == 2


async def test_a_failed_refresh_keeps_answering_from_the_kept_answer(clock):
    """The kept answer still answers for the statuses it has, a status it
    lacks is unknown, and the failure isn't kept: the next call tries
    again."""
    client = _Client()
    await status_queries.closed_statuses(client, ROWS)
    client.failing = True
    clock.now += status_queries.KEPT_SECONDS
    rows = [*ROWS, _listed(4, 15, "Won't fix")]
    found = await status_queries.closed_statuses(client, rows)
    assert found == {1: False, 12: False, 14: True}
    assert client.status_reads == 2
    await status_queries.closed_statuses(client, ROWS)
    assert client.status_reads == 3


async def test_a_fault_reading_the_statuses_propagates():
    """Only OpenProject's errors leave closed-ness unknown: anything else is
    a fault of op-mcp's, and fails the call."""

    class Faulty(_Client):
        async def get_statuses(self):
            raise ValueError("a bug")

    with pytest.raises(ValueError, match="a bug"):
        await status_queries.closed_statuses(Faulty(), ROWS)


async def test_a_status_not_read_before_reads_them_again():
    """One an administrator added since the last read."""
    client = _Client()
    await status_queries.closed_statuses(client, ROWS)
    client.statuses = [
        *STATUSES,
        {"id": 15, "name": "Won't fix", "isClosed": True},
    ]
    found = await status_queries.closed_statuses(client, [_listed(4, 15, "Won't fix")])
    assert found == {15: True}
    assert client.status_reads == 2


async def test_a_failed_read_is_not_kept():
    client = _Client(failing=True)
    assert await status_queries.closed_statuses(client, ROWS) == {}
    client.failing = False
    assert await status_queries.closed_statuses(client, ROWS) == {
        1: False,
        12: False,
        14: True,
    }
    assert client.status_reads == 2


async def test_a_status_the_list_lacks_is_unknown():
    client = _Client()
    found = await status_queries.closed_statuses(client, [_listed(4, 99, "Gone")])
    assert found == {}
    item = wp_mapping.work_package_item(_listed(4, 99, "Gone"), closed=found)
    assert item.is_closed is None


@pytest.mark.parametrize(
    "rows",
    [[], [_single(STATUSES[2])]],
    ids=["no work packages", "status embedded"],
)
async def test_no_read_when_no_status_needs_it(rows):
    client = _Client()
    assert await status_queries.closed_statuses(client, rows) == {}
    assert client.status_reads == 0


def test_an_embedded_status_is_read_before_the_statuses_list():
    """The status a single work package embeds is the live answer."""
    wp = _single({"id": 12, "name": "Done", "isClosed": True})
    assert wp_mapping.work_package_item(wp, closed={12: False}).is_closed is True


# --- get_work_package: the embedded status ---------------------------------------


@pytest.mark.parametrize(
    ("is_closed", "line"),
    [
        (True, "**Status**: Done (ID: 12) (CLOSED)\n"),
        (False, "**Status**: Done (ID: 12)\n"),
    ],
)
async def test_get_work_package_says_whether_its_status_is_closed(
    is_closed, line, call_tool
):
    single = _single({"id": 12, "name": "Done", "isClosed": is_closed})

    class Client:
        async def get_work_package(self, wp_id):
            return copy.deepcopy(single)

    result = await call_tool("get_work_package", {"work_package_id": 7}, Client())
    assert result.structured_content["is_closed"] is is_closed
    assert line in result.content[0].text


# --- the parent's project-based ID (17.5+) -----------------------------------------

PARENT = {"href": "/api/v3/work_packages/9", "title": "Bench", "displayId": "OPT-9"}


async def test_a_parent_shows_its_project_based_id(call_tool):
    client = _Client(rows=[_listed(1, 1, "New", parent=PARENT)])
    result = await call_tool("list_work_packages", {}, client)
    assert result.structured_content["items"][0]["parent"] == {
        "id": 9,
        "name": "Bench",
        "display_id": "OPT-9",
    }
    assert "  Parent: OPT-9 (#9) Bench\n" in result.content[0].text


async def test_get_work_package_shows_its_parents_project_based_id(call_tool):
    single = _single(STATUSES[0], _links={"parent": PARENT})

    class Client:
        async def get_work_package(self, wp_id):
            return copy.deepcopy(single)

    result = await call_tool("get_work_package", {"work_package_id": 7}, Client())
    assert result.structured_content["parent"]["display_id"] == "OPT-9"
    assert "**Parent**: OPT-9 (#9) Bench\n" in result.content[0].text


@pytest.mark.parametrize(
    ("link", "parent"),
    [
        # 17.5+ on an instance with classic IDs: the number as text
        (
            {**PARENT, "displayId": "9"},
            {"id": 9, "name": "Bench", "display_id": "9"},
        ),
        # before 17.5: no displayId on the link
        (
            {"href": "/api/v3/work_packages/9", "title": "Bench"},
            {"id": 9, "name": "Bench", "display_id": None},
        ),
        # one the API key can't see
        (
            {"href": "urn:openproject-org:api:v3:undisclosed", "title": "Hidden"},
            {"id": None, "name": None, "display_id": None},
        ),
    ],
    ids=["same as the ID", "not sent", "undisclosed"],
)
def test_a_parent_without_a_project_based_id(link, parent):
    item = wp_mapping.work_package_item(
        _listed(1, 1, "New", parent=link), closed={1: False}
    )
    assert item.parent is not None
    assert item.parent.model_dump() == parent
