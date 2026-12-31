"""ID sets are integer arrays in the tool schema (issue #145).

The comma-separated string earlier versions documented ("3,4") is still
accepted, through the same validation, so existing prompts keep working.
So are the wrapped forms models send it in (quoted again, as JSON text),
and a piece that isn't an ID gets one plain error for the parameter (#195).
"""

import inspect
import json

import pytest
from pydantic_core import PydanticCustomError

from openproject_mcp.params import (
    as_id_list,
    as_list,
    as_non_empty_id_list,
    as_required_id_list,
)
from openproject_mcp.server import mcp
from openproject_mcp.services.filters import any_of


class _Client:
    def __init__(self):
        self.filters = []

    async def get_work_packages(self, **kwargs):
        self.filters.append(json.loads(kwargs.get("filters") or "[]"))
        return {"_embedded": {"elements": []}, "total": 0}


@pytest.fixture
def client():
    return _Client()


def _values(filters, field):
    return [f[field]["values"] for f in filters if field in f]


async def test_the_schema_shows_integer_arrays():
    tools = {t.name: t for t in await mcp.list_tools()}
    for tool, name in [
        ("list_work_packages", "status_ids"),
        ("list_work_packages", "priority_ids"),
        ("list_work_packages", "type_ids"),
        ("list_work_packages", "version_ids"),
        ("list_backlog_work_packages", "type_ids"),
    ]:
        schema = tools[tool].parameters["properties"][name]
        array = next(s for s in schema["anyOf"] if s.get("type") == "array")
        assert array["items"] == {"type": "integer", "exclusiveMinimum": 0}, tool
        assert schema["description"], f"{tool}.{name} has no description"
    fields = tools["get_work_package_allowed_values"].parameters["properties"]["fields"]
    assert any(s.get("type") == "array" for s in fields["anyOf"])


@pytest.mark.parametrize(
    "value",
    [[3, 4], "3,4", " 3 , 4 ", [3, "4"]],
    ids=["list", "string", "spaces", "mixed"],
)
async def test_lists_and_the_legacy_string_over_mcp(mcp_session, client, value):
    async with mcp_session(client) as mcp_client:
        result = await mcp_client.call_tool(
            "list_work_packages", {"priority_ids": value}, raise_on_error=False
        )
    assert not result.is_error, result.content[0].text
    assert _values(client.filters[0], "priority") == [["3", "4"]]


@pytest.mark.parametrize("value", [[0], [-1], ["x"], "3,abc"])
async def test_invalid_ids_are_rejected_before_any_request(mcp_session, client, value):
    async with mcp_session(client) as mcp_client:
        result = await mcp_client.call_tool(
            "list_work_packages", {"type_ids": value}, raise_on_error=False
        )
    assert result.is_error
    assert client.filters == []


@pytest.mark.parametrize("ids", [None, [], "", '""', "[]"])
def test_no_ids_means_no_filter(ids):
    assert any_of("type", ids) is None


# Wrapped forms models send (#195): quoted again, escaped quotes, JSON text.
WRAPPED = {
    "quoted": '"3,4"',
    "escaped-quotes": '"\\"3,4\\""',
    "single-quotes": "'3, 4'",
    "json-text": "[3, 4]",
    "json-strings": '["3", "4"]',
    "parentheses": "(3,4)",
    "padded": "  3 , 4  ",
    "quoted-elements": ['"3"', " 4 "],
    # One element holding the whole list (#231).
    "one-element-string": ["3,4"],
    "one-element-quoted": ['"3,4"'],
    "one-element-json-text": ["[3, 4]"],
}


@pytest.mark.parametrize("value", WRAPPED.values(), ids=WRAPPED.keys())
def test_wrapped_strings_are_read_as_ids(value):
    assert as_id_list(value) == [3, 4]
    assert any_of("type", value) == {"type": {"operator": "=", "values": ["3", "4"]}}


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, None), ("", []), ("[]", []), ('""', []), (7, [7]), ("7", [7])],
)
def test_empty_and_single_values(value, expected):
    assert as_id_list(value) == expected


@pytest.mark.parametrize(
    "value",
    ["3,abc", "3;4", "1.5", [1.5], [None], {"a": 1}, 1.5, True, "3 4"],
    ids=repr,
)
def test_non_integer_ids_get_one_plain_error(value):
    with pytest.raises(PydanticCustomError) as raised:
        as_id_list(value)
    assert raised.value.message().startswith(
        "pass a list of integer IDs, e.g. [1, 7] (got "
    )


# Any Unicode whitespace is dropped, as str.strip() always did: an element
# made only of it is empty, not an invalid ID (review of #195).
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("3,\u00a0", [3]),
        ("3,\x0b", [3]),
        ("3,\x0c", [3]),
        ("3,\u3000", [3]),
        ("3,\x1c4", [3, 4]),
        ('\u00a0"3, 4"\u00a0', [3, 4]),
        ('" \u00a0[3]\u00a0 "', [3]),
    ],
    ids=repr,
)
def test_unicode_whitespace_is_dropped(value, expected):
    assert as_id_list(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(["7"], [7]), ([""], []), (['""'], []), (["[]"], []), ((" 3,4 ",), [3, 4])],
    ids=repr,
)
def test_one_element_lists(value, expected):
    assert as_id_list(value) == expected


