"""scripts/schema_compat.py: output and input schemas against the last
release (#321, #458).

ADR 0002, D2 (a) and part 6. The comparison is checked case by case with
synthetic schemas, one case per item of D2's lists and per keyword the script
understands; the input side (#458) per kind of narrowing and widening; the
marks on sample commit messages; and the whole check in a throwaway git
repository. No network.
"""

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent

_spec = importlib.util.spec_from_file_location(
    "schema_compat", ROOT / "scripts" / "schema_compat.py"
)
assert _spec and _spec.loader
schema_compat = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = schema_compat  # dataclasses look their module up
_spec.loader.exec_module(schema_compat)

Kind = schema_compat.Kind
compare = schema_compat.compare

STR = {"type": "string", "description": "A name."}
INT = {"type": "integer", "description": "An ID."}
NULLABLE_STR = {"anyOf": [{"type": "string"}, {"type": "null"}], "description": "A."}


def obj(required: bool = True, **properties):
    """An open object, as a result model publishes it: every field required."""
    schema = {"type": "object", "properties": properties}
    if required and properties:
        schema["required"] = sorted(properties)
    return schema


def found(old, new) -> set[tuple[str, str, str]]:
    return {(c.path, c.kind.value, c.what) for c in compare(old, new)}


def kinds(old, new) -> set[str]:
    return {c.kind.value for c in compare(old, new)}


# --- D2 (a), breaking ---------------------------------------------------------


def test_removing_a_field_is_breaking():
    assert found(obj(id=INT, name=STR), obj(id=INT)) == {
        ("name", "breaking", "field removed")
    }


def test_renaming_a_field_is_breaking():
    assert found(obj(id=INT, name=STR), obj(id=INT, title=STR)) == {
        ("name", "breaking", "field removed"),
        ("title", "additive", "field added"),
    }


def test_changing_a_fields_type_is_breaking():
    assert found(obj(id=INT), obj(id=STR)) == {
        ("id", "not breaking", "description changed"),
        ("id", "breaking", "type changed from integer to string"),
    }


def test_widening_integer_to_number_is_breaking():
    number = {"type": "number", "description": INT["description"]}
    assert found(obj(id=INT), obj(id=number)) == {
        ("id", "breaking", "type widened from integer to number")
    }


def test_adding_a_type_is_breaking():
    both = {"type": ["integer", "string"], "description": INT["description"]}
    assert found(obj(id=INT), obj(id=both)) == {("id", "breaking", "type string added")}


def test_replacing_one_of_two_types_is_a_type_change():
    old = obj(x={"type": ["integer", "string"]})
    assert found(old, obj(x={"type": ["integer", "boolean"]})) == {
        ("x", "breaking", "type changed from integer or string to boolean")
    }


def test_making_a_non_null_field_nullable_is_breaking():
    nullable = {"anyOf": [STR, {"type": "null"}], "description": STR["description"]}
    assert found(obj(name=STR), obj(name=nullable)) == {
        ("name", "breaking", "made nullable")
    }


def test_making_it_nullable_with_a_type_list_is_breaking_too():
    assert found(STR, {**STR, "type": ["string", "null"]}) == {
        ("", "breaking", "made nullable")
    }


def test_adding_a_value_to_an_enum_is_breaking():
    old = {"type": "string", "enum": ["created", "updated"]}
    new = {"type": "string", "enum": ["created", "updated", "deleted"]}
    assert found(old, new) == {("", "breaking", 'value "deleted" added')}


def test_a_const_becoming_an_enum_with_more_values_is_breaking():
    old = {"const": "created", "type": "string"}
    new = {"enum": ["created", "updated"], "type": "string"}
    assert found(old, new) == {("", "breaking", 'value "updated" added')}


def test_a_literal_becoming_a_free_string_is_breaking():
    old = {"type": "string", "enum": ["created", "updated"]}
    assert found(old, {"type": "string"}) == {
        ("", "breaking", 'no longer limited to ["created", "updated"]')
    }


def test_changing_the_root_shape_is_breaking():
    old = obj(items={"type": "array", "items": INT})
    new = {"type": "array", "items": INT}
    assert found(old, new) == {
        ("", "breaking", "root shape changed: type changed from object to array")
    }


def test_moving_a_fact_to_the_text_only_is_a_removed_field():
    old = obj(text=NULLABLE_STR, name=STR)
    assert found(old, obj(name=STR)) == {("text", "breaking", "field removed")}


def test_a_field_no_longer_required_is_breaking():
    old = obj(id=INT, name=STR)
    new = {**old, "required": ["id"]}
    assert found(old, new) == {("name", "breaking", "no longer required")}


def test_changes_inside_nested_objects_and_list_items_are_found():
    old = obj(items={"type": "array", "items": obj(id=INT, status=obj(name=STR))})
    new = obj(items={"type": "array", "items": obj(id=INT, status=obj())})
    assert found(old, new) == {
        ("items[].status.name", "breaking", "field removed"),
    }


def test_a_new_field_on_a_closed_object_is_breaking():
    old = {**obj(id=INT), "additionalProperties": False}
    new = {**obj(id=INT, name=STR), "additionalProperties": False}
    assert found(old, new) == {("name", "breaking", "field added to a closed object")}


def test_opening_a_closed_object_is_breaking():
    old = {**obj(id=INT), "additionalProperties": False}
    assert found(old, obj(id=INT)) == {
        ("", "breaking", "object opened to other fields")
    }


def test_opening_a_closed_object_to_typed_fields_says_so():
    old = {**obj(id=INT), "additionalProperties": False}
    new = {**obj(id=INT), "additionalProperties": {"type": "string"}}
    assert found(old, new) == {("", "breaking", "object opened to other fields")}


def test_closing_an_object_to_typed_fields_is_not_breaking():
    old = {**obj(id=INT), "additionalProperties": {"type": "string"}}
    new = {**obj(id=INT), "additionalProperties": False}
    assert found(old, new) == {("", "not breaking", "object closed to other fields")}


def test_items_allowed_in_an_array_that_had_none_is_breaking():
    old = {"type": "array", "items": False}
    assert found(old, {"type": "array", "items": STR}) == {
        ("[]", "breaking", "values valid where none were")
    }


def test_dropping_every_constraint_is_breaking():
    assert found(obj(id=INT), obj(id={"description": "Anything."})) == {
        ("id", "not breaking", "description changed"),
        ("id", "breaking", "any value now valid"),
    }


def test_changing_or_removing_a_format_is_breaking():
    date = {"type": "string", "format": "date"}
    assert found(date, {"type": "string", "format": "date-time"}) == {
        ("", "breaking", "format changed from date to date-time")
    }
    assert found(date, {"type": "string"}) == {("", "breaking", "format date removed")}


@pytest.mark.parametrize(
    ("old", "new", "what"),
    [
        ({"minimum": 0}, {"minimum": -1}, "lower bound relaxed"),
        ({"exclusiveMinimum": 0}, {"minimum": 0}, "lower bound relaxed"),
        ({"maximum": 100}, {}, "upper bound removed"),
        ({"maxLength": 10}, {"maxLength": 11}, "maxLength relaxed"),
        ({"minItems": 1}, {}, "minItems removed"),
        ({"pattern": "^a"}, {"pattern": "^b"}, "pattern changed"),
        ({"pattern": "^a"}, {}, "pattern removed"),
    ],
)
def test_relaxing_a_bound_is_breaking(old, new, what):
    assert found({"type": "number", **old}, {"type": "number", **new}) == {
        ("", "breaking", what)
    }


def test_what_it_cant_prove_is_breaking_and_says_why():
    old = obj(kind={"oneOf": [STR, INT]})
    new = obj(kind={"oneOf": [STR, INT, {"type": "boolean"}]})
    assert found(old, new) == {
        ("kind", "breaking", "can't prove compatible: unsupported keyword oneOf")
    }


def test_an_unknown_keyword_left_unchanged_is_no_change():
    schema = obj(kind={"oneOf": [STR, INT]})
    assert compare(schema, json.loads(json.dumps(schema))) == []


def test_only_a_description_changed_next_to_an_unknown_keyword_is_not_breaking():
    old = {"oneOf": [STR, INT], "description": "Old."}
    assert found(old, {**old, "description": "New."}) == {
        ("", "not breaking", "description changed")
    }


def test_a_ref_is_unprovable():
    assert kinds(obj(a={"$ref": "#/$defs/A"}), obj(a={"$ref": "#/$defs/B"})) == {
        "breaking"
    }


