"""Categories (#57): list_categories, and a work package's category in
create_work_package, update_work_package, get_work_package,
list_work_packages and get_work_package_allowed_values. Network-free.

OpenProject 15-18 only read categories (#571): GET on
/projects/{id}/categories (17+: /workspaces/{id}/categories, which op-mcp
uses there) and /categories/{id}; a category links its default assignee only
when one is set. A work package links its category (``_links.category``),
set on create and update as a link. The work package filter is ``category``,
offered in a project only. A move to another project relinks the category
to the target project's of the same name, or empties it, without a warning:
the answer's changes report it.
"""

import copy
import json

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal
from pydantic import ValidationError
from result_cases import (
    UPDATE_READS,
    VERSIONS,
    load,
    run_tool,
    tools_by_name,
)
from tool_args import validate_args

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.mapping import work_packages as wp_mapping
from openproject_mcp.services import work_packages as wp_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tools import work_packages as wp_tools

ADA = {"href": "/api/v3/users/5", "title": "Ada Lovelace"}


def _category(cid, name, assignee=None):
    links = {
        "self": {"href": f"/api/v3/categories/{cid}", "title": name},
        "project": {"href": "/api/v3/projects/3", "title": "Optics"},
    }
    if assignee is not None:
        links["defaultAssignee"] = assignee
    return {"_type": "Category", "id": cid, "name": name, "_links": links}


def _collection(elements):
    return {
        "_type": "Collection",
        "total": len(elements),
        "count": len(elements),
        "_embedded": {"elements": copy.deepcopy(elements)},
    }


class _Categories:
    """Answers get_categories with ``body``, or raises ``error``."""

    def __init__(self, body=None, error=None):
        self.body, self.error = body, error
        self.calls = []

    async def get_api_spec(self):
        return {"paths": {}}

    async def get_categories(self, project_id, scope="projects"):
        self.calls.append((project_id, scope))
        if self.error:
            raise self.error
        return copy.deepcopy(self.body)


# --- list_categories ----------------------------------------------------------


async def test_list_categories_states_each_category_and_its_default_assignee(
    tool_text,
):
    """Each category with its ID, a line for a default assignee where one is
    set (an absent link is none, #571), a name that could read as list syntax
    quoted (#463), and the footer, which says the list is whole."""
    client = _Categories(
        _collection(
            [
                _category(3, "Optics assembly", ADA),
                _category(4, "Spare\nparts"),
                _category(6, "Mounts **v2**", {"href": "/api/v3/users/9"}),
            ]
        )
    )
    text = await tool_text("list_categories", client, project_id=3)
    assert text == (
        "✅ **Available Work Package Categories:**\n\n"
        "- **Optics assembly** (ID: 3)\n"
        "  Default assignee: Ada Lovelace (ID: 5)\n"
        "- **Spare parts** (ID: 4)\n"
        '- **"Mounts **v2**"** (ID: 6)\n'
        "  Default assignee: Unknown (ID: 9)\n"
        "\n📄 **Pagination**: Showing 1-3 of 3 work package categories total: "
        "the whole list\n"
    )
    assert client.calls == [(3, "projects")]


async def test_list_categories_publishes_each_category(call_tool):
    client = _Categories(
        _collection([_category(3, "Optics assembly", ADA), _category(4, "Spare")])
    )
    result = await call_tool("list_categories", {"project_id": 3}, client)
    data = result.structured_content
    assert data["items"] == [
        {
            "id": 3,
            "name": "Optics assembly",
            "default_assignee": {"id": 5, "name": "Ada Lovelace"},
        },
        {"id": 4, "name": "Spare", "default_assignee": None},
    ]
    assert data["page"]["total"] == 2 and data["page"]["truncated"] is False
    assert data["notices"] == []


