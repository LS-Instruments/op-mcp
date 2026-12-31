"""list_custom_fields (#56): the custom fields a type shows in a project, and
the values they accept. Network-free.

The recorded answers of OpenProject 15-18 (tests/contract/fixtures) have a
field of each format of the Community edition. Hierarchy and calculated value
fields need its Enterprise plan: they are built here in the shape
``CustomFieldInjector`` (lib/api/v3/utilities/custom_field_injector.rb) gives
them at v15.5.1, v16.6.10, v17.9.12 and v18.0.3.
"""

import copy

import pytest
from fastmcp.exceptions import ToolError
from pydantic import ValidationError
from result_cases import VERSIONS, load
from tool_args import validate_args

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.tools import work_packages as wp_tools

DOING = "Failed to list custom fields of type #1 in project #3"
CALL = {"project_id": 3, "type_id": 1}
PRINCIPALS = "/api/v3/principals?pageSize=-1"
ITEMS = "/api/v3/custom_fields/9/items"

FORBIDDEN = OpenProjectAPIError(403, "You are not authorized.")
NOT_FOUND = OpenProjectAPIError(404, "The requested resource could not be found.")


def _field(kind, name, **more):
    return {"type": kind, "name": name, "required": False, "writable": True, **more}


def _linked(kind, name, **more):
    return _field(kind, name, location="_links", _links={}, **more)


def _collection(elements, total=None):
    return {
        "_type": "Collection",
        "total": len(elements) if total is None else total,
        "count": len(elements),
        "_embedded": {"elements": elements},
    }


def _options(count):
    """A form's list field, as OpenProject embeds its options."""
    return {
        "_embedded": {
            "allowedValues": [
                {"_type": "CustomOption", "id": 100 + n, "value": f"Option {n}"}
                for n in range(count)
            ]
        }
    }


class _Client:
    """A project with the types Task and Milestone, on a server with or
    without workspaces. ``schema`` holds its custom fields; ``form`` what the
    form adds to each, or the error it raises; ``linked`` the collections by
    path, or the errors."""

    def __init__(self, schema, form=None, linked=None, *, types=None, paths=()):
        self.schema, self.form = schema, form or {}
        self.linked, self.paths = linked or {}, paths
        self.types = types
        self.calls = []

    async def get_api_spec(self):
        return {"paths": dict.fromkeys(self.paths, {})}

    async def get_types(self, project_id=None, scope="projects"):
        self.calls.append(("types", project_id, scope))
        if isinstance(self.types, Exception):
            raise self.types
        return _collection([{"id": 1, "name": "Task"}, {"id": 2, "name": "Milestone"}])

    async def get_work_package_schema(self, project_id, type_id):
        self.calls.append(("schema", project_id, type_id))
        return {
            "_type": "Schema",
            "subject": _field("String", "Subject"),
            "customComment4": _field("String", "Comment on a field"),
            **copy.deepcopy(self.schema),
        }

    async def get_create_form(self, project_id, changes=None, scope="projects"):
        self.calls.append(("form", project_id, changes, scope))
        if isinstance(self.form, Exception):
            raise self.form
        schema = {k: {**v, **self.form.get(k, {})} for k, v in self.schema.items()}
        return {"_embedded": {"schema": copy.deepcopy(schema), "payload": {}}}

    async def get_by_href(self, href):
        self.calls.append(("href", href))
        answer = self.linked[
            href.replace("&pageSize=50", "").replace("?pageSize=50", "")
        ]
        if isinstance(answer, Exception):
            raise answer
        return copy.deepcopy(answer)


async def _error(tool_text, client, **call) -> str:
    with pytest.raises(ToolError) as caught:
        await tool_text("list_custom_fields", client, **{**CALL, **call})
    return str(caught.value)


# --- the fields -----------------------------------------------------------------