# --- D2 (a), not breaking -----------------------------------------------------


def test_a_new_field_is_additive_because_objects_are_open():
    assert found(obj(id=INT), obj(id=INT, name=STR)) == {
        ("name", "additive", "field added")
    }


def test_making_a_nullable_field_non_null_is_not_breaking():
    assert found(obj(name=NULLABLE_STR), obj(name={**STR, "description": "A."})) == {
        ("name", "not breaking", "no longer nullable")
    }


def test_descriptions_and_other_annotations_are_not_breaking():
    old = obj(id=INT)
    new = obj(id={**INT, "description": "The ID.", "title": "Id"})
    new["description"] = "A result."
    assert found(old, new) == {
        ("", "not breaking", "description changed"),
        ("id", "not breaking", "description changed"),
        ("id", "not breaking", "title changed"),
    }


def test_removing_an_enum_value_is_not_breaking():
    old = {"type": "string", "enum": ["created", "updated"]}
    assert found(old, {"type": "string", "enum": ["created"]}) == {
        ("", "not breaking", 'value "updated" removed')
    }


def test_narrowing_number_to_integer_is_not_breaking():
    assert kinds({"type": "number"}, {"type": "integer"}) == set()


def test_a_field_now_required_is_not_breaking():
    old = {**obj(id=INT, name=STR), "required": ["id"]}
    assert found(old, obj(id=INT, name=STR)) == {
        ("name", "not breaking", "now required")
    }


def test_tightening_a_bound_or_adding_a_format_is_not_breaking():
    old = {"type": "string", "maxLength": 10}
    new = {"type": "string", "maxLength": 5, "format": "date"}
    assert kinds(old, new) == {"not breaking"}


def test_a_closed_object_dropping_a_required_field_says_it_was_required():
    old = {**obj(id=INT, name=STR), "additionalProperties": False}
    new = {**obj(id=INT), "additionalProperties": False}
    assert found(old, new) == {("name", "breaking", "required field removed")}


def test_a_default_added_removed_or_changed_is_not_breaking_in_an_output():
    assert found(INT, {**INT, "default": 1}) == {("", "not breaking", "default added")}
    assert found({**INT, "default": 1}, INT) == {
        ("", "not breaking", "default removed")
    }
    assert found({**INT, "default": 1}, {**INT, "default": 2}) == {
        ("", "not breaking", "default changed")
    }


def test_a_closed_object_dropping_an_optional_field_is_not_breaking():
    old = {**obj(required=False, id=INT, name=STR), "additionalProperties": False}
    new = {**obj(required=False, id=INT), "additionalProperties": False}
    assert found(old, new) == {("name", "not breaking", "optional field removed")}


def test_identical_schemas_have_no_changes():
    schema = obj(id=INT, name=NULLABLE_STR, tags={"type": "array", "items": STR})
    assert compare(schema, json.loads(json.dumps(schema))) == []


# --- tools --------------------------------------------------------------------


def test_publishing_a_schema_is_additive():
    changes = schema_compat.compare_tools({"t": None}, {"t": obj(id=INT)})
    assert [(c.kind, c.what) for c in changes["t"]] == [
        (Kind.ADDITIVE, "output schema published")
    ]


def test_with_no_snapshot_at_the_release_every_schema_is_additive():
    changes = schema_compat.compare_tools(None, {"t": obj(id=INT), "u": None})
    assert list(changes) == ["t"]
    assert changes["t"][0].kind is Kind.ADDITIVE


def test_removing_a_schema_or_a_tool_is_breaking():
    old = {"t": obj(id=INT), "u": obj(id=INT)}
    changes = schema_compat.compare_tools(old, {"t": None})
    assert {t: [c.what for c in cs] for t, cs in changes.items()} == {
        "u": ["tool removed"],
        "t": ["output schema removed"],
    }


def test_an_experimental_tools_changes_are_never_breaking():
    old = {"t": obj(id=INT, name=STR), "u": obj(id=INT), "v": obj(id=INT)}
    new = {"t": obj(id=INT), "v": obj(id=INT, name=STR)}
    changes = schema_compat.compare_tools(old, new, experimental={"t", "u", "v"})
    assert {t: [(c.kind, c.what) for c in cs] for t, cs in changes.items()} == {
        "u": [(Kind.COMPATIBLE, "tool removed (experimental in the release)")],
        "t": [(Kind.COMPATIBLE, "field removed (experimental in the release)")],
        "v": [(Kind.ADDITIVE, "field added")],
    }


def test_a_tool_stable_in_the_release_stays_under_the_contract():
    # experimental names the release's tags: u is tagged only now
    old = {"t": obj(id=INT, name=STR), "u": obj(id=INT, name=STR)}
    new = {"t": obj(id=INT), "u": obj(id=INT)}
    changes = schema_compat.compare_tools(old, new, experimental={"t"})
    assert [c.kind for c in changes["u"]] == [Kind.BREAKING]


def test_tools_without_a_schema_on_both_sides_are_not_listed():
    assert schema_compat.compare_tools({"t": None}, {"t": None}) == {}


def test_the_snapshot_loads_every_tool_with_its_schema_or_none():
    def read(path):
        return (ROOT / path).read_text(encoding="utf-8")

    snapshot = schema_compat.load_snapshot(read)
    listing = json.loads((ROOT / schema_compat.SNAPSHOT).read_text(encoding="utf-8"))
    assert list(snapshot.schemas) == [tool["name"] for tool in listing]
    assert all(s is None or isinstance(s, dict) for s in snapshot.schemas.values())
    tagged = {
        tool["name"]
        for tool in listing
        if "experimental" in tool["_meta"]["fastmcp"]["tags"]
    }
    assert snapshot.experimental == tagged
    assert snapshot.inputs == {tool["name"]: tool["inputSchema"] for tool in listing}


def test_the_snapshot_names_the_experimental_tools():
    listing = [
        {"name": "t", "_meta": {"fastmcp": {"tags": ["experimental"]}}},
        {"name": "u", "_meta": {"fastmcp": {"tags": ["other"]}}},
        {"name": "v"},
    ]
    snapshot = schema_compat.load_snapshot(lambda path: json.dumps(listing))
    assert snapshot.experimental == {"t"}
    assert snapshot.schemas == {"t": None, "u": None, "v": None}


def test_a_missing_snapshot_loads_as_none():
    assert schema_compat.load_snapshot(lambda path: None) is None


# --- input schemas (#458) -----------------------------------------------------


def args(*required: str, **properties):
    """A tool's arguments, as fastmcp publishes them: a closed object."""
    schema = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        schema["required"] = sorted(required)
    return schema


def param(**schema):
    return {"description": "A parameter.", **schema}


def inputs(old, new) -> set[tuple[str, str, str]]:
    changes = schema_compat.compare_inputs({"t": old}, {"t": new}).get("t", [])
    return {(c.path, c.kind.value, c.what) for c in changes}


# Breaking: the new schema refuses a call the release's accepted.


def test_removing_a_parameter_is_breaking():
    assert inputs(args(a=param(type="integer")), args()) == {
        ("a", "breaking", "parameter removed")
    }


def test_renaming_a_parameter_is_breaking():
    old = args("a", a=param(type="integer"))
    new = args("b", b=param(type="integer"))
    assert inputs(old, new) == {
        ("a", "breaking", "parameter removed"),
        ("b", "breaking", "required parameter added"),
    }


def test_a_new_required_parameter_is_breaking():
    assert inputs(args(), args("a", a=param(type="integer"))) == {
        ("a", "breaking", "required parameter added")
    }


def test_making_a_parameter_required_is_breaking():
    old = args(a=param(type="integer", default=1))
    new = args("a", a=param(type="integer"))
    assert inputs(old, new) == {
        ("a", "breaking", "default removed"),
        ("a", "breaking", "now required"),
    }


@pytest.mark.parametrize(
    ("old", "new", "what"),
    [
        ({"type": ["integer", "string"]}, {"type": "integer"}, "type string removed"),
        (
            {"anyOf": [{"type": "integer"}, {"type": "string"}]},
            {"type": "integer"},
            "type string removed",
        ),
        (
            {"type": "number"},
            {"type": "integer"},
            "type narrowed from number to integer",
        ),
        (
            {"type": "string"},
            {"type": "integer"},
            "type changed from string to integer",
        ),
    ],
)
def test_narrowing_a_parameters_type_is_breaking(old, new, what):
    assert inputs(args(a=param(**old)), args(a=param(**new))) == {
        ("a", "breaking", what)
    }


