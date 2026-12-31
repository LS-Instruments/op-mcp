"""The saved-query tools (#54): the views people saved, and what one finds.
Network-free.

OpenProject 15-18 send every visible query at once, answer 404 for someone
else's private one, don't page a query in manual order, and drop a filter that
no longer holds without a word.
"""

import copy
import json

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal
from pydantic import ValidationError
from result_cases import FIXTURES, VERSIONS, load
from tool_args import validate_args

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.mapping import queries as queries_mapping
from openproject_mcp.services import queries as query_services
from openproject_mcp.tools import queries

NOT_FOUND = OpenProjectAPIError(404, "The requested resource could not be found.")


def _filter(name, operator, *, values=None, linked=None):
    links = {"operator": {"href": "/api/v3/queries/operators/x", "title": operator}}
    if linked is not None:
        links["values"] = linked
    body = {"name": name, "_links": links}
    return body if values is None else body | {"values": values}


OPEN = _filter("Status", "open", linked=[])


def _query(query_id, name, *, filters=(), public=True, hidden=False, **links):
    return {
        "_type": "Query",
        "id": query_id,
        "name": name,
        "public": public,
        "hidden": hidden,
        "filters": list(filters),
        "_links": {
            "project": {"href": "/api/v3/projects/7", "title": "Bench"},
            "user": {"href": "/api/v3/users/9", "title": "Ada Lovelace"},
            "groupBy": {"href": None, "title": None},
            "sortBy": [{"href": "/api/v3/queries/sort_bys/id-asc", "title": "ID"}],
            **links,
        },
    }


def _view(query_id, kind):
    link = {"href": f"/api/v3/queries/{query_id}"}
    return {"_type": f"Views::{kind}", "id": query_id + 500, "_links": {"query": link}}


BY_HAND = [{"href": "/api/v3/queries/sort_bys/manualSorting-asc", "title": "Manual"}]


class _Queries:
    """The saved queries and their views; running one pages ``found`` work
    packages, or answers with the first ``at_most`` when it is in manual
    order, as OpenProject does."""

    def __init__(self, *listed, views=(), found=0, at_most=250, **results):
        self.listed, self.views, self.results = listed, views, results
        self.found, self.at_most = found, at_most
        self.calls = []

    async def list_queries(self, filters=None):
        self.calls.append(("queries", filters))
        return hal.collection(copy.deepcopy(list(self.listed)))

    async def list_views(self, filters=None):
        self.calls.append(("views", filters))
        if isinstance(self.views, Exception):
            raise self.views
        return hal.collection(copy.deepcopy(list(self.views)))

    async def run_query(self, query_id, offset, page_size):
        self.calls.append(("run", query_id, offset, page_size))
        query = next((q for q in self.listed if q["id"] == query_id), None)
        if query is None:
            raise NOT_FOUND
        ids = range(1, self.found + 1)
        if query_services.in_manual_order(query):
            ids = ids[: self.at_most]
        else:
            ids = ids[(offset - 1) * page_size :][:page_size]
        elements = [hal.listed_work_package(i, f"Work {i}") for i in ids]
        results = hal.collection(elements, total=self.found) | self.results
        return {**copy.deepcopy(query), "_embedded": {"results": results}}

    async def get_statuses(self):
        return hal.collection([{"id": 1, "name": "New", "isClosed": False}])


# --- listing --------------------------------------------------------------------