async def test_the_fields_and_what_they_accept(call_tool):
    client = _Client(
        {
            "customField1": _field("Integer", "Quantity", required=True),
            "customField2": _linked("[]CustomOption", "Finish"),
            "customField3": _linked("Version", "Release"),
            "customField5": _field("CalculatedValue", "Margin", writable=False),
        },
        {
            "customField2": _options(2),
            "customField3": {"_embedded": {"allowedValues": []}},
        },
    )
    result = await call_tool("list_custom_fields", CALL, client)
    assert result.content[0].text == (
        "✅ **Custom fields of type Task (ID: 1) in project #3:**\n\n"
        "- **Quantity** (`customField1`): integer, required\n"
        "  Allowed: any value\n"
        "- **Finish** (`customField2`): list (several values), optional\n"
        "  Allowed (2): Option 0 (ID: 100), Option 1 (ID: 101)\n"
        "- **Release** (`customField3`): version, optional\n"
        "  Allowed: none\n"
        "- **Margin** (`customField5`): calculated value, optional, read-only\n"
        "  Allowed: any value\n"
        "\n📄 **Pagination**: Showing 1-4 of 4 custom fields total: the whole list\n"
    )
    data = result.structured_content
    assert (data["project_id"], data["type"]) == (3, {"id": 1, "name": "Task"})
    assert data["items"][1] == {
        "key": "customField2",
        "name": "Finish",
        "kind": "list",
        "multiple": True,
        "required": False,
        "writable": True,
        "restricted": True,
        "allowed_values": [
            {"id": 100, "name": "Option 0"},
            {"id": 101, "name": "Option 1"},
        ],
        "allowed_total": 2,
    }
    assert [
        (i["restricted"], i["allowed_values"], i["allowed_total"])
        for i in data["items"]
        if i["key"] != "customField2"
    ] == [(False, [], None), (True, [], 0), (False, [], None)]
    assert data["notices"] == []


async def test_the_form_is_read_only_for_restricted_fields(tool_text):
    """So a member who may not create work packages gets no warning about
    values where no field has any."""
    client = _Client({"customField1": _field("String", "Serial")}, FORBIDDEN)
    text = await tool_text("list_custom_fields", client, **CALL)
    assert "⚠️" not in text
    assert client.calls == [("types", 3, "projects"), ("schema", 3, 1)]


async def test_a_type_without_custom_fields(tool_text):
    text = await tool_text("list_custom_fields", _Client({}), **CALL)
    assert text == "Type Task (ID: 1) in project #3 shows no custom fields."


async def test_an_unknown_kind_keeps_openprojects_name(call_tool):
    client = _Client({"customField1": _field("Colour", "Paint")})
    result = await call_tool("list_custom_fields", CALL, client)
    assert result.structured_content["items"][0]["kind"] == "Colour"


@pytest.mark.parametrize("paths, scope", [((), "projects"), (None, "workspaces")])
async def test_the_project_is_read_where_the_server_has_it(tool_text, paths, scope):
    if paths is None:
        paths = ("/api/v3/workspaces/{id}/work_packages",)
    client = _Client({"customField2": _linked("CustomOption", "Finish")}, paths=paths)
    await tool_text("list_custom_fields", client, **CALL)
    assert client.calls == [
        ("types", 3, scope),
        ("schema", 3, 1),
        ("form", 3, {"type_id": 1}, scope),
    ]


# --- the values -----------------------------------------------------------------


async def test_a_long_list_is_cut_and_says_so(call_tool):
    users = _collection([{"_type": "User", "id": 7, "name": "Ada"}], total=80)
    link = {"_links": {"allowedValues": {"href": PRINCIPALS}}}
    client = _Client(
        {
            "customField2": _linked("CustomOption", "Finish"),
            "customField6": _linked("User", "Reviewer"),
            "customField7": _linked("User", "Approver"),
        },
        {"customField2": _options(60), "customField6": link, "customField7": link},
        {PRINCIPALS: users},
    )
    result = await call_tool("list_custom_fields", CALL, client)
    text, data = result.content[0].text, result.structured_content
    assert "  Allowed (50 of 60): Option 0 (ID: 100), " in text
    assert "  Allowed (1 of 80): Ada (ID: 7)\n" in text
    finish = data["items"][0]
    assert (len(finish["allowed_values"]), finish["allowed_total"]) == (50, 60)
    (notice,) = data["notices"]
    assert notice["code"] == "values_cut"
    assert notice["message"] == (
        "Only the first 50 values are listed for customField2, customField6, "
        "customField7. To find another, call this tool again with field and "
        "value_contains (part of its name)."
    )
    assert notice["message"] in text
    # The two user fields link the same collection, read once.
    assert client.calls[3:] == [("href", PRINCIPALS + "&pageSize=50")]