def test_removing_an_enum_value_from_a_parameter_is_breaking():
    old = args(a=param(type="string", enum=["x", "y"]))
    new = args(a=param(type="string", enum=["x"]))
    assert inputs(old, new) == {("a", "breaking", 'value "y" removed')}


def test_limiting_a_free_parameter_to_values_is_breaking():
    old = args(a=param(type="string"))
    new = args(a=param(type="string", enum=["x"]))
    assert inputs(old, new) == {("a", "breaking", 'now limited to ["x"]')}


@pytest.mark.parametrize(
    ("old", "new", "what"),
    [
        ({}, {"minimum": 1}, "lower bound added"),
        ({"minimum": 1}, {"minimum": 2}, "lower bound tightened"),
        ({"minimum": 0}, {"exclusiveMinimum": 0}, "lower bound tightened"),
        ({}, {"exclusiveMinimum": 0}, "lower bound added"),
        ({}, {"maximum": 100}, "upper bound added"),
        ({"maximum": 100}, {"maximum": 50}, "upper bound tightened"),
    ],
)
def test_adding_or_tightening_a_bound_is_breaking(old, new, what):
    old, new = {"type": "integer", **old}, {"type": "integer", **new}
    assert inputs(args(a=param(**old)), args(a=param(**new))) == {
        ("a", "breaking", what)
    }


@pytest.mark.parametrize(
    ("old", "new", "what"),
    [
        ({}, {"minLength": 1}, "minLength added"),
        ({"minLength": 1}, {"minLength": 2}, "minLength tightened"),
        ({}, {"maxLength": 120}, "maxLength added"),
        ({"maxLength": 120}, {"maxLength": 100}, "maxLength tightened"),
        ({}, {"pattern": "^[a-z]+$"}, "pattern added"),
        ({"pattern": "^[a-z]+$"}, {"pattern": "^[a-y]+$"}, "pattern changed"),
        ({}, {"format": "date"}, "format date added"),
        (
            {"format": "date"},
            {"format": "date-time"},
            "format changed from date to date-time",
        ),
    ],
)
def test_adding_or_tightening_a_string_limit_is_breaking(old, new, what):
    old, new = {"type": "string", **old}, {"type": "string", **new}
    assert inputs(args(a=param(**old)), args(a=param(**new))) == {
        ("a", "breaking", what)
    }


@pytest.mark.parametrize(
    ("old", "new", "what"),
    [
        ({}, {"minItems": 1}, "minItems added"),
        ({"maxItems": 10}, {"maxItems": 5}, "maxItems tightened"),
    ],
)
def test_adding_or_tightening_an_item_count_is_breaking(old, new, what):
    old = {"type": "array", "items": {"type": "integer"}, **old}
    new = {"type": "array", "items": {"type": "integer"}, **new}
    assert inputs(args(a=param(**old)), args(a=param(**new))) == {
        ("a", "breaking", what)
    }


def test_narrowing_a_list_parameters_items_is_breaking():
    old = args(a=param(type="array", items={"type": ["integer", "string"]}))
    new = args(a=param(type="array", items={"type": "integer"}))
    assert inputs(old, new) == {("a[]", "breaking", "type string removed")}


def test_closing_the_arguments_is_breaking():
    old = {**args(a=param(type="integer")), "additionalProperties": True}
    assert inputs(old, args(a=param(type="integer"))) == {
        ("", "breaking", "closed to other parameters")
    }


def test_closing_a_nested_object_is_breaking_and_names_its_fields():
    nested = {"type": "object", "properties": {"x": {"type": "integer"}}}
    old = args(a=param(**nested))
    new = args(a=param(**nested, additionalProperties=False))
    assert inputs(old, new) == {("a", "breaking", "closed to other fields")}


def test_removing_a_field_from_an_open_nested_object_is_breaking():
    # The new object still takes y, but pydantic ignores a field a model
    # doesn't name: the call no longer passes it on.
    def m(*names):
        props = {n: {"type": "integer"} for n in names}
        return args(m=param(type="object", properties=props, required=list(names)))

    assert inputs(m("x", "y"), m("x")) == {
        (
            "m.y",
            "breaking",
            "field removed; the new schema takes it only as an unnamed field",
        )
    }


def test_a_field_of_a_nested_object_is_a_field_not_a_parameter():
    nested = {"type": "object", "additionalProperties": False}
    old = args(a=param(**nested, properties={"x": {"type": "integer"}}))
    new = args(a=param(**nested, properties={}))
    assert inputs(old, new) == {("a.x", "breaking", "field removed")}


def test_making_a_nullable_parameter_non_null_is_breaking():
    old = args(a=param(anyOf=[{"type": "integer"}, {"type": "null"}], default=None))
    new = args(a=param(type="integer", default=1))
    assert inputs(old, new) == {
        ("a", "breaking", "no longer nullable"),
        ("a", "breaking", "default changed"),
    }


def test_changing_a_default_is_breaking():
    old = args(a=param(type="integer", default=50))
    new = args(a=param(type="integer", default=100))
    assert inputs(old, new) == {("a", "breaking", "default changed")}


def test_removing_a_default_is_breaking():
    old = args(a=param(type="integer", default=50))
    assert inputs(old, args(a=param(type="integer"))) == {
        ("a", "breaking", "default removed")
    }


def test_the_same_default_written_another_way_is_no_change():
    old = args(a=param(type="number", default=1))
    assert inputs(old, args(a=param(type="number", default=1.0))) == set()


@pytest.mark.parametrize(
    ("old", "new", "what"),
    [
        ({"exclusiveMinimum": 0}, {"minimum": 1}, None),
        ({"minimum": 1}, {"exclusiveMinimum": 0}, None),
        ({"exclusiveMaximum": 10}, {"maximum": 9}, None),
        ({"minimum": 0.5}, {"minimum": 1}, None),
        ({"exclusiveMinimum": 0}, {"minimum": 2}, "lower bound tightened"),
        ({"exclusiveMaximum": 10}, {"maximum": 8}, "upper bound tightened"),
    ],
)
def test_an_integers_exclusive_bound_is_the_inclusive_one_it_equals(old, new, what):
    old, new = {"type": "integer", **old}, {"type": "integer", **new}
    expected = {("a", "breaking", what)} if what else set()
    assert inputs(args(a=param(**old)), args(a=param(**new))) == expected
    # The output side reads it the same way.
    assert kinds(new, old) == ({"breaking"} if what else set())


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ({"type": "integer", "exclusiveMinimum": 0}, {"type": "number", "minimum": 1}),
        (
            {"type": "integer", "minimum": 1},
            {"type": "number", "exclusiveMinimum": 0.5},
        ),
    ],
)
def test_a_bound_against_integers_is_read_as_an_integer_bound(old, new):
    assert inputs(args(a=param(**old)), args(a=param(**new))) == set()
    # Output side: a number at least 1 against integers above 0.
    output_old = {"type": "number", "minimum": 1}
    assert kinds(output_old, {"type": "integer", "exclusiveMinimum": 0}) == set()
    output_old = {"type": "number", "exclusiveMinimum": 0.5}
    assert kinds(output_old, {"type": "integer", "exclusiveMinimum": 0}) == set()


def test_reordering_an_anyof_of_open_objects_is_no_break():
    a = {"type": "object", "properties": {"p": INT, "q": STR}}
    b = {"type": "object", "properties": {"p": INT}}
    old = args(x=param(anyOf=[a, b]))
    assert inputs(old, args(x=param(anyOf=[b, a]))) == set()
    # A branch's annotations aren't compared; a real change still breaks.
    changed = {**a, "description": "Another.", "properties": {"p": INT, "q": INT}}
    found_ = inputs(old, args(x=param(anyOf=[b, changed])))
    assert {(path, kind) for path, kind, _ in found_} == {("x.q", "breaking")}


def test_a_numbers_exclusive_bound_stays_exclusive():
    old = args(a=param(type="number", exclusiveMinimum=0))
    new = args(a=param(type="number", minimum=1))
    assert inputs(old, new) == {("a", "breaking", "lower bound tightened")}


def test_what_it_cant_prove_for_an_input_is_breaking():
    old = args(a=param(oneOf=[{"type": "integer"}, {"type": "string"}]))
    new = args(a=param(oneOf=[{"type": "integer"}]))
    assert inputs(old, new) == {
        ("a", "breaking", "can't prove compatible: unsupported keyword oneOf")
    }