async def test_list_categories_in_the_singular_and_empty(tool_text):
    one = await tool_text(
        "list_categories",
        _Categories(_collection([_category(3, "Bench")])),
        project_id=3,
    )
    assert one.startswith("✅ **Available Work Package Category:**\n\n")
    assert one.endswith(
        "Showing 1-1 of 1 work package category total: the whole list\n"
    )
    none = await tool_text(
        "list_categories", _Categories(_collection([])), project_id=3
    )
    assert none == "No work package categories found."


async def test_list_categories_reads_its_items_strictly(tool_text):
    """OpenProject 15-18 send every category's ID and name: an answer
    without one is an Internal error (#277, Q6 (a))."""
    client = _Categories(_collection([{"_type": "Category", "id": 3}]))
    with pytest.raises(ToolError, match=r"^Internal error: "):
        await tool_text("list_categories", client, project_id=3)


async def test_list_categories_reports_openprojects_error(tool_text):
    client = _Categories(error=OpenProjectAPIError(404, "The project was not found."))
    with pytest.raises(ToolError) as caught:
        await tool_text("list_categories", client, project_id=77)
    assert str(caught.value).startswith(
        "Not found: Failed to list categories of project #77: "
    ), caught.value


@pytest.mark.parametrize("project_id", [0, -1, None])
def test_list_categories_needs_a_project(project_id):
    with pytest.raises(ValidationError):
        validate_args(wp_tools.list_categories, project_id=project_id)


@pytest.mark.parametrize("version", VERSIONS)
def test_the_recorded_categories_map_without_a_default_assignee(version):
    """The recordings set no default assignee: the link is absent then, not
    null (#571), and reads as none."""
    listed = wp_mapping.category_list(load(version, "categories_collection"))
    assert [(c.name, c.default_assignee) for c in listed.items] == [
        ("Contract assembly", None),
        ("Contract spare part", None),
    ]
    assert wp_mapping.category(load(version, "category")).name == "Contract assembly"


# --- a work package's category --------------------------------------------------


@pytest.mark.parametrize("version", VERSIONS)
async def test_get_work_package_states_its_category(version):
    body = load(version, "work_package_with_category")
    text, data = await run_tool(
        tools_by_name()["get_work_package"],
        {"get_work_package": body},
        {"work_package_id": body["id"]},
        fixed={},
    )
    category = body["_links"]["category"]
    cid = int(category["href"].rsplit("/", 1)[1])
    assert data["category"] == {"id": cid, "name": "Contract assembly"}
    assert f"**Category**: Contract assembly (ID: {cid})\n" in text


async def test_a_work_package_without_a_category(tool_text):
    """get_work_package leaves the line out, as for a version; a write's
    confirmation says none, so a cleared category reads as it is now."""

    class _Read:
        async def get_work_package(self, wp_id):
            return hal.answered({"id": 7, "_links": {"category": {"href": None}}})

    text = await tool_text("get_work_package", _Read(), work_package_id=7)
    assert "**Category**" not in text


class _RecordingClient(OpenProjectClient):
    """Real payload building, fake HTTP: records the requests; reads and
    writes answer ``answer``."""

    def __init__(self, answer):
        super().__init__("https://op.test", "key")
        self.answer = answer
        self.requests = []

    async def _request(self, method, endpoint, data=None, **kwargs):
        self.requests.append((method, endpoint, copy.deepcopy(data)))
        if endpoint.endswith("/form"):
            return {"payload": copy.deepcopy(data), "lockVersion": 0}
        return hal.answered(copy.deepcopy(self.answer))


CATEGORISED = {
    "id": 7,
    "lockVersion": 3,
    "_links": {
        "category": {"href": "/api/v3/categories/3", "title": "Optics assembly"},
    },
}


async def test_create_work_package_files_it_under_a_category(call_tool):
    client = _RecordingClient(CATEGORISED)
    result = await call_tool(
        "create_work_package",
        {"project_id": 98, "subject": "Grind", "type_id": 1, "category_id": 3},
        client,
    )
    assert not result.is_error, result.content[0].text
    method, endpoint, body = client.requests[-1]
    assert (method, endpoint) == ("POST", "/work_packages")
    assert body["_links"]["category"] == {"href": "/api/v3/categories/3"}
    data = result.structured_content
    assert data["category"] == {"id": 3, "name": "Optics assembly"}
    # The call set it: not a change OpenProject made on its own.
    assert data["changes"] == []
    assert "**Category**: Optics assembly (ID: 3)\n" in result.content[0].text