async def test_a_value_past_the_first_50_is_found(call_tool):
    client = _Client(
        {
            "customField1": _field("String", "Serial"),
            "customField2": _linked("CustomOption", "Finish"),
        },
        {"customField2": _options(60)},
    )
    search = {**CALL, "field": "customField2", "value_contains": "OPTION 5"}
    result = await call_tool("list_custom_fields", search, client)
    text, data = result.content[0].text, result.structured_content
    assert text.startswith(
        "✅ **Custom fields of type Task (ID: 1) in project #3:**\n\n"
        "Only the field `customField2`\nOnly values containing: OPTION 5\n\n"
        "- **Finish** (`customField2`): list, optional\n"
        "  Allowed, matching (11): Option 5 (ID: 105), Option 50 (ID: 150), "
    )
    assert (data["field"], data["value_contains"]) == ("customField2", "OPTION 5")
    (finish,) = data["items"]
    assert finish["allowed_total"] == 11
    assert {"id": 159, "name": "Option 59"} in finish["allowed_values"]
    assert data["notices"] == []


async def test_an_exact_match_is_never_cut(call_tool):
    options = _options(160)
    client = _Client(
        {"customField2": _linked("CustomOption", "Finish")}, {"customField2": options}
    )
    options["_embedded"]["allowedValues"].append(
        {"_type": "CustomOption", "id": 999, "value": "Option"}
    )
    search = {**CALL, "value_contains": "option"}
    data = (await call_tool("list_custom_fields", search, client)).structured_content
    (finish,) = data["items"]
    assert finish["allowed_values"][0] == {"id": 999, "name": "Option"}
    assert (len(finish["allowed_values"]), finish["allowed_total"]) == (50, 161)
    assert [n["message"] for n in data["notices"]] == [
        "Only the first 50 matching values are listed for customField2. To find "
        "another, give a longer text in value_contains."
    ]


async def test_users_are_searched_as_far_as_openproject_sends_them(call_tool):
    users = [{"_type": "User", "id": n, "name": f"User {n}"} for n in range(1, 61)]
    link = {"_links": {"allowedValues": {"href": PRINCIPALS}}}
    search = {**CALL, "value_contains": "user 60"}
    for total, codes in ((60, []), (2000, ["search_incomplete"])):
        client = _Client(
            {"customField6": _linked("User", "Reviewer")},
            {"customField6": link},
            {PRINCIPALS: _collection(users, total=total)},
        )
        result = await call_tool("list_custom_fields", search, client)
        data = result.structured_content
        assert client.calls[-1] == ("href", PRINCIPALS)
        assert data["items"][0]["allowed_values"] == [{"id": 60, "name": "User 60"}]
        assert data["items"][0]["allowed_total"] == 1
        assert [n["code"] for n in data["notices"]] == codes


async def test_no_value_matches(tool_text):
    client = _Client(
        {"customField2": _linked("CustomOption", "Finish")},
        {"customField2": _options(3)},
    )
    text = await tool_text("list_custom_fields", client, **CALL, value_contains="x")
    assert "  Allowed: no match\n" in text


async def test_a_field_the_type_does_not_show(tool_text):
    client = _Client({"customField1": _field("String", "Serial")})
    assert await _error(tool_text, client, field="customField8") == (
        f"Invalid input: {DOING}: the type shows no field 'customField8'. Its "
        "custom fields: customField1 (Serial)"
    )


async def test_hierarchy_items_are_named_by_their_path(call_tool):
    items = _collection(
        [
            {"_type": "HierarchyItem", "id": n, "label": label, "depth": depth}
            for n, label, depth in (
                (20, None, None),
                (21, "Optics", 0),
                (22, "Lens", 1),
                (23, "Detector", 0),
                (24, "Lens", 1),
            )
        ]
    )
    client = _Client(
        {"customField9": _linked("CustomField::Hierarchy::Item", "Component")},
        {"customField9": {"_links": {"allowedValues": {"href": ITEMS}}}},
        {ITEMS: items},
    )
    result = await call_tool("list_custom_fields", CALL, client)
    (field,) = result.structured_content["items"]
    assert field["kind"] == "hierarchy item"
    assert field["allowed_values"] == [
        {"id": 21, "name": "Optics"},
        {"id": 22, "name": "Optics / Lens"},
        {"id": 23, "name": "Detector"},
        {"id": 24, "name": "Detector / Lens"},
    ]
    assert field["allowed_total"] == 4
    search = {**CALL, "value_contains": "detector / l"}
    result = await call_tool("list_custom_fields", search, client)
    (field,) = result.structured_content["items"]
    assert field["allowed_values"] == [{"id": 24, "name": "Detector / Lens"}]