def test_removing_the_input_schema_is_breaking():
    changes = schema_compat.compare_inputs({"t": args()}, {"t": None})
    assert [(c.kind, c.what) for c in changes["t"]] == [
        (Kind.BREAKING, "input schema removed")
    ]


# Not breaking: every call the release's schema accepted is still accepted.


def test_a_new_optional_parameter_is_additive():
    assert inputs(args(), args(a=param(type="integer", default=1))) == {
        ("a", "additive", "optional parameter added")
    }


def test_making_a_parameter_optional_is_not_breaking():
    old = args("a", a=param(type="integer"))
    new = args(a=param(type="integer", default=1))
    assert inputs(old, new) == {
        ("a", "not breaking", "default added"),
        ("a", "not breaking", "no longer required"),
    }


@pytest.mark.parametrize(
    ("old", "new", "what"),
    [
        ({"type": "integer"}, {"type": ["integer", "string"]}, None),
        ({"type": "integer"}, {"type": "number"}, None),
        (
            {"type": "string", "enum": ["x"]},
            {"type": "string", "enum": ["x", "y"]},
            'value "y" added',
        ),
        ({"type": "string", "enum": ["x"]}, {"type": "string"}, None),
        ({"type": "integer", "minimum": 1}, {"type": "integer"}, "lower bound removed"),
        (
            {"type": "integer", "maximum": 5},
            {"type": "integer", "maximum": 9},
            "upper bound relaxed",
        ),
        ({"type": "string", "maxLength": 5}, {"type": "string"}, "maxLength removed"),
        (
            {"type": "string", "minLength": 2},
            {"type": "string", "minLength": 1},
            "minLength relaxed",
        ),
        ({"type": "string", "pattern": "^a"}, {"type": "string"}, "pattern removed"),
        (
            {"type": "string", "format": "date"},
            {"type": "string"},
            "format date removed",
        ),
        ({"type": "integer"}, {"type": ["integer", "null"]}, "made nullable"),
    ],
)
def test_widening_a_parameter_is_not_breaking(old, new, what):
    # compare() lists no narrowing, so a type widened isn't listed either way.
    expected = {("a", "not breaking", what)} if what else set()
    assert inputs(args(a=param(**old)), args(a=param(**new))) == expected


def test_opening_the_arguments_is_not_breaking():
    new = {**args(a=param(type="integer")), "additionalProperties": True}
    assert inputs(args(a=param(type="integer")), new) == {
        ("", "not breaking", "opened to other parameters")
    }


def test_a_description_change_is_not_breaking():
    old = args(a=param(type="integer"))
    new = args(a={**param(type="integer"), "description": "Another."})
    assert inputs(old, new) == {("a", "not breaking", "description changed")}


def test_input_changes_of_an_experimental_tool_are_never_breaking():
    changes = schema_compat.compare_inputs(
        {"t": args(a=param(type="integer"))}, {"t": args()}, experimental={"t"}
    )
    assert [(c.kind, c.what) for c in changes["t"]] == [
        (Kind.COMPATIBLE, "parameter removed (experimental in the release)")
    ]


def test_only_tools_in_both_snapshots_have_input_changes():
    # u is new; v is gone: the output side reports "tool removed".
    old = {"t": args(), "v": args()}
    assert schema_compat.compare_inputs(old, {"t": args(), "u": args()}) == {}
    assert schema_compat.compare_inputs(None, {"t": args()}) == {}


# Every wording compare() has, read the other way round (INVERSE). Each pair
# is compared both ways; together they reach every INVERSE entry.
_WORDINGS = [
    (obj(id=INT, name=STR), obj(id=INT)),  # field removed / added
    (args("a", a=param(type="integer")), args()),  # required field removed
    (args(a=param(type="integer")), args()),  # optional field removed
    (
        {"properties": {"x": INT}, "additionalProperties": {"type": "integer"}},
        {"properties": {}, "additionalProperties": {"type": "number"}},
    ),  # field removed; additionalProperties allows more
    (
        {**obj(id=INT), "additionalProperties": {"type": "integer"}},
        {
            **obj(id=INT, x={"type": "number"}),
            "additionalProperties": {"type": "integer"},
        },
    ),  # field added; the old additionalProperties rejects it
    ({**obj(id=INT), "required": []}, obj(id=INT)),  # (no longer) required
    (args(), {**args(), "additionalProperties": True}),  # closed / opened
    ({"type": "integer", "default": 1}, {"type": "integer", "default": 2}),
    ({"type": "integer", "default": 1}, {"type": "integer"}),
    ({"type": "integer", "description": "A."}, {"type": "integer"}),
    ({"type": "integer", "$schema": "x"}, {"type": "integer"}),
    ({"type": "array", "items": False}, {"type": "array", "items": INT}),
    (obj(id=INT), obj(id={"description": "Anything."})),
    ({"type": "integer"}, {"type": ["integer", "null"]}),
    ({"type": "integer"}, {"anyOf": [{"type": "integer"}, {"format": "x"}]}),
    ({"type": "string", "enum": ["x"]}, {"type": "string", "enum": ["x", "y"]}),
    ({"type": "string", "enum": ["x"]}, {"type": "string", "format": "x"}),
    ({"type": "string", "enum": ["x"]}, {"enum": ["x", 1]}),
    ({"type": "integer"}, {"type": "number"}),
    ({"type": "integer"}, {"type": ["integer", "string"]}),
    ({"type": "integer"}, {"type": "string"}),
    (obj(), {"type": "array"}),  # root shape changed
    ({"type": "string", "format": "date"}, {"type": "string", "format": "time"}),
    ({"type": "string", "format": "date"}, {"type": "string"}),
    ({"type": "string", "pattern": "a"}, {"type": "string", "pattern": "b"}),
    ({"type": "string", "pattern": "a"}, {"type": "string"}),
    ({"type": "integer", "minimum": 1}, {"type": "integer", "minimum": 2}),
    ({"type": "integer", "minimum": 1}, {"type": "integer"}),
    ({"type": "string", "maxLength": 1}, {"type": "string", "maxLength": 2}),
    ({"type": "string", "maxLength": 1}, {"type": "string"}),
    (obj(a={"oneOf": [INT]}), obj(a={"oneOf": [STR]})),  # can't prove compatible
]


def test_every_wording_reads_the_other_way_round():
    used = set()
    for a, b in _WORDINGS:
        for change in [*compare(a, b), *compare(b, a)]:
            inverted = schema_compat.invert(change)
            assert "(read the other way)" not in inverted.what, change
            what = change.what.removeprefix(schema_compat.ROOT_SHAPE)
            used.update(
                i
                for i, (pattern, _, _) in enumerate(schema_compat.INVERSE)
                if pattern.fullmatch(what)
            )
    unused = [
        schema_compat.INVERSE[i][0].pattern
        for i in range(len(schema_compat.INVERSE))
        if i not in used
    ]
    assert unused == []


def test_every_literal_wording_reads_the_other_way_round():
    # A wording added to compare() later must join INVERSE (and _WORDINGS).
    # Those built with an f-string are left to the test above.
    source = (ROOT / "scripts" / "schema_compat.py").read_text(encoding="utf-8")
    comparison = source[source.index("# --- values") : source.index("def _exempt")]
    literals = {
        m.group(1)
        for m in re.finditer(
            r'(?:Kind\.\w+,|what =|why =)\s*"((?:[^"\\]|\\.)*)"', comparison
        )
    }
    assert "required field removed" in literals  # the scan finds them
    unmatched = sorted(
        what
        for what in literals - {"tightened", "relaxed"}  # halves of one wording
        if not any(p.fullmatch(what) for p, _, _ in schema_compat.INVERSE)
    )
    assert unmatched == []


def test_an_unknown_wording_keeps_its_kind():
    change = schema_compat.Change("a", Kind.BREAKING, "something new")
    assert schema_compat.invert(change) == schema_compat.Change(
        "a", Kind.BREAKING, "something new (read the other way)"
    )


# --- schema corrections (ADR 0003) --------------------------------------------


def correction(field="name", tool="t", issue=7, changes=("made nullable",)):
    return schema_compat.Correction(
        tool, field, tuple(changes), "16.4.1", issue, "OpenProject sent null."
    )


