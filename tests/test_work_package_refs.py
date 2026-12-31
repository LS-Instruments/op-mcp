"""Work package IDs like "PROJ-42" (#283). Network-free.

Every parameter that takes a work package accepts its numeric ID, the same
as a string of digits, or a project-based ID (OpenProject 17.4+). The tools
resolve a project-based ID with one GET /work_packages/{ref} and send only
numeric IDs on, because OpenProject doesn't resolve them in filters or in
links inside request bodies. Older servers get "Unavailable".
"""

from types import SimpleNamespace
from typing import Annotated

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal
from pydantic import Field, TypeAdapter
from pydantic import ValidationError as PydanticValidationError
from test_meeting_writes import OUTCOME, _placed, _stored
from tool_args import validate_args

from openproject_mcp import compat, params
from openproject_mcp import tool_errors as te
from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.arguments import InvalidArgument
from openproject_mcp.services import work_package_refs
from openproject_mcp.tools import (
    attachments,
    file_links,
    hierarchy,
    meetings,
    relations,
    time_entries,
    watchers,
    work_packages,
)
from openproject_mcp.utils import compat_docs

SEMANTIC = "PROJ-42"
RESOLVED = 1234
SPEC_17 = {
    "paths": {
        "/api/v3/work_packages/{id}": {},
        "/api/v3/meetings/{id}/agenda_items": {},
        "/api/v3/meeting_outcomes": {},
    },
    "components": {
        "schemas": {
            "WorkPackageModel": {
                "allOf": [
                    {"$ref": "#/components/schemas/CustomFieldProperties"},
                    {"properties": {"id": {}, "displayId": {}, "subject": {}}},
                ]
            }
        }
    },
}
SPEC_16 = {
    "paths": {"/api/v3/work_packages/{id}": {}},
    "components": {
        "schemas": {"WorkPackageModel": {"properties": {"id": {}, "subject": {}}}}
    },
}

# Every parameter that takes a work package: (module, tool, parameter, the
# other arguments a call needs).
PARAMETERS = [
    (work_packages, "get_work_package", "work_package_id", {}),
    (work_packages, "update_work_package", "work_package_id", {"subject": "x"}),
    (work_packages, "update_work_package", "parent_id", {"work_package_id": 7}),
    (work_packages, "delete_work_package", "work_package_id", {}),
    (work_packages, "get_work_package_allowed_values", "work_package_id", {}),
    (work_packages, "add_work_package_comment", "work_package_id", {"comment": "c"}),
    (
        work_packages,
        "update_work_package_comment",
        "work_package_id",
        {"activity_id": 5, "comment": "c"},
    ),
    (work_packages, "list_work_package_activities", "work_package_id", {}),
    (
        work_packages,
        "create_work_package",
        "parent_id",
        {"project_id": 3, "subject": "s", "type_id": 1},
    ),
    (work_packages, "list_work_packages", "parent_id", {}),
    (hierarchy, "list_work_package_children", "work_package_id", {}),
    (
        relations,
        "create_work_package_relation",
        "from_id",
        {"to_id": 8, "type": "relates"},
    ),
    (
        relations,
        "create_work_package_relation",
        "to_id",
        {"from_id": 8, "type": "relates"},
    ),
    (relations, "list_work_package_relations", "work_package_id", {}),
    (
        relations,
        "list_relation_candidates",
        "work_package_id",
        {"type": "relates"},
    ),
    (watchers, "list_work_package_watchers", "work_package_id", {}),
    (watchers, "list_available_watchers", "work_package_id", {}),
    (file_links, "list_work_package_file_links", "work_package_id", {}),
    (watchers, "add_work_package_watcher", "work_package_id", {"user_id": 9}),
    (watchers, "remove_work_package_watcher", "work_package_id", {"user_id": 9}),
    (
        time_entries,
        "create_time_entry",
        "work_package_id",
        {"hours": 1.0, "spent_on": "2026-12-01", "activity_id": 1},
    ),
    (time_entries, "list_time_entries", "work_package_id", {}),
    (time_entries, "list_time_entry_activities", "work_package_id", {}),
    (attachments, "list_attachments", "work_package_id", {}),
    (attachments, "upload_attachment", "work_package_id", {"file_path": "FILE"}),
    (meetings, "add_meeting_agenda_item", "work_package_id", {"meeting_id": 7}),
    (
        meetings,
        "add_meeting_outcome",
        "work_package_id",
        {"meeting_id": 7, "agenda_item_id": 11},
    ),
]
# The tools that need a version of OpenProject themselves, and so read it
# first: that version is what an older server's answer names (#661).
GATED = {"add_meeting_agenda_item": "17.4", "add_meeting_outcome": "17.6"}
# The tool that sends no work package: it compares the numeric ID with the
# comment's own work package, and fails when they differ (#59).
COMPARED = "update_work_package_comment"
IDS = [f"{tool}.{param}" for _, tool, param, _ in PARAMETERS]