async def test_queries_of_the_same_name_read_apart(call_tool):
    mine = _query(31, "Late", public=False)
    group = {"href": "/api/v3/queries/group_bys/assignee", "title": "Assignee"}
    due = _filter("Finish date", "between", values=["2027-01-01", "2027-02-01"])
    who = _filter(
        "Assignee",
        "is (OR)",
        linked=[
            {"href": "/api/v3/users/me", "title": "me"},
            {"href": "/api/v3/users/12", "title": "Bo\n**Berg**"},
        ],
    )
    team = _query(32, "Late", filters=[OPEN, due, who], groupBy=group)
    client = _Queries(
        team, mine, views=[_view(31, "WorkPackagesTable"), _view(32, "Gantt")]
    )
    result = await call_tool("list_queries", {"project_id": 7}, client)
    assert result.content[0].text == (
        "✅ **Saved queries in project #7:**\n\n"
        "- **Late** (ID: 32)\n"
        "  Project: Bench (ID: 7)\n"
        "  Visible to: everyone (public)\n"
        "  Owner: Ada Lovelace (ID: 9)\n"
        "  Kind: gantt\n"
        "  Filters: Status open; Finish date between 2027-01-01, 2027-02-01; "
        'Assignee is (OR) me, "Bo **Berg**"\n'
        "  Grouped by: Assignee\n"
        "- **Late** (ID: 31)\n"
        "  Project: Bench (ID: 7)\n"
        "  Visible to: its owner only (private)\n"
        "  Owner: Ada Lovelace (ID: 9)\n"
        "  Kind: table\n"
        "  Filters: none (every work package, open and closed)\n"
        "\n📄 **Pagination**: Showing 1-2 of 2 saved queries total: the whole list\n"
    )
    first, second = result.structured_content["items"]
    assert first["filters"][2]["values"] == ["me", "Bo\n**Berg**"]
    assert (first["kind"], first["group_by"]) == ("gantt", "Assignee")
    assert (second["public"], second["filters"]) == (False, [])
    # One request for the kinds of all of them, in the same project.
    sent = '[{"project_id": {"operator": "=", "values": ["7"]}}]'
    assert client.calls == [("queries", sent), ("views", sent)]


async def test_a_query_outside_any_project(call_tool):
    everywhere = _query(33, "Everything", project={"href": None})
    client = _Queries(everywhere, views=[_view(33, "TeamPlanner")])
    result = await call_tool("list_queries", {}, client)
    text = result.content[0].text
    assert "  Project: none (covers every project)\n" in text
    assert "  Kind: team_planner\n" in text
    assert result.structured_content["items"][0]["project"] is None
    assert client.calls[0] == ("queries", None)


async def test_queries_without_a_view_are_counted_not_listed(call_tool):
    column = _query(34, "Short list", hidden=True)
    result = await call_tool("list_queries", {}, _Queries(column))
    assert result.structured_content["items"] == []
    text = result.content[0].text
    assert text.startswith("No saved queries found that this API key can see.\n")
    assert "1 query that isn't a saved view is left out" in text


@pytest.mark.parametrize("project_id", [None, 7])
async def test_a_long_list_is_cut_and_says_so(call_tool, project_id):
    listed = [_query(i, f"View {i}") for i in range(1, 104)]
    arguments = {} if project_id is None else {"project_id": project_id}
    result = await call_tool("list_queries", arguments, _Queries(*listed))
    page = result.structured_content["page"]
    assert (page["count"], page["total"], page["truncated"]) == (100, 103, True)
    text = result.content[0].text
    assert "Showing 100 of 103 saved queries: the list was cut" in text
    assert ("Pass project_id" in text) is (project_id is None)


async def test_the_list_survives_an_unread_kind(call_tool):
    client = _Queries(_query(35, "Late"), views=OpenProjectAPIError(403, "No."))
    result = await call_tool("list_queries", {}, client)
    assert result.structured_content["items"][0]["kind"] is None
    assert "  Kind: not known\n" in result.content[0].text


@pytest.mark.parametrize(
    "view_type, kind",
    [
        ("Views::WorkPackagesTable", "table"),
        ("Views::WorkPackagesCalendar", "calendar"),
        ("Views::Gantt", "gantt"),
        ("Views::TeamPlanner", "team_planner"),
        ("Views::SomethingNew", "something_new"),
        (None, None),
    ],
)
def test_the_kinds(view_type, kind):
    assert queries_mapping.kind(view_type) == kind


def test_a_value_without_a_title_is_its_id():
    """A template's "{id}" has no title (recorded on a fresh server)."""
    item = _filter("Parent", "is", linked=[{"href": "/api/v3/work_packages/{id}"}])
    assert queries_mapping._filter(item).values == ["{id}"]


# --- running --------------------------------------------------------------------