async def test_without_the_right_to_create_the_fields_are_still_listed(call_tool):
    client = _Client(
        {
            "customField1": _field("String", "Serial"),
            "customField2": _linked("CustomOption", "Finish"),
        },
        FORBIDDEN,
    )
    result = await call_tool("list_custom_fields", CALL, client)
    text, data = result.content[0].text, result.structured_content
    assert (
        "- **Finish** (`customField2`): list, optional\n"
        "  Allowed: only certain values, not available here\n"
    ) in text
    (notice,) = data["notices"]
    assert notice["code"] == "values_unavailable"
    assert notice["message"].startswith(
        "The values that customField2 accept aren't available: OpenProject gives "
        "them only to someone who may create work packages in the project, and "
        "this API key may not."
    )
    assert notice["message"] in text
    finish = data["items"][1]
    assert finish["restricted"] is True
    assert (finish["allowed_values"], finish["allowed_total"]) == ([], None)


async def test_a_refused_collection_leaves_the_other_fields(call_tool):
    client = _Client(
        {
            "customField2": _linked("CustomOption", "Finish"),
            "customField6": _linked("User", "Reviewer"),
        },
        {
            "customField2": _options(1),
            "customField6": {"_links": {"allowedValues": {"href": PRINCIPALS}}},
        },
        {PRINCIPALS: FORBIDDEN},
    )
    data = (await call_tool("list_custom_fields", CALL, client)).structured_content
    assert [i["allowed_total"] for i in data["items"]] == [1, None]
    (notice,) = data["notices"]
    assert notice["message"].startswith(
        "The values that customField6 accept aren't available: OpenProject "
        "doesn't let this API key read them."
    )


async def test_a_missing_collection_leaves_the_other_fields(call_tool):
    """A 404 on one field's values: not read, but not called refused."""
    client = _Client(
        {
            "customField6": _linked("User", "Reviewer"),
            "customField7": _linked("User", "Approver"),
            "customField9": _linked("CustomField::Hierarchy::Item", "Component"),
        },
        {
            "customField6": {"_links": {"allowedValues": {"href": PRINCIPALS}}},
            "customField7": {"_links": {"allowedValues": {"href": PRINCIPALS}}},
            "customField9": {"_links": {"allowedValues": {"href": ITEMS}}},
        },
        {
            PRINCIPALS: NOT_FOUND,
            ITEMS: _collection(
                [{"_type": "HierarchyItem", "id": 21, "label": "Optics", "depth": 0}]
            ),
        },
    )
    data = (await call_tool("list_custom_fields", CALL, client)).structured_content
    assert [i["allowed_total"] for i in data["items"]] == [None, None, 1]
    assert data["items"][2]["allowed_values"] == [{"id": 21, "name": "Optics"}]
    (notice,) = data["notices"]
    assert notice["message"].startswith(
        "The values that customField6, customField7 accept aren't available: "
        "op-mcp couldn't read them."
    )


async def test_values_the_form_lacks_are_not_called_refused(call_tool):
    client = _Client({"customField4": _linked("CustomOption", "Finish")})
    data = (await call_tool("list_custom_fields", CALL, client)).structured_content
    (notice,) = data["notices"]
    assert notice["message"].startswith(
        "The values that customField4 accept aren't available: op-mcp couldn't "
        "read them."
    )


# --- refusals -------------------------------------------------------------------


async def test_a_type_the_project_does_not_use(tool_text):
    """OpenProject answers with a schema for one, so the tool checks first."""
    client = _Client({})
    assert await _error(tool_text, client, type_id=7) == (
        "Invalid input: Failed to list custom fields of type #7 in project #3: the "
        "project doesn't use a type #7. Its types: Task (ID: 1), Milestone (ID: 2)"
    )
    assert client.calls == [("types", 3, "projects")]


async def test_an_unknown_project(tool_text):
    assert await _error(tool_text, _Client({}, types=NOT_FOUND)) == (
        f"Not found: {DOING}: the project doesn't exist, or this API key can't see "
        "it (see list_projects)."
    )


REJECTED = OpenProjectAPIError(401, "You did not provide the correct credentials.")
SERVER_DOWN = OpenProjectAPIError(503, "Service unavailable.")