EMPTY = {"_embedded": {"elements": []}, "total": 0, "count": 0}


def _work_package(wp_id):
    body = hal.work_package(wp_id, f"WP {wp_id}", displayId=str(wp_id))
    # Without it an empty list of linked files is refused (#707).
    body["_links"]["fileLinks"] = {"href": f"/api/v3/work_packages/{wp_id}/file_links"}
    return body


class FakeClient:
    """Answers every call with something plausible and records it. GET
    /work_packages/PROJ-42 is work package 1234."""

    def __init__(self, version="17.9.8", spec=None, missing=None, commented=None):
        self.calls = []
        self.version = version
        self.spec = SPEC_17 if spec is None else spec
        self.missing = missing  # an exception for the semantic GET
        self.commented = commented or RESOLVED  # the work package of the comment

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)

        async def method(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return self._answer(name, args, kwargs)

        return method

    def _answer(self, name, args, kwargs):
        if name == "test_connection":
            return {"coreVersion": self.version} if self.version else {}
        if name == "get_api_spec":
            return self.spec
        if name == "get_work_package":
            ref = args[0] if args else kwargs["work_package_id"]
            if isinstance(ref, str):
                if self.missing is not None:
                    raise self.missing
                return _work_package(RESOLVED)
            return _work_package(ref)
        if name in ("create_work_package", "update_work_package"):
            return _work_package(RESOLVED)
        if name == "add_work_package_watcher":
            return {"id": 9, "name": "Ada"}
        if name in ("delete_work_package", "remove_work_package_watcher"):
            return True
        if name == "get_time_entry_activities":
            return [{"id": 1, "name": "Development", "default": True}]
        if name == "add_work_package_comment":
            return hal.comment_answer({"id": 5, "comment": {"raw": "c"}})
        if name in ("get_activity", "update_work_package_comment"):
            on = {"workPackage": {"href": f"/api/v3/work_packages/{self.commented}"}}
            return hal.comment_answer({"id": 5, "comment": {"raw": "c"}, "_links": on})
        if name == "create_time_entry":
            return hal.time_entry(9, embedded=True)
        if name == "create_work_package_relation":
            data = args[0]
            return hal.relation(9, (data["from_id"], "A"), (data["to_id"], "B"))
        if name == "upload_attachment":
            return {
                "id": 11,
                "fileName": "f.txt",
                "fileSize": 7,
                "contentType": "text/plain",
                "description": {"format": "plain", "raw": "", "html": ""},
                "createdAt": "2026-12-02T10:20:30.456Z",
                "status": "uploaded",
                "_links": {"author": {"href": "/api/v3/users/3", "title": "Ada"}},
            }
        if name == "get_meeting":
            return _stored(state="in_progress")
        if name in ("get_meeting_agenda_item", "create_meeting_agenda_item"):
            return _placed()
        if name == "create_meeting_outcome":
            return OUTCOME
        if name == "get_work_package_form":
            return {"_embedded": {"schema": {}, "payload": {}}}
        return dict(EMPTY)

    def downstream(self):
        """The calls after the resolving GET of the project-based ID."""
        return [
            call
            for call in self.calls
            if not (call[0] == "get_work_package" and call[1][:1] == (SEMANTIC,))
        ]


def _arguments(others, tmp_path):
    arguments = dict(others)
    if arguments.get("file_path") == "FILE":
        path = tmp_path / "f.txt"
        path.write_text("content", encoding="utf-8")
        arguments["file_path"] = str(path)
    return arguments


# --- the parameter type --------------------------------------------------------


@pytest.mark.parametrize(
    "value, expected",
    [
        (42, 42),
        (42.0, 42),
        ("42", 42),
        (" 42 ", 42),
        ("#42", 42),
        ("042", 42),  # OpenProject would read "042" as a semantic ID: 404
        ("+42", 42),  # pydantic's integer rules, as in 1.x
        ("42.0", 42),
        ("4_2", 42),
        ("#+42", 42),
        ("PROJ-42", "PROJ-42"),
        ("#PROJ-42", "PROJ-42"),
        ("  PROJ_1-7 ", "PROJ_1-7"),
        ("my-project-7", "my-project-7"),  # a classic identifier's alias
        ("m22-1", "m22-1"),  # case is kept: OpenProject matches it exactly
        ("1-2", "1-2"),
    ],
)
def test_a_work_package_id_is_normalised(value, expected):
    assert params.work_package_ref(value) == expected
    assert type(params.work_package_ref(value)) is type(expected)


@pytest.mark.parametrize(
    "value",
    [
        0,
        -1,
        "0",
        "-1",
        True,
        42.5,
        "",
        "  ",
        "#",
        "x",
        "PROJ",
        "PROJ-",
        "-42",
        "PROJ 42",
        "PROJ-42a",
        "PROJ/42",
        "+0",
        "42.5",
        "42.",
        "1e2",
        "²",  # str.isdigit() is True, int() fails
        "４２",  # full-width digits
        "a" * 120 + "-1",
        None,
        [42],
    ],
)
def test_anything_else_is_not_a_work_package_id(value):
    assert params.work_package_ref(value) is None


@pytest.mark.parametrize("module, tool, parameter, others", PARAMETERS, ids=IDS)
@pytest.mark.parametrize(
    "value, expected",
    [(42, 42), ("42", 42), (" #42", 42), (SEMANTIC, SEMANTIC), ("#PROJ-42", SEMANTIC)],
)
def test_every_parameter_takes_numbers_and_project_based_ids(
    module, tool, parameter, others, value, expected
):
    arguments = {**others, parameter: value}
    if "file_path" in arguments:
        arguments["file_path"] = "/tmp/f.txt"
    model = validate_args(getattr(module, tool), **arguments)
    assert getattr(model, parameter) == expected


# What the parameters took when they were Annotated[int, Field(gt=0)] (1.x):
# every value that passed then passes now, as the same number (#283).
_OLD_WORK_PACKAGE_ID = TypeAdapter(Annotated[int, Field(gt=0)])


@pytest.mark.parametrize(
    "value",
    [42, 42.0, "42", " 42 ", "042", "+42", "42.0", "4_2", "42\n", "00042"],
)
def test_every_id_the_int_parameter_took_is_still_taken(value):
    assert params.work_package_ref(value) == _OLD_WORK_PACKAGE_ID.validate_python(value)


@pytest.mark.parametrize("module, tool, parameter, others", PARAMETERS, ids=IDS)
@pytest.mark.parametrize("value", ["+42", "42.0", "4_2"])
def test_every_parameter_takes_the_lax_integer_strings(
    module, tool, parameter, others, value
):
    arguments = {**others, parameter: value}
    if "file_path" in arguments:
        arguments["file_path"] = "/tmp/f.txt"
    model = validate_args(getattr(module, tool), **arguments)
    assert getattr(model, parameter) == 42


@pytest.mark.parametrize("module, tool, parameter, others", PARAMETERS, ids=IDS)
@pytest.mark.parametrize("value", ["PROJ 42", "x", 0, "²"])
def test_every_parameter_refuses_other_values_with_one_message(
    module, tool, parameter, others, value
):
    arguments = {**others, parameter: value}
    if "file_path" in arguments:
        arguments["file_path"] = "/tmp/f.txt"
    with pytest.raises(PydanticValidationError) as caught:
        validate_args(getattr(module, tool), **arguments)
    errors = [e for e in caught.value.errors() if e["loc"][0] == parameter]
    assert len(errors) == 1, errors
    assert errors[0]["msg"].startswith("pass a work package ID: a number such as 42")


async def test_the_schema_says_integer_or_string():
    from openproject_mcp.server import mcp

    tool = await mcp.get_tool("get_work_package")
    schema = tool.parameters["properties"]["work_package_id"]
    assert [branch["type"] for branch in schema["anyOf"]] == ["integer", "string"]
    assert schema["anyOf"][1]["pattern"] == params.WORK_PACKAGE_REF_PATTERN


async def test_over_mcp_a_bad_id_is_invalid_input_and_reaches_no_server(call_tool):
    fake = FakeClient()
    result = await call_tool("get_work_package", {"work_package_id": "PROJ 42"}, fake)
    assert result.is_error
    assert result.content[0].text.startswith(
        "Invalid input: work_package_id: pass a work package ID"
    )
    assert fake.calls == []


async def test_over_mcp_a_project_based_id_is_resolved(call_tool):
    fake = FakeClient()
    result = await call_tool("get_work_package", {"work_package_id": "#PROJ-42"}, fake)
    assert "Work Package #1234" in result.content[0].text
    assert ("get_work_package", (SEMANTIC,), {}) in fake.calls


# --- every tool resolves before it sends ----------------------------------------


@pytest.mark.parametrize("module, tool, parameter, others", PARAMETERS, ids=IDS)
async def test_a_project_based_id_is_sent_on_as_the_numeric_id(
    tool_text, tmp_path, module, tool, parameter, others
):
    fake = FakeClient()
    arguments = {**_arguments(others, tmp_path), parameter: SEMANTIC}
    await tool_text(tool, fake, **arguments)

    gets = [
        c for c in fake.calls if c[0] == "get_work_package" and c[1][:1] == (SEMANTIC,)
    ]
    assert len(gets) == 1, fake.calls  # one GET resolves it
    downstream = repr(fake.downstream())
    assert SEMANTIC not in downstream
    # get_work_package's one request is the resolving GET.
    if tool not in ("get_work_package", COMPARED):
        assert str(RESOLVED) in downstream


@pytest.mark.parametrize("module, tool, parameter, others", PARAMETERS, ids=IDS)
@pytest.mark.parametrize("value", [77, "77", "#077"])
async def test_a_numeric_id_costs_no_extra_request(
    tool_text, tmp_path, module, tool, parameter, others, value
):
    fake = FakeClient(commented=77)
    arguments = {**_arguments(others, tmp_path), parameter: value}
    await tool_text(tool, fake, **arguments)
    names = [c[0] for c in fake.calls]
    # Nor the version and spec checks a project-based ID needs (the spec may
    # still be read for the project scope).
    assert tool in GATED or "test_connection" not in names
    assert tool == COMPARED or "77" in repr(fake.calls)
    assert not any(
        c[0] == "get_work_package" and isinstance(c[1][0], str)
        for c in fake.calls
        if c[1]
    )


@pytest.mark.parametrize("module, tool, parameter, others", PARAMETERS, ids=IDS)
async def test_a_direct_call_with_a_bad_id_is_invalid_input(
    tmp_path, module, tool, parameter, others
):
    # Called directly: over MCP the input schema refuses it first.
    fake = FakeClient()
    arguments = {**_arguments(others, tmp_path), parameter: "not an id"}
    with pytest.raises(ToolError, match=r"^Invalid input: .*pass a work package ID"):
        await getattr(module, tool)(**arguments, client=fake)
    checks = {"test_connection", "get_api_spec"} if tool in GATED else set()
    assert {call[0] for call in fake.calls} <= checks


@pytest.mark.parametrize("module, tool, parameter, others", PARAMETERS, ids=IDS)
async def test_an_older_server_says_unavailable(
    tool_text, tmp_path, module, tool, parameter, others
):
    fake = FakeClient(version="16.6.10")
    arguments = {**_arguments(others, tmp_path), parameter: SEMANTIC}
    with pytest.raises(ToolError, match=r"^Unavailable: ") as caught:
        await tool_text(tool, fake, **arguments)
    if tool in GATED:
        assert f"need OpenProject {GATED[tool]} or later" in str(caught.value)
        assert not [c for c in fake.calls if "meeting" in c[0]]
        return
    assert (
        "Work package IDs like 'PROJ-42' need OpenProject 17.4 or later; this "
        "server runs 16.6.10. Use the numeric work package ID."
    ) in str(caught.value)
    assert not [c for c in fake.calls if c[0] == "get_work_package"]


async def test_update_reads_the_work_package_once(tool_text):
    fake = FakeClient()
    await tool_text("update_work_package", fake, work_package_id=SEMANTIC, subject="x")
    gets = [c for c in fake.calls if c[0] == "get_work_package"]
    assert gets == [("get_work_package", (SEMANTIC,), {})]
    assert fake.calls[-1][0] != "get_work_package"
    update = next(c for c in fake.calls if c[0] == "update_work_package")
    assert update[1][0] == RESOLVED


async def test_delete_reads_the_work_package_once(tool_text):
    fake = FakeClient()
    text = await tool_text("delete_work_package", fake, work_package_id=SEMANTIC)
    gets = [c for c in fake.calls if c[0] == "get_work_package"]
    assert gets == [("get_work_package", (SEMANTIC,), {})]
    assert ("delete_work_package", (RESOLVED,), {}) in fake.calls
    assert "Work package #1234 deleted successfully" in text


async def test_a_relation_between_the_same_ids_resolves_once(tool_text):
    fake = FakeClient()
    await tool_text(
        "create_work_package_relation",
        fake,
        from_id=SEMANTIC,
        to_id=SEMANTIC,
        type="relates",
    )
    gets = [
        c for c in fake.calls if c[0] == "get_work_package" and c[1][:1] == (SEMANTIC,)
    ]
    assert len(gets) == 1


async def test_list_work_packages_ignores_the_parent_without_reading_it(tool_text):
    fake = FakeClient()
    await tool_text("list_work_packages", fake, parent_id=SEMANTIC, no_parent_only=True)
    assert not [c for c in fake.calls if c[0] == "get_work_package"]


# --- resolution and its errors ------------------------------------------------


async def test_a_numeric_id_is_returned_without_a_request():
    fake = FakeClient()
    assert await work_package_refs.resolve(fake, "#0042") == 42
    assert await work_package_refs.resolve_optional(fake, None) is None
    assert fake.calls == []


async def test_the_service_refuses_a_bad_id_as_the_callers_mistake():
    # Below the tools, a bad value is InvalidArgument: "Invalid input", not
    # "Internal error" (#275), and the service knows nothing of the tools.
    fake = FakeClient()
    with pytest.raises(InvalidArgument, match="pass a work package ID") as caught:
        await work_package_refs.resolve(fake, "not an id")
    assert te.category_of(caught.value) == te.INVALID_INPUT
    assert fake.calls == []


async def test_lookup_returns_the_work_package_it_read():
    fake = FakeClient()
    wp_id, read = await work_package_refs.lookup(fake, SEMANTIC)
    assert wp_id == RESOLVED and read["subject"] == "WP 1234"
    assert await work_package_refs.lookup(fake, 5) == (5, None)


async def test_fetch_reads_a_numeric_id_once_and_keeps_it():
    fake = FakeClient()
    assert (await work_package_refs.fetch(fake, 5))[0] == 5
    assert [c[0] for c in fake.calls] == ["get_work_package"]


async def test_not_found_names_the_id_and_hints_at_the_case():
    fake = FakeClient(missing=OpenProjectAPIError(404, "The work package ..."))
    with pytest.raises(OpenProjectAPIError) as caught:
        await work_package_refs.resolve(fake, "proj-42")
    assert caught.value.status == 404
    assert "No work package 'proj-42' was found" in str(caught.value)
    assert "case-sensitive: if you meant one, try 'PROJ-42'" in str(caught.value)


async def test_not_found_without_lowercase_has_no_case_hint():
    fake = FakeClient(missing=OpenProjectAPIError(404, "gone"))
    with pytest.raises(OpenProjectAPIError) as caught:
        await work_package_refs.resolve(fake, SEMANTIC)
    assert "case-sensitive" not in str(caught.value)


@pytest.mark.parametrize(
    "ref",
    [
        "my-project-7",  # a classic alias: "MY-PROJECT-7" can't exist
        "abcdefghijk-7",  # 11 letters: longer than a semantic identifier
        "1abc-7",  # a semantic identifier starts with a letter
    ],
)
async def test_no_case_hint_where_the_upper_case_id_cannot_exist(ref):
    fake = FakeClient(missing=OpenProjectAPIError(404, "gone"))
    with pytest.raises(OpenProjectAPIError) as caught:
        await work_package_refs.resolve(fake, ref)
    assert f"No work package '{ref}' was found" in str(caught.value)
    assert "case-sensitive" not in str(caught.value)


@pytest.mark.parametrize("ref", ["proj_1-7", "abcdefghij-7", "Proj-7"])
async def test_a_case_hint_where_the_upper_case_id_can_exist(ref):
    fake = FakeClient(missing=OpenProjectAPIError(404, "gone"))
    with pytest.raises(OpenProjectAPIError) as caught:
        await work_package_refs.resolve(fake, ref)
    assert f"try '{ref.upper()}'" in str(caught.value)


async def test_a_tool_reports_not_found(tool_text):
    fake = FakeClient(missing=OpenProjectAPIError(404, "gone"))
    with pytest.raises(ToolError, match=r"^Not found: Failed to list relations: No "):
        await tool_text("list_work_package_relations", fake, work_package_id=SEMANTIC)


async def test_a_400_from_an_older_server_is_unavailable():
    """Before 17.4 the path ID is an integer: a string gets 400 Bad Request.
    With the version hidden (non-admin keys) and no usable spec, that answer
    decides."""
    fake = FakeClient(
        version=None,
        spec={},
        missing=OpenProjectAPIError(400, "Bad request: id is invalid"),
    )
    with pytest.raises(compat.FeatureUnavailable) as caught:
        await work_package_refs.resolve(fake, SEMANTIC)
    assert str(caught.value) == (
        "Work package IDs like 'PROJ-42' are not available on this server: it "
        "refused 'PROJ-42' (Bad request: id is invalid), as OpenProject before "
        "17.4 does. Use the numeric work package ID."
    )


async def test_a_400_from_a_new_server_stays_what_it_is():
    fake = FakeClient(missing=OpenProjectAPIError(400, "something else"))
    with pytest.raises(OpenProjectAPIError, match="something else") as caught:
        await work_package_refs.resolve(fake, SEMANTIC)
    assert not isinstance(caught.value, compat.FeatureUnavailable)


async def test_a_422_with_version_and_spec_unknown_stays_what_it_is():
    """Only a 400 reads as an older server: a 422 is ValidationError too, but
    OpenProject before 17.4 doesn't answer it."""
    fake = FakeClient(
        version=None,
        spec={},
        missing=OpenProjectAPIError(422, "x"),
    )
    with pytest.raises(OpenProjectAPIError, match="x") as caught:
        await work_package_refs.resolve(fake, SEMANTIC)
    assert caught.value.status == 422
    assert not isinstance(caught.value, compat.FeatureUnavailable)


async def test_other_errors_pass_unchanged():
    fake = FakeClient(missing=OpenProjectAPIError(500, "boom"))
    with pytest.raises(OpenProjectAPIError, match="boom"):
        await work_package_refs.resolve(fake, SEMANTIC)


async def test_a_spec_without_display_id_is_unavailable_before_the_request():
    fake = FakeClient(version=None, spec=SPEC_16)
    with pytest.raises(compat.FeatureUnavailable) as caught:
        await work_package_refs.resolve(fake, SEMANTIC)
    assert "its API doesn't offer them (they need OpenProject 17.4 or later)" in str(
        caught.value
    )
    assert not [c for c in fake.calls if c[0] == "get_work_package"]


async def test_17_4_is_enough():
    fake = FakeClient(version="17.4.0")
    assert await work_package_refs.resolve(fake, SEMANTIC) == RESOLVED


async def test_17_3_is_not():
    fake = FakeClient(version="17.3.4")
    with pytest.raises(compat.FeatureUnavailable, match="this server runs 17.3.4"):
        await work_package_refs.resolve(fake, SEMANTIC)


# --- the capability signal in the API spec -------------------------------------


@pytest.mark.parametrize(
    "spec, expected",
    [
        (SPEC_17, True),
        (SPEC_16, False),
        (
            {
                "components": {
                    "schemas": {
                        "WorkPackageModel": {
                            "properties": {"displayId": {}, "subject": {}}
                        }
                    }
                }
            },
            True,
        ),
        ({"paths": {}}, None),
        (
            {
                "components": {
                    "schemas": {"WorkPackageModel": {"allOf": [{"$ref": "x"}]}}
                }
            },
            None,
        ),
        ({"components": {"schemas": {"WorkPackageModel": "?"}}}, None),
        ([], None),
    ],
)
def test_display_id_in_the_spec(spec, expected):
    assert compat._lists_display_id(spec) is expected


async def test_the_spec_is_read_once_for_both_facts():
    fake = FakeClient()
    assert await compat.lists_display_id(fake) is True
    assert await compat.has_endpoint(fake, "/api/v3/work_packages/{id}") is True
    assert await compat.lists_display_id(fake) is True
    assert [c[0] for c in fake.calls] == ["get_api_spec"]


async def test_a_denied_spec_is_unknown_and_remembered():
    class Denied(FakeClient):
        def _answer(self, name, args, kwargs):
            if name == "get_api_spec":
                raise OpenProjectAPIError(403, "no")
            return super()._answer(name, args, kwargs)

    fake = Denied()
    assert await compat.lists_display_id(fake) is None
    assert await compat.lists_display_id(fake) is None
    assert [c[0] for c in fake.calls] == ["get_api_spec"]


async def test_a_failed_spec_read_is_retried():
    class Flaky(FakeClient):
        def _answer(self, name, args, kwargs):
            if name == "get_api_spec" and len(self.calls) == 1:
                raise OpenProjectAPIError(503, "later")
            return super()._answer(name, args, kwargs)

    fake = Flaky()
    assert await compat.lists_display_id(fake) is None
    assert await compat.lists_display_id(fake) is True


# --- the generated compatibility page ------------------------------------------


def test_the_compatibility_page_lists_every_parameter():
    assert compat_docs.work_package_ref_parameters() == sorted(
        (tool, parameter) for _, tool, parameter, _ in PARAMETERS
    )


def test_the_detail_leads_with_a_project_based_id():
    from openproject_mcp.mapping.work_packages import work_package
    from openproject_mcp.presentation import render

    wp = _work_package(RESOLVED)
    assert render(work_package(wp)).startswith("✅ Work Package #1234\n")
    wp["displayId"] = SEMANTIC
    assert render(work_package(wp)).startswith("✅ Work Package PROJ-42 (#1234)\n")


def test_an_optional_parameter_may_be_null():
    model = validate_args(work_packages.list_work_packages, parent_id=None)
    assert model.parent_id is None


async def test_a_failed_version_read_leaves_the_spec_to_decide():
    class NoVersion(FakeClient):
        def _answer(self, name, args, kwargs):
            if name == "test_connection":
                raise OpenProjectAPIError(503, "later")
            return super()._answer(name, args, kwargs)

    assert await work_package_refs.resolve(NoVersion(), SEMANTIC) == RESOLVED
    with pytest.raises(compat.FeatureUnavailable, match="its API doesn't offer"):
        await work_package_refs.resolve(NoVersion(spec=SPEC_16), SEMANTIC)


# --- the integration check for older servers ---------------------------------


@pytest.mark.parametrize("core_version", [None, "17.4.0", "18.0.1"])
async def test_the_older_server_check_skips_unless_the_server_is_older(
    core_version,
):
    """A live smoke run reports no version: the check can't tell an older
    server from a newer one, so it skips instead of failing on 17.4+."""
    import test_integration_semantic_ids as semantic

    async def called(*_, **__):
        raise AssertionError("the check reached the server")

    target = SimpleNamespace(core_version=core_version)
    with pytest.raises(pytest.skip.Exception):
        await semantic.test_older_servers_say_unavailable(target, called)


def test_the_server_instructions_name_project_based_ids():
    """The instructions say the tools take numeric IDs; they must not leave
    out the exception the work package parameters make (#283)."""
    from openproject_mcp.instructions import INSTRUCTIONS

    ids_section = INSTRUCTIONS.split("\nIDs\n", 1)[1].split("\n\n", 1)[0]
    assert "'PROJ-42'" in ids_section
    assert "17.4" in ids_section