async def test_a_category_s_default_assignee_on_create_is_reported(call_tool):
    """OpenProject assigns a new work package without an assignee to its
    category's default assignee (WorkPackage#default_assign, before_create,
    15-18): the call didn't ask for it, so the answer lists it among the
    fields OpenProject set on its own."""
    answer = {
        **CATEGORISED,
        "_links": {**CATEGORISED["_links"], "assignee": ADA},
    }
    result = await call_tool(
        "create_work_package",
        {"project_id": 98, "subject": "Grind", "type_id": 1, "category_id": 3},
        _RecordingClient(answer),
    )
    assert not result.is_error, result.content[0].text
    data = result.structured_content
    assert data["assignee"] == {"id": 5, "name": "Ada Lovelace"}
    assert data["changes"] == [
        {
            "field": "assignee",
            "before": None,
            "after": {"id": 5, "name": "Ada Lovelace"},
        }
    ]
    text = result.content[0].text
    assert "⚠️ Set by OpenProject (not requested):\n" in text
    assert "  - assignee: Ada Lovelace (ID: 5)\n" in text


async def test_create_without_a_category_says_none(tool_text):
    text = await tool_text(
        "create_work_package",
        _RecordingClient({"id": 7}),
        project_id=98,
        subject="Grind",
        type_id=1,
    )
    assert "**Category**: none\n" in text


@pytest.mark.parametrize(
    ("arguments", "link"),
    [
        ({"category_id": 4}, {"href": "/api/v3/categories/4"}),
        ({"clear": ["category"]}, {"href": None}),
    ],
    ids=["set", "clear"],
)
async def test_update_work_package_sets_or_clears_the_category(
    call_tool, arguments, link
):
    after = {**CATEGORISED, "_links": {"category": link}}
    client = _RecordingClient(after)
    result = await call_tool(
        "update_work_package", {"work_package_id": 7, **arguments}, client
    )
    assert not result.is_error, result.content[0].text
    method, endpoint, body = client.requests[-1]
    assert (method, endpoint) == ("PATCH", "/work_packages/7")
    assert body["_links"] == {"category": link}
    # Asked for, so not among the changes OpenProject made on its own.
    assert result.structured_content["changes"] == []


async def test_a_category_both_set_and_cleared_is_refused(tool_text):
    with pytest.raises(ToolError) as caught:
        await tool_text(
            "update_work_package",
            _RecordingClient(CATEGORISED),
            work_package_id=7,
            category_id=4,
            clear=["category"],
        )
    assert str(caught.value) == (
        "Invalid input: Failed to update work package: 'category' is both set "
        "and in clear: pass a new value or clear it, not both"
    )


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize(
    ("before", "after", "relinked"),
    [
        ("work_package_with_category", "work_package_moved_category", True),
        ("work_package_with_custom_field", "work_package_moved_dropping", False),
    ],
    ids=["relinked", "emptied"],
)
async def test_a_move_reports_what_became_of_the_category(
    version, before, after, relinked
):
    """A move relinks the category to the target project's of the same name
    (a new ID), or empties it, and OpenProject says nothing (#571): the
    answer lists it among the changes it made on its own."""
    old, new = load(version, before), load(version, after)
    text, data = await run_tool(
        tools_by_name()["update_work_package"],
        {"get_work_package": old, "update_work_package": new},
        {
            "work_package_id": new["id"],
            "project_id": int(new["_links"]["project"]["href"].rsplit("/", 1)[1]),
        },
        fixed=UPDATE_READS,
    )
    was = old["_links"]["category"]
    was_id = int(was["href"].rsplit("/", 1)[1])
    (change,) = [c for c in data["changes"] if c["field"] == "category"]
    assert change["before"] == {"id": was_id, "name": was["title"]}
    if relinked:
        now = new["_links"]["category"]
        now_id = int(now["href"].rsplit("/", 1)[1])
        assert now_id != was_id
        assert change["after"] == {"id": now_id, "name": now["title"]}
        line = f"{was['title']} (ID: {was_id}) → {now['title']} (ID: {now_id})"
        assert data["category"] == change["after"]
    else:
        assert change["after"] is None
        line = f"{was['title']} (ID: {was_id}) → none"
        assert data["category"] is None
        assert "**Category**: none\n" in text
    assert f"  - category: {line}\n" in text, text