async def test_a_run_gives_the_query_its_groups_and_a_page(call_tool):
    group = {"href": "/api/v3/queries/group_bys/assignee", "title": "Assignee"}
    sums = {"estimatedTime": "P1DT1H30M", "remainingTime": None, "storyPoints": 5}
    client = _Queries(
        _query(32, "Late", filters=[OPEN], groupBy=group),
        found=5,
        groups=[
            {"value": "Ada Lovelace", "count": 4, "sums": sums},
            {"value": None, "count": 1, "sums": {}},
        ],
        totalSums=sums,
    )
    result = await call_tool(
        "run_query", {"query_id": 32, "offset": 2, "page_size": 2}, client
    )
    text = result.content[0].text
    assert text.startswith(
        "🔎 **Late** (saved query, ID: 32)\n"
        "  Project: Bench (ID: 7)\n"
        "  Visible to: everyone (public)\n"
        "  Owner: Ada Lovelace (ID: 9)\n"
        "  Filters: Status open\n"
        "  Grouped by: Assignee\n"
        "\n**Groups, over all pages:**\n"
        "- Ada Lovelace: 4 work packages; work 25.5 h, remaining work not set, "
        "story points 5\n"
        "- (no value): 1 work package; work not set, remaining work not set, "
        "story points not set\n"
        "\n**Sums, over all pages:** work 25.5 h, remaining work not set, story "
        "points 5\n"
        "\n✅ Found 5 work packages:\n\n### 📋 #3: Work 3\n"
    )
    assert "Showing 3-4 of 5 work packages total" in text and "`offset=4`" in text
    data = result.structured_content
    assert [item["id"] for item in data["items"]] == [3, 4]
    assert data["items"][0]["is_closed"] is False
    assert data["sums"]["estimated_hours"] == 25.5
    assert client.calls == [("run", 32, 2, 2)]  # OpenProject's page 2


async def test_a_run_without_groups_or_sums(call_tool):
    result = await call_tool("run_query", {"query_id": 32}, _Queries(_query(32, "All")))
    data = result.structured_content
    assert (data["groups"], data["sums"], data["items"]) == ([], None, [])
    text = result.content[0].text
    assert "Groups" not in text and "Sums" not in text
    assert text.endswith("open and closed)\n\nNo work packages found.")


@pytest.mark.parametrize(
    "offset, page_size, shown, next_offset",
    [(0, 3, [1, 2, 3], 3), (2, 3, [3, 4, 5], 5), (6, 3, [7], None), (9, 3, [], None)],
)
async def test_a_query_in_manual_order_is_paged_here(
    call_tool, offset, page_size, shown, next_offset
):
    """OpenProject answers every page with the whole list: paging it as sent
    would repeat the first work packages for ever."""
    client = _Queries(_query(32, "By hand", sortBy=BY_HAND), found=7)
    arguments = {"query_id": 32, "offset": offset, "page_size": page_size}
    data = (await call_tool("run_query", arguments, client)).structured_content
    assert [item["id"] for item in data["items"]] == shown
    page = data["page"]
    assert (page["total"], page["next_offset"]) == (7, next_offset)
    assert (page["truncated"], data["notices"]) == (False, [])
    assert len(client.calls) == 1


@pytest.mark.parametrize("offset, next_offset", [(0, 2), (2, None), (4, None)])
async def test_a_long_query_in_manual_order_is_cut(call_tool, offset, next_offset):
    client = _Queries(_query(32, "By hand", sortBy=BY_HAND), found=9, at_most=4)
    arguments = {"query_id": 32, "offset": offset, "page_size": 2}
    result = await call_tool("run_query", arguments, client)
    page = result.structured_content["page"]
    assert (page["total"], page["truncated"]) == (9, True)
    assert page["next_offset"] == next_offset
    assert [n["code"] for n in result.structured_content["notices"]] == [
        "manual_order_cut"
    ]
    assert "gives only its first 4 work packages" in result.content[0].text