def _corrected(release, head, *entries, experimental=()):
    """apply_corrections on tool t: (path, kind, what) of t's changes, and
    (entry field, why) of the stale and the refused entries."""
    old, new = {"t": release}, {"t": head}
    result = schema_compat.apply_corrections(
        schema_compat.compare_tools(old, new, experimental),
        old,
        new,
        entries,
        experimental,
    )
    changes = {(c.path, c.kind.value, c.what) for c in result.found.get("t", [])}
    stale = [(e.field, why) for e, why in result.stale]
    refused = [(e.field, why) for e, why in result.refused]
    return changes, stale, refused


def test_a_correction_passes_a_field_made_nullable_without_a_mark():
    changes, stale, refused = _corrected(
        obj(id=INT, name=STR), obj(id=INT, name=NULLABLE_STR), correction()
    )
    assert changes == {
        ("name", "not breaking", "description changed"),
        ("name", "correction", "made nullable: schema correction (ADR 0003, #7)"),
    }
    assert stale == refused == []


@pytest.mark.parametrize(
    ("old", "new", "what"),
    [
        (
            {"type": "integer"},
            {"type": "number"},
            "type widened from integer to number",
        ),
        ({"type": "integer"}, {"type": ["integer", "string"]}, "type string added"),
        (
            {"type": "string", "enum": ["a"]},
            {"type": "string", "enum": ["a", "b"]},
            'value "b" added',
        ),
        (
            {"type": "string", "const": "a"},
            {"type": "string"},
            'no longer limited to ["a"]',
        ),
        (
            {"type": "integer", "minimum": 1},
            {"type": "integer", "minimum": 0},
            "lower bound relaxed",
        ),
        ({"type": "integer", "maximum": 9}, {"type": "integer"}, "upper bound removed"),
        ({"type": "string", "maxLength": 9}, {"type": "string"}, "maxLength removed"),
        ({"type": "array", "minItems": 1}, {"type": "array"}, "minItems removed"),
        (
            {"type": "string", "format": "date"},
            {"type": "string"},
            "format date removed",
        ),
        ({"type": "string", "pattern": "^a"}, {"type": "string"}, "pattern removed"),
    ],
)
def test_a_correction_passes_every_kind_of_widening(old, new, what):
    changes, stale, refused = _corrected(
        obj(x=old), obj(x=new), correction("x", changes=[what])
    )
    assert changes == {("x", "correction", f"{what}: schema correction (ADR 0003, #7)")}
    assert stale == refused == []


@pytest.mark.parametrize(
    ("name", "what"),
    [
        ({"type": ["integer", "null"]}, "type changed from string to integer"),
        ({"type": ["object", "null"]}, "type changed from string to object"),
    ],
)
def test_a_correction_doesnt_pass_more_than_a_widening_of_its_field(name, what):
    changes, stale, refused = _corrected(
        obj(id=INT, name=STR), obj(id=INT, name=name), correction()
    )
    assert {("name", "breaking", "made nullable"), ("name", "breaking", what)} <= (
        changes
    )
    assert not any(kind == "correction" for _, kind, _ in changes)
    assert stale == []
    assert refused == [
        ("name", f"the field changed in more ways than the entry lists: {what}")
    ]


@pytest.mark.parametrize(
    ("new", "what"),
    [
        (obj(id=INT), "field removed"),  # removed
        (obj(id=INT, title=STR), "field removed"),  # renamed
        (obj(id=INT, name={"description": "A."}), "any value now valid"),
    ],
)
def test_a_correction_of_a_change_the_check_doesnt_report_passes_nothing(new, what):
    changes, stale, refused = _corrected(obj(id=INT, name=STR), new, correction())
    assert ("name", "breaking", what) in changes
    assert not any(kind == "correction" for _, kind, _ in changes)
    assert [field for field, _ in stale] == ["name"]
    assert refused == []


def test_a_correction_doesnt_pass_a_field_no_longer_required():
    old = obj(id=INT, name=STR)
    new = {**obj(id=INT, name=NULLABLE_STR), "required": ["id"]}
    changes, _, refused = _corrected(old, new, correction())
    assert ("name", "breaking", "no longer required") in changes
    assert refused == [
        (
            "name",
            "the field changed in more ways than the entry lists: no longer required",
        )
    ]


def test_a_correction_passes_only_the_changes_it_lists():
    # ADR 0003: "a widening bundled with other schema changes" stays breaking,
    # widenings included: each needs its own evidence.
    old = obj(id=INT, name={"type": "string", "maxLength": 10})
    new = obj(id=INT, name={"type": ["string", "integer", "null"]})
    changes, stale, refused = _corrected(old, new, correction())
    assert {(p, k) for p, k, _ in changes} == {("name", "breaking")}
    assert stale == []
    assert refused == [
        (
            "name",
            "the field changed in more ways than the entry lists: "
            "maxLength removed; type integer added",
        )
    ]
    listed = ("made nullable", "maxLength removed", "type integer added")
    changes, stale, refused = _corrected(old, new, correction(changes=listed))
    assert {(p, k) for p, k, _ in changes} == {("name", "correction")}
    assert stale == refused == []


def test_a_correction_doesnt_outlive_the_change_it_lists():
    # The release has the correction; a later widening of the same field
    # doesn't keep the entry alive.
    old = obj(id=INT, name=NULLABLE_STR)
    new = obj(id=INT, name={"type": ["string", "integer", "null"]})
    changes, stale, refused = _corrected(old, new, correction())
    assert ("name", "breaking", "type integer added") in changes
    assert stale == [
        (
            "name",
            "against the release, the check reports no made nullable at this "
            "field: the release has the correction already, or the entry doesn't "
            "name the tool, the field or the change as the check reports them",
        )
    ]
    assert refused == []


def test_a_correction_with_a_change_the_check_doesnt_report_is_stale():
    listed = ("made nullable", "maxLength removed")
    changes, stale, _ = _corrected(
        obj(name=STR), obj(name=NULLABLE_STR), correction(changes=listed)
    )
    assert ("name", "breaking", "made nullable") in changes
    assert [why.split(" at this field")[0] for _, why in stale] == [
        "against the release, the check reports no maxLength removed"
    ]


def test_a_correction_doesnt_pass_a_widening_bundled_with_a_narrowing():
    old = obj(x={"type": "string", "maxLength": 9})
    new = obj(x={"type": ["string", "null"], "maxLength": 5})
    changes, _, refused = _corrected(old, new, correction("x"))
    assert ("x", "breaking", "made nullable") in changes
    assert refused == [
        (
            "x",
            "the field also accepts less than in the release (the release's "
            "schema against the new one: maxLength relaxed)",
        )
    ]


def test_a_correction_doesnt_pass_a_narrowing_inside_its_field():
    old = obj(status=obj(id=INT))
    new = obj(status={**obj(id={**INT, "minimum": 1}), "type": ["object", "null"]})
    changes, _, refused = _corrected(old, new, correction("status"))
    assert ("status", "breaking", "made nullable") in changes
    assert refused == [
        (
            "status",
            "the field also accepts less than in the release (the release's "
            "schema against the new one: lower bound removed)",
        )
    ]


def test_a_correction_leaves_breaking_changes_elsewhere_breaking():
    changes, stale, refused = _corrected(
        obj(id=INT, name=STR, items={"type": "array", "items": obj(title=STR)}),
        obj(id=STR, name=NULLABLE_STR, items={"type": "array", "items": obj()}),
        correction(),
    )
    assert {(path, kind) for path, kind, _ in changes if kind != "not breaking"} == {
        ("id", "breaking"),
        ("items[].title", "breaking"),
        ("name", "correction"),
    }
    assert stale == refused == []


def test_a_correction_covers_its_field_and_not_one_inside_it():
    old = obj(status=obj(name=STR))
    new = obj(status=obj(name=NULLABLE_STR))
    changes, stale, _ = _corrected(old, new, correction("status"))
    assert ("status.name", "breaking", "made nullable") in changes
    assert [field for field, _ in stale] == ["status"]


def test_a_correction_the_release_already_has_is_stale():
    schema = obj(id=INT, name=NULLABLE_STR)
    changes, stale, refused = _corrected(schema, schema, correction())
    assert changes == set()
    assert stale == [
        (
            "name",
            "against the release, the check reports no made nullable at this "
            "field: the release has the correction already, or the entry doesn't "
            "name the tool, the field or the change as the check reports them",
        )
    ]
    assert refused == []