@pytest.mark.parametrize(
    "form, linked, category",
    [
        (REJECTED, None, "Access denied"),
        (SERVER_DOWN, None, "OpenProject server error"),
        (None, REJECTED, "Access denied"),
        (None, SERVER_DOWN, "OpenProject server error"),
    ],
)
async def test_other_failures_are_errors(tool_text, form, linked, category):
    """Only a missing permission leaves the values out: anything else would
    pass for one."""
    link = {"customField6": {"_links": {"allowedValues": {"href": PRINCIPALS}}}}
    client = _Client(
        {"customField6": _linked("User", "Reviewer")},
        form or link,
        {PRINCIPALS: linked},
    )
    assert (await _error(tool_text, client)).startswith(f"{category}: {DOING}: ")


@pytest.mark.parametrize(
    "arguments", [{"project_id": 0}, {"type_id": 0}, {"value_contains": ""}]
)
def test_the_limits_of_the_arguments(arguments):
    with pytest.raises(ValidationError):
        validate_args(wp_tools.list_custom_fields, **{**CALL, **arguments})


# --- the recorded answers ---------------------------------------------------------

# Name -> kind, several values, required, accepts only certain values.
RECORDED = {
    "Contract serial": ("text", False, False, False),
    "Contract remarks": ("long text", False, False, False),
    "Contract quantity": ("integer", False, True, False),
    "Contract weight": ("decimal", False, False, False),
    "Contract delivery": ("date", False, False, False),
    "Contract approved": ("boolean", False, False, False),
    "Contract datasheet": ("link", False, False, False),
    "Contract finish": ("list", False, False, True),
    "Contract options": ("list", True, False, True),
    "Contract reviewer": ("user", False, False, True),
    "Contract release": ("version", False, False, True),
}


def _by_name(items):
    """The recorded fields by name, without the text field of another area
    of the recorder: on 15-17 a new project takes over its types' fields."""
    return {i["name"]: i for i in items if not i["name"].startswith("Contract text")}


class _Recorded:
    def __init__(self, version, schema="custom_fields_schema", form=None):
        self.version, self.schema, self.form = version, schema, form

    async def get_api_spec(self):
        return {"paths": {}}

    async def get_types(self, project_id=None, scope="projects"):
        return load(self.version, "custom_fields_types")

    async def get_work_package_schema(self, project_id, type_id):
        return load(self.version, self.schema)

    async def get_create_form(self, project_id, changes=None, scope="projects"):
        if self.form is not None:
            raise self.form
        return load(self.version, "custom_fields_form")

    async def get_by_href(self, href):
        return load(self.version, "custom_fields_users")


def recorded_ids(version, schema="custom_fields_schema"):
    """The project and type of a recorded schema, from its self link."""
    href = load(version, schema)["_links"]["self"]["href"]
    project, type_ = href.rsplit("/", 1)[1].split("-")
    return {"project_id": int(project), "type_id": int(type_)}


@pytest.mark.parametrize("version", VERSIONS)
async def test_the_recorded_fields(call_tool, version):
    ids = recorded_ids(version)
    result = await call_tool("list_custom_fields", ids, _Recorded(version))
    data = result.structured_content
    assert {
        name: (i["kind"], i["multiple"], i["required"], i["restricted"])
        for name, i in _by_name(data["items"]).items()
    } == RECORDED
    values = {
        i["name"]: [v["name"] for v in i["allowed_values"]] for i in data["items"]
    }
    assert values["Contract finish"] == ["Anodised", "Painted", "Raw"]
    assert values["Contract options"] == ["Anodised", "Painted", "Raw"]
    assert "Contract version" in values["Contract release"]
    assert values["Contract reviewer"]
    assert all(i["writable"] for i in data["items"])
    assert data["notices"] == []


@pytest.mark.parametrize("version", VERSIONS)
async def test_the_recorded_fields_as_a_viewer(call_tool, version):
    client = _Recorded(version, "custom_fields_schema_as_viewer", FORBIDDEN)
    result = await call_tool("list_custom_fields", recorded_ids(version), client)
    data = result.structured_content
    assert set(_by_name(data["items"])) == set(RECORDED)
    assert [n["code"] for n in data["notices"]] == ["values_unavailable"]


@pytest.mark.parametrize("version", VERSIONS)
def test_a_schema_answers_for_a_type_the_project_does_not_use(version):
    """Why the tool reads the project's types."""
    ids = recorded_ids(version, "custom_fields_schema_type_not_in_project")
    used = load(version, "custom_fields_types")["_embedded"]["elements"]
    assert ids["type_id"] not in {t["id"] for t in used}