@pytest.mark.parametrize("value", [["3,4", "5"], ["3", "4,5"]], ids=["first", "second"])
def test_a_comma_string_among_other_elements_is_not_split(value):
    # Only a list holding nothing but the string is read as that string.
    with pytest.raises(PydanticCustomError):
        as_id_list(value)


@pytest.mark.parametrize(
    "check", [as_non_empty_id_list, as_required_id_list], ids=["non-empty", "required"]
)
@pytest.mark.parametrize("value", [[], "", "[]", '""', [""], ["[]"]], ids=repr)
def test_non_empty_id_lists_refuse_no_ids(check, value):
    with pytest.raises(PydanticCustomError) as raised:
        check(value)
    assert raised.value.message() == "pass at least one integer ID, e.g. [1, 7]"


@pytest.mark.parametrize("value", WRAPPED.values(), ids=WRAPPED.keys())
def test_non_empty_id_lists_read_every_form(value):
    assert as_non_empty_id_list(value) == [3, 4]
    assert as_required_id_list(value) == [3, 4]


def test_none_is_omitted_for_non_empty_but_refused_for_required():
    assert as_non_empty_id_list(None) is None
    with pytest.raises(PydanticCustomError) as raised:
        as_required_id_list(None)
    assert raised.value.message() == (
        "pass a list of integer IDs, e.g. [1, 7] (got None)"
    )


def test_names_are_unwrapped_too():
    assert as_list("status,\u00a0type") == ["status", "type"]
    assert as_list("status,\u00a0") == ["status"]
    assert as_list('["status", "type"]') == ["status", "type"]
    assert as_list("'status', assignee") == ["status", "assignee"]
    assert as_list(["status, type"]) == ["status", "type"]


@pytest.mark.parametrize(
    "name", ["status_ids", "priority_ids", "type_ids", "version_ids"]
)
@pytest.mark.parametrize("value", WRAPPED.values(), ids=WRAPPED.keys())
async def test_wrapped_strings_over_mcp(mcp_session, client, name, value):
    async with mcp_session(client) as mcp_client:
        result = await mcp_client.call_tool(
            "list_work_packages", {name: value}, raise_on_error=False
        )
    assert not result.is_error, result.content[0].text
    field = name.removesuffix("_ids")
    assert _values(client.filters[0], field) == [["3", "4"]]


_ID_LIST_READERS = (as_id_list, as_non_empty_id_list, as_required_id_list)


def _id_list_parameters(tools):
    """(tool, parameter) for every parameter typed IdList, NonEmptyIdList or
    RequiredIdList (read by params.as_id_list and its variants)."""
    for tool in tools.values():
        for name, param in inspect.signature(tool.fn).parameters.items():
            metadata = getattr(param.annotation, "__metadata__", ())
            if any(getattr(m, "func", None) in _ID_LIST_READERS for m in metadata):
                yield tool.name, name


async def test_every_id_list_parameter_names_itself_in_the_error(mcp_session, client):
    tools = {t.name: t for t in await mcp.list_tools()}
    parameters = sorted(_id_list_parameters(tools))
    assert parameters == [
        ("create_meeting", "participant_ids"),
        ("create_membership", "role_ids"),
        ("list_backlog_work_packages", "priority_ids"),
        ("list_backlog_work_packages", "type_ids"),
        ("list_work_packages", "category_ids"),
        ("list_work_packages", "priority_ids"),
        ("list_work_packages", "status_ids"),
        ("list_work_packages", "type_ids"),
        ("list_work_packages", "version_ids"),
        ("mark_notifications_read", "notification_ids"),
        ("update_meeting", "participant_ids"),
        ("update_membership", "role_ids"),
    ]
    async with mcp_session(client) as mcp_client:
        for tool, name in parameters:
            result = await mcp_client.call_tool(
                tool, {name: '"\\"1,x\\""'}, raise_on_error=False
            )
            text = result.content[0].text
            assert result.is_error, (tool, name)
            assert text.startswith("Invalid input: "), text
            assert f"{name}: pass a list of integer IDs, e.g. [1, 7] (got 'x')" in text
    assert client.filters == []


async def test_the_reported_case_over_mcp(mcp_session, client):
    # The production run (#195): status_ids sent as '"\"1,7\""'.
    async with mcp_session(client) as mcp_client:
        result = await mcp_client.call_tool(
            "list_work_packages", {"status_ids": '"\\"1,7\\""'}, raise_on_error=False
        )
        bad = await mcp_client.call_tool(
            "list_work_packages", {"status_ids": "1,seven"}, raise_on_error=False
        )
    assert not result.is_error, result.content[0].text
    assert _values(client.filters[0], "status") == [["1", "7"]]
    assert bad.is_error
    assert bad.content[0].text == (
        "Invalid input: status_ids: pass a list of integer IDs, e.g. [1, 7] "
        "(got 'seven')"
    )


async def test_trailing_unicode_whitespace_over_mcp(mcp_session, client):
    # JSON carries a no-break space; "3, " still means [3], as before #195.
    async with mcp_session(client) as mcp_client:
        result = await mcp_client.call_tool(
            "list_work_packages", {"status_ids": "3, "}, raise_on_error=False
        )
    assert not result.is_error, result.content[0].text
    assert _values(client.filters[0], "status") == [["3"]]