def test_a_correction_of_no_such_field_or_tool_is_stale():
    _, stale, _ = _corrected(
        obj(id=INT, name=STR),
        obj(id=INT, name=NULLABLE_STR),
        correction("title"),
        correction(tool="u"),
    )
    assert [field for field, _ in stale] == ["title", "name"]


def test_a_correction_of_an_experimental_tool_is_stale():
    changes, stale, _ = _corrected(
        obj(name=STR), obj(name=NULLABLE_STR), correction(), experimental={"t"}
    )
    assert ("name", "not breaking", "made nullable (experimental in the release)") in (
        changes
    )
    assert stale == [
        ("name", "the tool is experimental in the release, outside the contract")
    ]


# --- the schema-corrections file ----------------------------------------------

ENTRY = """
[[correction]]
tool = "t"
field = "items[].title"
changes = ["made nullable"]
openproject = "16.4.1"
issue = 7
reason = "OpenProject 16.4.1 sends null for an untitled item."
"""


def _load(text):
    return schema_compat.load_corrections(lambda path: text)


def test_the_corrections_file_loads():
    assert _load(ENTRY + ENTRY.replace('"t"', '"u"')) == [
        schema_compat.Correction(
            "t",
            "items[].title",
            ("made nullable",),
            "16.4.1",
            7,
            "OpenProject 16.4.1 sends null for an untitled item.",
        ),
        schema_compat.Correction(
            "u",
            "items[].title",
            ("made nullable",),
            "16.4.1",
            7,
            "OpenProject 16.4.1 sends null for an untitled item.",
        ),
    ]


@pytest.mark.parametrize("text", ["", "# only comments\n"])
def test_an_empty_corrections_file_has_no_entries(text):
    assert _load(text) == []


def test_a_missing_corrections_file_has_no_entries():
    assert _load(None) == []


def test_the_committed_corrections_file_loads():
    read = schema_compat.working_tree(ROOT)
    assert read(schema_compat.CORRECTIONS) is not None
    schema_compat.load_corrections(read)


def test_the_corrections_files_example_is_a_valid_entry():
    text = (ROOT / schema_compat.CORRECTIONS).read_text(encoding="utf-8")
    example = [
        line.removeprefix("#   ")
        for line in text.splitlines()
        if line.startswith("#   ")
    ]
    (entry,) = _load("\n".join(example))
    assert entry.issue == 123


@pytest.mark.parametrize(
    ("text", "error"),
    [
        (
            ENTRY.replace("issue = 7\n", ""),
            "correction 1: missing keys ['issue'], unknown keys []",
        ),
        (
            ENTRY + "expires = 2027-01-01\n",
            "correction 1: missing keys [], unknown keys ['expires']",
        ),
        (ENTRY + ENTRY, "correction 2: t items[].title is listed twice"),
        (ENTRY.replace('"items[].title"', '""'), "field must be a non-empty string"),
        (ENTRY.replace('"t"', "1"), "tool must be a non-empty string"),
        (ENTRY.replace("issue = 7", 'issue = "#7"'), "issue must be an issue number"),
        (ENTRY.replace("issue = 7", "issue = true"), "issue must be an issue number"),
        (ENTRY.replace("issue = 7", "issue = 0"), "issue must be an issue number"),
        (
            ENTRY.replace('"16.4.1"', "16"),
            "openproject must be a version string",
        ),
        (
            ENTRY.replace('"16.4.1"', '"latest"'),
            "openproject must be a version string",
        ),
        (
            ENTRY.replace('changes = ["made nullable"]\n', ""),
            "correction 1: missing keys ['changes'], unknown keys []",
        ),
        *(
            (
                ENTRY.replace('["made nullable"]', bad),
                "changes must list the field's breaking changes",
            )
            for bad in ("[]", '"made nullable"', "[1]", '[""]')
        ),
        *(
            (
                ENTRY.replace('"made nullable"', f'"{what}"'),
                f"'{what}' is not a widening a schema correction may consist of",
            )
            for what in (
                "field removed",
                "no longer required",
                "type changed from string to integer",
                "object opened to other fields",
                "made nullable; field removed",
            )
        ),
        (
            ENTRY.replace('["made nullable"]', '["made nullable", "made nullable"]'),
            "changes lists a change twice",
        ),
        ("[correction]\ntool = 't'\n", "each entry is a [[correction]] table"),
        ("correction = [1]\n", "correction 1: each entry is a [[correction]] table"),
        ('correction = ["a"]\n', "correction 1: each entry is a [[correction]] table"),
        ("[[corrections]]\ntool = 't'\n", "unknown keys ['corrections']"),
        ("[[correction]\n", "not TOML"),
    ],
)
def test_a_malformed_corrections_file_is_refused(text, error):
    with pytest.raises(ValueError, match=re.escape(error)):
        _load(text)


# --- what a branch introduces -------------------------------------------------


def _introduced(release, base, head) -> list[tuple[str, str]]:
    found = schema_compat.compare_tools({"t": release}, {"t": head})
    since_base = schema_compat.compare_tools({"t": base}, {"t": head})
    return [(c.path, c.what) for _, c in schema_compat.introduced(found, since_base)]


def test_a_bound_relaxed_again_is_introduced_though_the_message_is_the_same():
    def x(minimum):
        return obj(x={"type": "integer", "minimum": minimum})

    # release -> base and release -> head both say "lower bound relaxed"
    assert _introduced(x(5), x(3), x(0)) == [("x", "lower bound relaxed")]


def test_a_limit_removed_after_the_base_freed_a_literal_is_introduced():
    release = obj(x={"type": "string", "enum": ["a"]})
    base = obj(x={"type": "string", "maxLength": 10})
    # both against the release: "no longer limited to ["a"]"
    assert _introduced(release, base, obj(x={"type": "string"})) == [
        ("x", "maxLength removed")
    ]


def test_a_field_the_base_removed_comes_back_as_an_addition():
    release = obj(id=INT, y=STR)
    assert _introduced(release, obj(id=INT), obj(id=INT, y=INT)) == []


def test_undoing_a_base_tightening_elsewhere_is_not_introduced():
    def x(a, b):
        return obj(x=obj(**a, b={"type": "integer", **b}))

    release = x({"a": INT}, {})
    base = x({}, {"minimum": 0})  # a removed (marked); b tightened
    head = x({}, {})  # b as in the release
    assert _introduced(release, base, head) == []


def test_a_break_unrelated_to_the_bases_is_introduced():
    release = obj(a=INT, b=INT)
    assert _introduced(release, obj(b=INT), obj()) == [("b", "field removed")]


# --- marking a breaking change ------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "feat!: drop the text field",
        "feat(news)!: rename author",
        "fix!: make due_date nullable",
        "refactor: move news\n\nBREAKING CHANGE: news results changed shape",
        "feat(news): x\n\nWhy.\n\nBREAKING-CHANGE: author is now a Ref\nRefs: #1",
    ],
)
def test_a_breaking_change_is_marked_by_bang_or_footer(message):
    assert schema_compat.is_marked(message)


@pytest.mark.parametrize(
    "message",
    [
        "feat: add a field",
        "feat(news): nothing breaks!",
        "docs: BREAKING CHANGE: in the subject is not a footer",
        "fix: x\n\nbreaking change: lowercase is not the token",
        "fix: x\n\nThis is a BREAKING CHANGE: but not at a line start",
        "Merge pull request #1 from x/y",
    ],
)
def test_other_messages_are_not_marked(message):
    assert not schema_compat.is_marked(message)


# --- the whole check in a throwaway repository --------------------------------


def _git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    done = subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=True,
        encoding="utf-8",
    )
    return done.stdout.strip()


def _snapshot(repo: Path, experimental=(), inputs=None, **schemas) -> None:
    """The tools/list snapshot: each tool's output schema, and its input
    schema from `inputs` (none when it isn't there)."""
    listing = [
        {
            "name": n,
            **({"inputSchema": inputs[n]} if n in (inputs or {}) else {}),
            "outputSchema": s,
            "_meta": {
                "fastmcp": {"tags": ["experimental"] if n in experimental else []}
            },
        }
        for n, s in schemas.items()
    ]
    path = repo / schema_compat.SNAPSHOT
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(listing), encoding="utf-8")