async def test_many_groups_are_cut(call_tool):
    groups = [{"value": f"Person {i}", "count": 1} for i in range(53)]
    client = _Queries(_query(32, "By person"), found=1, groups=groups)
    result = await call_tool("run_query", {"query_id": 32}, client)
    assert len(result.structured_content["groups"]) == queries_mapping.MAX_GROUPS
    assert "Only the first 50 of 53 groups are listed." in result.content[0].text


async def test_a_query_the_key_cannot_see(tool_text):
    with pytest.raises(ToolError) as caught:
        await tool_text("run_query", _Queries(), query_id=32)
    assert str(caught.value) == (
        "Not found: Failed to run saved query #32: it doesn't exist, or this API "
        "key can't see it: someone else's private query, or one in a project it "
        "can't see. list_queries lists the ones it can run."
    )


@pytest.mark.parametrize(
    "arguments",
    [{"query_id": 0}, {"offset": -1}, {"page_size": 0}, {"page_size": 101}],
)
def test_the_schema_refuses(arguments):
    with pytest.raises(ValidationError):
        validate_args(queries.run_query, **{"query_id": 5, **arguments})


async def test_the_page_is_checked_before_a_request():
    client = _Queries()
    with pytest.raises(ToolError, match=r"^Invalid input: Failed to run saved query"):
        await queries.run_query(query_id=5, page_size=101, client=client)
    assert client.calls == []


# --- the recorded answers -------------------------------------------------------


@pytest.mark.parametrize("version", VERSIONS)
async def test_the_recorded_list(call_tool, version):
    recorded = load(version, "queries_collection")["_embedded"]["elements"]
    views = load(version, "views_collection")["_embedded"]["elements"]
    result = await call_tool("list_queries", {}, _Queries(*recorded, views=views))
    items = {item["name"]: item for item in result.structured_content["items"]}
    assert set(items) == {"Contract grouped", "Contract by hand", "Contract same name"}
    assert len(result.structured_content["items"]) == 4
    grouped = items["Contract grouped"]
    assert (grouped["kind"], grouped["group_by"]) == ("gantt", "Assignee")
    assert [f["name"] for f in grouped["filters"]] == ["Status", "Finish date"]
    assert grouped["filters"][1]["values"] == ["2027-01-01", "2027-01-31"]
    assert items["Contract by hand"]["kind"] == "table"
    assert "1 query that isn't a saved view is left out" in result.content[0].text


def _run(version, name):
    query = load(version, name)
    results = query["_embedded"]["results"]
    return queries_mapping.query_run(
        query, results, 0, reachable=results["total"], closed={}
    )


@pytest.mark.parametrize("version", VERSIONS)
def test_the_recorded_groups_and_sums(version):
    run = _run(version, "query_run_grouped")
    assert [group.count for group in run.groups] == [2, 1]
    assert run.groups[0].value and run.groups[1].value is None
    assert [g.sums and g.sums.estimated_hours for g in run.groups] == [4.0, 3.5]
    assert run.sums is not None and run.sums.estimated_hours == 7.5
    assert (len(run.items), run.page.next_offset) == (2, 2)


@pytest.mark.parametrize("version", VERSIONS)
def test_a_recorded_query_in_manual_order_ignored_the_page(version):
    """Recorded with offset=2&pageSize=2."""
    query = load(version, "query_run_by_hand")
    assert query_services.in_manual_order(query)
    assert query["_embedded"]["results"]["offset"] == 1
    assert len(query["_embedded"]["results"]["_embedded"]["elements"]) == 3


@pytest.mark.parametrize("version", VERSIONS)
def test_who_can_run_a_recorded_query(version):
    """Another member can run someone's public query, not their private one."""
    public = _run(version, "query_run_public")
    assert public.query.public and len(public.items) == 2
    private = FIXTURES / version / "error_404_query_private.json"
    assert json.loads(private.read_text())["status"] == 404


@pytest.mark.parametrize("version", VERSIONS)
def test_a_dropped_filter_leaves_no_trace(version):
    """Why run_query tells the agent to compare the filters with the name: the
    query filtered on a version, since deleted, and now finds everything."""
    run = _run(version, "query_run_dropped_filter")
    assert run.query.filters == [] and run.page.total == 3