# --- list_work_packages(category_ids) ---------------------------------------------


class _Listing:
    def __init__(self):
        self.filters = []

    async def get_api_spec(self):
        return {"paths": {}}

    async def get_work_packages(self, **kwargs):
        self.filters.append(json.loads(kwargs["filters"]))
        return {"total": 0, "count": 0, "_embedded": {"elements": []}}


async def test_list_work_packages_filters_by_category(tool_text):
    client = _Listing()
    await tool_text("list_work_packages", client, project_id=3, category_ids=[3, 4])
    (filters,) = client.filters
    assert {"category": {"operator": "=", "values": ["3", "4"]}} in filters


async def test_list_work_packages_needs_a_project_for_categories(tool_text):
    """OpenProject offers the category filter in a project's list only
    (#571): the tool says so before asking."""
    client = _Listing()
    with pytest.raises(ToolError) as caught:
        await tool_text("list_work_packages", client, category_ids=[3])
    assert str(caught.value) == (
        "Invalid input: Failed to list work packages: category_ids needs "
        "project_id: OpenProject filters by category only in a project that has "
        "categories (see list_categories)"
    )
    assert client.filters == []


def test_the_category_filter():
    assert {"category": {"operator": "=", "values": ["3"]}} in wp_queries.list_filters(
        category_ids=[3]
    )
    for none in (None, []):
        assert not any(
            "category" in f for f in wp_queries.list_filters(category_ids=none)
        )


@pytest.mark.parametrize("version", VERSIONS)
def test_the_recorded_category_filter_is_the_one_op_mcp_sends(version):
    """The recording filtered a project's work packages by one category with
    "=" and got the one filed under it."""
    listed = load(version, "work_packages_by_category")
    (element,) = listed["_embedded"]["elements"]
    href = element["_links"]["category"]["href"]
    cid = int(href.rsplit("/", 1)[1])
    sent = encode(wp_queries.list_filters(active_only=False, category_ids=[cid]))
    assert {"category": {"operator": "=", "values": [str(cid)]}} in json.loads(sent)


# --- get_work_package_allowed_values(fields=['category']) -----------------------------


@pytest.mark.parametrize("version", VERSIONS)
async def test_the_allowed_categories_are_the_projects(version, call_tool):
    """The form's category field lists the project's categories (#571; the
    recorded forms are of a project without any, so they are added here as
    the categories list gives them)."""
    form = load(version, "work_package_form")
    categories = load(version, "categories_collection")["_embedded"]["elements"]
    schema = form["_embedded"]["schema"]["category"]
    schema["_embedded"]["allowedValues"] = categories
    schema["_links"]["allowedValues"] = [c["_links"]["self"] for c in categories]
    current = load(version, "work_package")

    class _Form:
        async def get_work_package(self, wp_id):
            return copy.deepcopy(current)

        async def get_work_package_form(self, wp_id, changes, current=None):
            return copy.deepcopy(form)

    result = await call_tool(
        "get_work_package_allowed_values",
        {"work_package_id": current["id"], "fields": ["category"]},
        _Form(),
    )
    assert not result.is_error, result.content[0].text
    (field,) = result.structured_content["fields"]
    assert field["field"] == "category"
    assert field["allowed_values"] == [
        {"id": c["id"], "name": c["name"]} for c in categories
    ]
    for c in categories:
        assert f"{c['name']} (ID: {c['id']})" in result.content[0].text