def _commit(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", message)


@pytest.fixture
def repo(tmp_path):
    """A release v1.0.0 without a snapshot, and a 2.0.0 with t's schema; main
    is at the 2.0.0 release, and HEAD is a branch off it."""
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "README").write_text("x", encoding="utf-8")
    _commit(tmp_path, "chore: first")
    _git(tmp_path, "tag", "v1.0.0")
    _snapshot(tmp_path, t=obj(id=INT, name=STR), u=None)
    _commit(tmp_path, "feat!: publish t's schema")
    _git(tmp_path, "tag", "v2.0.0")
    _git(tmp_path, "tag", "v2.1.0-rc.1")  # not a final release: not compared with
    _git(tmp_path, "checkout", "-q", "-b", "topic")
    return tmp_path


def _run(repo: Path, *args: str) -> int:
    return schema_compat.main(["--base", "main", *args], cwd=repo)


def test_against_a_release_without_a_snapshot_everything_passes(repo, capsys):
    assert _run(repo, "--against", "v1.0.0") == 0
    out = capsys.readouterr().out
    assert "v1.0.0 has no tests/snapshots/tools_list.json" in out
    assert "no input schema to compare with" in out
    assert "No input schema changed." not in out
    assert "output schema published" in out


def test_an_unmarked_breaking_change_fails_and_is_reported(repo, capsys):
    _snapshot(repo, t=obj(id=INT), u=None)
    _commit(repo, "feat(t): drop name")
    assert _run(repo) == 1
    out = capsys.readouterr().out
    assert "v2.0.0 (the last release)" in out
    assert "name: field removed" in out
    assert "Failed: no commit" in out


def test_a_marked_breaking_change_passes(repo, capsys):
    _snapshot(repo, t=obj(id=INT), u=None)
    _commit(repo, "feat(t)!: drop name")
    assert _run(repo) == 0
    assert "feat(t)!: drop name" in capsys.readouterr().out


def test_allow_breaking_passes_an_unmarked_one(repo):
    _snapshot(repo, t=obj(id=INT), u=None)  # not committed: the working tree
    assert _run(repo) == 1
    assert _run(repo, "--allow-breaking") == 0


def test_a_breaking_change_already_on_the_base_doesnt_need_a_new_mark(repo, capsys):
    _git(repo, "checkout", "-q", "main")
    _snapshot(repo, t=obj(id=INT), u=None)
    _commit(repo, "feat(t)!: drop name")
    _git(repo, "checkout", "-q", "-b", "other")
    _snapshot(repo, t=obj(id=INT), u=obj(id=INT))
    _commit(repo, "feat(u): publish u's schema")
    assert _run(repo) == 0
    assert "the base already had them" in capsys.readouterr().out


def test_a_new_break_on_a_field_the_base_broke_needs_its_own_mark(repo, capsys):
    # As GitHub runs it: HEAD is the pull request merged into main.
    _git(repo, "checkout", "-q", "main")
    _snapshot(repo, t=obj(id=INT, name={"type": "string", "enum": ["a"]}), u=None)
    _commit(repo, "feat(t): name is a literal")
    _git(repo, "tag", "v2.1.0")
    _snapshot(repo, t=obj(id=INT, name={"type": "string", "maxLength": 10}), u=None)
    _commit(repo, "feat(t)!: free the name")
    main = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-b", "pr")
    _snapshot(repo, t=obj(id=INT, name={"type": "string"}), u=None)
    _commit(repo, "feat(t): no length limit")
    _git(repo, "checkout", "-q", "--detach", "main")
    _git(repo, "merge", "-q", "--no-ff", "-m", "Merge pr into main", "pr")
    assert schema_compat.main(["--base", main], cwd=repo) == 1
    out = capsys.readouterr().out
    assert "t (output): name: maxLength removed" in out
    assert "Failed: no commit" in out


def test_an_experimental_tool_needs_no_mark(repo, capsys):
    _git(repo, "checkout", "-q", "main")
    _snapshot(repo, experimental={"t"}, t=obj(id=INT, name=STR), u=None)
    _commit(repo, "feat(t): make t experimental")
    _git(repo, "tag", "v2.1.0")
    _git(repo, "checkout", "-q", "-b", "drop-t")
    _snapshot(repo, u=None)
    _commit(repo, "feat(t): remove t")
    assert _run(repo) == 0
    assert "tool removed (experimental in the release)" in capsys.readouterr().out


def test_a_tool_made_experimental_after_the_release_still_needs_a_mark(repo):
    _snapshot(repo, experimental={"t"}, t=obj(id=INT), u=None)
    _commit(repo, "feat(t): make t experimental, drop name")
    assert _run(repo) == 1


def test_a_mark_already_released_doesnt_count(repo):
    # topic starts before v2.0.0's "feat!:" commit, so the range holds it
    _snapshot(repo, t=obj(id=INT), u=None)
    _commit(repo, "feat(t): drop name")
    assert schema_compat.main(["--base", "v1.0.0"], cwd=repo) == 1


def _corrections(repo: Path, *fields: str, changes=("made nullable",)) -> None:
    """The schema-corrections file, with an entry for each of t's fields."""
    entries = "".join(
        f'[[correction]]\ntool = "t"\nfield = "{field}"\n'
        f'changes = {json.dumps(list(changes))}\nopenproject = "16.4.1"\n'
        f'issue = 7\nreason = "OpenProject sent null."\n\n'
        for field in fields
    )
    path = repo / schema_compat.CORRECTIONS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(entries, encoding="utf-8")


def test_a_schema_correction_passes_without_a_mark(repo, capsys):
    _snapshot(repo, t=obj(id=INT, name=NULLABLE_STR), u=None)
    _corrections(repo, "name")
    _commit(repo, "fix(t): name may be null on OpenProject 16")
    assert _run(repo) == 0
    out = capsys.readouterr().out
    assert "correction    name: made nullable: schema correction (ADR 0003, #7)" in out
    assert "Passed: no breaking change." in out


def test_a_schema_correction_doesnt_pass_a_break_elsewhere(repo, capsys):
    _snapshot(repo, t=obj(name=NULLABLE_STR), u=None)
    _corrections(repo, "name")
    _commit(repo, "fix(t): name may be null; drop id")
    assert _run(repo) == 1
    out = capsys.readouterr().out
    assert "t (output): id: field removed" in out
    assert "Failed: no commit" in out


def test_a_schema_correction_on_main_isnt_stale_before_the_release(repo, capsys):
    _git(repo, "checkout", "-q", "main")
    _snapshot(repo, t=obj(id=INT, name=NULLABLE_STR), u=None)
    _corrections(repo, "name")
    _commit(repo, "fix(t): name may be null on OpenProject 16")
    _git(repo, "checkout", "-q", "-b", "next")
    _snapshot(repo, t=obj(id=INT, name=NULLABLE_STR), u=obj(id=INT))
    _commit(repo, "feat(u): publish u's schema")
    assert _run(repo) == 0
    assert "schema correction (ADR 0003, #7)" in capsys.readouterr().out


def test_a_schema_correction_is_stale_once_released(repo, capsys):
    _git(repo, "checkout", "-q", "main")
    _snapshot(repo, t=obj(id=INT, name=NULLABLE_STR), u=None)
    _corrections(repo, "name")
    _commit(repo, "fix(t): name may be null on OpenProject 16")
    _git(repo, "tag", "v2.0.1")
    _git(repo, "checkout", "-q", "-b", "next")
    _commit(repo, "chore: something else")
    assert _run(repo) == 1
    out = capsys.readouterr().out
    assert "Passed: no breaking change." in out
    assert "Failed: 1 stale schema correction(s)" in out
    assert "remove the entry" in out
    assert "t: name (#7): against the release, the check reports no made" in out


def test_a_stale_schema_correction_fails_even_with_allow_breaking(repo, capsys):
    _git(repo, "checkout", "-q", "main")
    _snapshot(repo, t=obj(id=INT, name=NULLABLE_STR), u=None)
    _corrections(repo, "name")
    _commit(repo, "fix(t): name may be null on OpenProject 16")
    _git(repo, "tag", "v2.0.1")
    _git(repo, "checkout", "-q", "-b", "next")
    _snapshot(repo, t=obj(name=NULLABLE_STR), u=None)
    _commit(repo, "feat(t)!: drop id")
    assert _run(repo, "--allow-breaking") == 1
    out = capsys.readouterr().out
    assert "allowed by --allow-breaking" in out
    assert "Failed: 1 stale schema correction(s)" in out


def test_a_released_schema_correction_doesnt_pass_a_later_widening(repo, capsys):
    _git(repo, "checkout", "-q", "main")
    _snapshot(repo, t=obj(id=INT, name=NULLABLE_STR), u=None)
    _corrections(repo, "name")
    _commit(repo, "fix(t): name may be null on OpenProject 16")
    _git(repo, "tag", "v2.0.1")
    _git(repo, "checkout", "-q", "-b", "next")
    widened = {"type": ["string", "integer", "null"]}
    _snapshot(repo, t=obj(id=INT, name=widened), u=None)
    _commit(repo, "feat(t): name may be an integer")
    assert _run(repo) == 1
    out = capsys.readouterr().out
    assert "schema correction (ADR 0003" not in out
    assert "t (output): name: type integer added" in out
    assert "Failed: no commit" in out
    assert "Failed: 1 stale schema correction(s)" in out
    assert "t: name (#7): against the release, the check reports no made" in out


def test_a_schema_correction_doesnt_pass_a_later_widening_before_the_release(
    repo, capsys
):
    _git(repo, "checkout", "-q", "main")
    _snapshot(repo, t=obj(id=INT, name={"type": "string", "maxLength": 10}), u=None)
    _commit(repo, "feat(t)!: limit the name")
    _git(repo, "tag", "v2.1.0")
    nullable = {"type": ["string", "null"], "maxLength": 10}
    _snapshot(repo, t=obj(id=INT, name=nullable), u=None)
    _corrections(repo, "name")
    _commit(repo, "fix(t): name may be null on OpenProject 16")
    _git(repo, "checkout", "-q", "-b", "next")
    widened = {"type": ["string", "integer", "null"]}
    _snapshot(repo, t=obj(id=INT, name=widened), u=None)
    _commit(repo, "feat(t): name may be an integer, of any length")
    assert _run(repo) == 1
    out = capsys.readouterr().out
    assert "schema correction (ADR 0003" not in out
    assert "that pass nothing (ADR 0003):" in out
    assert (
        "t: name (#7): the field changed in more ways than the entry lists: "
        "maxLength removed; type integer added"
    ) in out
    assert "this branch introduces 2" in out
    assert "Failed: no commit" in out


def test_a_schema_correction_with_a_narrowing_passes_nothing(repo, capsys):
    narrowed = {"type": ["string", "null"], "maxLength": 5}
    _snapshot(repo, t=obj(id=INT, name=narrowed), u=None)
    _corrections(repo, "name")
    _commit(repo, "fix(t): name may be null on OpenProject 16")
    assert _run(repo) == 1
    out = capsys.readouterr().out
    assert "breaking      name: made nullable" in out
    assert "that pass nothing (ADR 0003):" in out
    assert "t: name (#7): the field also accepts less than in the release" in out
    assert "Failed: no commit" in out


@pytest.fixture
def inputs_repo(repo):
    """repo, with t's input schema released in v2.1.0: an optional limit
    (default 50, at most 100) and a required name."""
    _git(repo, "checkout", "-q", "main")
    _snapshot(repo, inputs={"t": RELEASED_ARGS}, t=obj(id=INT, name=STR), u=None)
    _commit(repo, "feat(t): limit")
    _git(repo, "tag", "v2.1.0")
    _git(repo, "checkout", "-q", "-B", "topic")
    return repo


RELEASED_ARGS = args(
    "name",
    name=param(type="string"),
    limit=param(type="integer", maximum=100, default=50),
)


def _arguments(repo: Path, schema) -> None:
    _snapshot(repo, inputs={"t": schema}, t=obj(id=INT, name=STR), u=None)


def test_an_unmarked_input_break_fails_and_is_reported(inputs_repo, capsys):
    _arguments(inputs_repo, args("name", name=param(type="string")))
    _commit(inputs_repo, "refactor(t): drop limit")
    assert _run(inputs_repo) == 1
    out = capsys.readouterr().out
    assert "Input schemas: v2.1.0 against the working tree" in out
    assert "breaking      limit: parameter removed" in out
    assert "t (input): limit: parameter removed" in out
    assert "Failed: no commit" in out


def test_a_changed_default_fails_unmarked(inputs_repo, capsys):
    limit = param(type="integer", maximum=100, default=20)
    _arguments(inputs_repo, args("name", name=param(type="string"), limit=limit))
    _commit(inputs_repo, "fix(t): a smaller page")
    assert _run(inputs_repo) == 1
    assert "t (input): limit: default changed" in capsys.readouterr().out


def test_a_marked_input_break_passes(inputs_repo, capsys):
    limit = param(type="integer", maximum=10, default=50)
    _arguments(inputs_repo, args("name", name=param(type="string"), limit=limit))
    _commit(inputs_repo, "feat(t)!: at most 10")
    assert _run(inputs_repo) == 0
    out = capsys.readouterr().out
    assert "t (input): limit: upper bound tightened" in out
    assert "feat(t)!: at most 10" in out


def test_an_input_widening_passes_without_a_mark(inputs_repo, capsys):
    widened = args(
        name=param(type=["string", "null"], default=None),
        limit=param(type="integer", default=50),
        offset=param(type="integer", default=0),
    )
    _arguments(inputs_repo, widened)
    _commit(inputs_repo, "feat(t): an offset, and no limit on limit")
    assert _run(inputs_repo) == 0
    out = capsys.readouterr().out
    assert "additive      offset: optional parameter added" in out
    assert "not breaking  limit: upper bound removed" in out
    assert "not breaking  name: no longer required" in out
    assert "Passed: no breaking change." in out


def test_an_input_break_already_on_the_base_doesnt_need_a_new_mark(inputs_repo, capsys):
    _git(inputs_repo, "checkout", "-q", "main")
    _arguments(inputs_repo, args("name", name=param(type="string")))
    _commit(inputs_repo, "feat(t)!: drop limit")
    _git(inputs_repo, "checkout", "-q", "-b", "other")
    _commit(inputs_repo, "docs: something else")
    assert _run(inputs_repo) == 0
    assert "the base already had them" in capsys.readouterr().out


def test_input_and_output_breaks_of_one_name_are_kept_apart(inputs_repo, capsys):
    # The base drops the output field "name" (marked) and lifts the input
    # limit on the parameter "name"; the branch puts the release's limit
    # back. That breaks the base's input, not the release's: nothing to mark.
    def name(**limit):
        return {
            **RELEASED_ARGS,
            "properties": {
                **RELEASED_ARGS["properties"],
                "name": param(type="string", **limit),
            },
        }

    _git(inputs_repo, "checkout", "-q", "main")
    _snapshot(inputs_repo, inputs={"t": name(maxLength=10)}, t=obj(id=INT, name=STR))
    _commit(inputs_repo, "feat(t): a short name")
    _git(inputs_repo, "tag", "v2.2.0")
    _snapshot(inputs_repo, inputs={"t": name()}, t=obj(id=INT))
    _commit(inputs_repo, "feat(t)!: drop name from the result; any length")
    _git(inputs_repo, "checkout", "-q", "-b", "other")
    _snapshot(inputs_repo, inputs={"t": name(maxLength=10)}, t=obj(id=INT))
    _commit(inputs_repo, "fix(t): a short name again")
    assert _run(inputs_repo) == 0
    out = capsys.readouterr().out
    assert "t (output): name: field removed" not in out  # not the branch's
    assert "this branch introduces 0" in out


def test_a_malformed_schema_corrections_file_stops_the_check(repo, capsys):
    (repo / ".github").mkdir()
    (repo / schema_compat.CORRECTIONS).write_text(
        "[[correction]]\ntool = 't'\n", encoding="utf-8"
    )
    assert _run(repo) == 2
    assert "schema-corrections.toml, correction 1: missing keys" in (
        capsys.readouterr().err
    )


def test_without_a_release_tag_the_check_cant_run(tmp_path, capsys):
    _git(tmp_path, "init", "-q", "-b", "main")
    _snapshot(tmp_path, t=None)
    _commit(tmp_path, "chore: first")
    assert schema_compat.main([], cwd=tmp_path) == 2
    assert "no release tag" in capsys.readouterr().err


# --- CI -----------------------------------------------------------------------


def test_ci_runs_the_check_on_pull_requests_with_the_history():
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    steps = workflow["jobs"]["lint"]["steps"]
    checkout = steps[0]
    assert checkout["with"]["fetch-depth"] == 0
    assert checkout["with"]["persist-credentials"] is False
    (step,) = [s for s in steps if "scripts/schema_compat.py" in s.get("run", "")]
    assert step["if"] == "github.event_name == 'pull_request'"
    assert "--base" in step["run"]
