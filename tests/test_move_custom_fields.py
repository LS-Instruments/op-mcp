"""A move's answer names the custom fields it hid, a type change's those it
removed (#568). Network-free.

What OpenProject 15-18 do (the live checks of #571; the recorded move,
``work_package_moved_dropping``; WorkPackages::UpdateService in the 15.5.1
and 18.0.1 source): a work package moved to a project, or changed to a
type, that doesn't use one of its custom fields keeps its ID, and the
answer leaves that field's key out, not null. A move alone hides the field:
OpenProject keeps the value, which comes back if the field is enabled
there. A type change, with a move or not, deletes the value
(reset_custom_values!). update_work_package compares the custom fields
before and after, lists each one dropped as hidden or removed, names it
from the schema of the project and type the work package had, and gives its
value before the call.
"""

import copy
from typing import Any

import pytest
from result_cases import (
    NOTHING_MOVES,
    UPDATE_READS,
    VERSIONS,
    custom_field_schema,
    load,
    run_tool,
    tools_by_name,
)

from openproject_mcp.api.errors import (
    AuthError,
    NotFound,
    ServerError,
    TransportError,
    UnreadableAnswer,
)
from openproject_mcp.mapping import work_packages as wp_mapping
from openproject_mcp.presentation import render

HIDDEN_NOTE = (
    "\n⚠️ Custom fields hidden by the move (the target project doesn't use "
    "them; OpenProject keeps each value, and it comes back if the field is "
    "enabled there):\n"
)
REMOVED_NOTE = (
    "\n⚠️ Custom fields removed by the type change (the new type doesn't use "
    "them there; OpenProject deleted these values, which only the work "
    "package's activity still shows):\n"
)


def _project_id(wp: dict[str, Any]) -> int:
    return int(wp["_links"]["project"]["href"].rsplit("/", 1)[1])


def _custom_fields(wp: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in wp.items() if key.startswith("customField")}


async def _move(old, new, fixed=UPDATE_READS):
    return await run_tool(
        tools_by_name()["update_work_package"],
        {"get_work_package": old, "update_work_package": new},
        {"work_package_id": new["id"], "project_id": _project_id(new)},
        fixed=fixed,
    )


@pytest.mark.parametrize("version", VERSIONS)
async def test_a_move_names_the_custom_field_it_hid(version):
    old = load(version, "work_package_with_custom_field")
    new = load(version, "work_package_moved_dropping")
    (key,) = [k for k, v in _custom_fields(old).items() if v is not None]
    # What the recording shows: the key left out, not null, the rest kept.
    assert key not in new and key not in new["_links"]
    assert _custom_fields(new) == {
        k: v for k, v in _custom_fields(old).items() if k != key
    }
    read = []

    def schema(bodies, href):
        read.append(href)
        return custom_field_schema(bodies, href)

    text, data = await _move(old, new, {**NOTHING_MOVES, "get_by_href": schema})

    # The same work package, in the target project.
    assert data["id"] == old["id"] == new["id"]
    assert data["project"]["id"] == _project_id(new) != _project_id(old)
    name = f"Contract field {key[11:]}"
    assert data["custom_fields_hidden"] == [
        {"key": key, "name": name, "value": "Contract value"}
    ]
    # Named from the schema of the project and type it had.
    assert read == [old["_links"]["schema"]["href"]]
    assert (HIDDEN_NOTE + f"  - **{name}** (`{key}`): Contract value\n") in text, text
    assert data["custom_fields_set"] == data["custom_fields_removed"] == []
    assert "removed by the type change" not in text


@pytest.mark.parametrize("version", VERSIONS)
async def test_a_move_that_hides_nothing_reads_no_schema(version):
    """Nothing hidden, nothing more read: the client here has no
    get_by_href."""
    old = load(version, "work_package_with_category")
    new = load(version, "work_package_moved_category")
    text, data = await _move(old, new, NOTHING_MOVES)
    assert data["custom_fields_hidden"] == data["custom_fields_removed"] == []
    assert "Custom fields hidden" not in text
    assert "Custom fields removed" not in text


@pytest.mark.parametrize(
    "error",
    [
        NotFound(404, "gone"),
        AuthError(403, "hidden"),
        ServerError(502, "Bad Gateway"),
        TransportError("Request timed out"),
        UnreadableAnswer("not JSON"),
        ValueError("Unexpected API link: x"),
    ],
    ids=lambda error: type(error).__name__,
)
async def test_a_schema_it_can_t_read_leaves_the_field_named_by_its_key(error):
    """The names are optional: a schema that can't be read, for whatever
    reason, doesn't fail an update OpenProject made."""
    old = load("18", "work_package_with_custom_field")
    new = load("18", "work_package_moved_dropping")

    def refused(bodies, href):
        raise error

    text, data = await _move(old, new, {**NOTHING_MOVES, "get_by_href": refused})
    assert data["custom_fields_hidden"] == [
        {"key": "customField1", "name": None, "value": "Contract value"}
    ]
    assert HIDDEN_NOTE + "  - **customField1**: Contract value\n" in text, text


# --- the comparison (mapping) -------------------------------------------------------

PROJECT_A = {"href": "/api/v3/projects/3", "title": "Optics"}
PROJECT_B = {"href": "/api/v3/projects/4", "title": "Coatings"}
TASK = {"href": "/api/v3/types/1", "title": "Task"}
BUG = {"href": "/api/v3/types/7", "title": "Bug"}
ADA = {"href": "/api/v3/users/5", "title": "Ada Lovelace"}


def _wp(project=PROJECT_A, type_=TASK, links=None, **fields):
    """The recorded work package of 18 with these custom fields, in this
    project and type; its embedded project and type are left out, so its
    links are read."""
    wp = load("18", "work_package_with_custom_field")
    wp = {k: v for k, v in wp.items() if not k.startswith("customField")}
    wp["_embedded"] = {
        k: v for k, v in wp["_embedded"].items() if k not in ("project", "type")
    }
    return {
        **wp,
        **fields,
        "_links": {
            **wp["_links"],
            "project": project,
            "type": type_,
            # 15-17: the project's custom fields settings page, no field
            "customFields": {"href": "/projects/optics/settings/custom_fields"},
            **(links or {}),
        },
    }


BEFORE = _wp(
    customField2="Lens",
    customField10={"raw": "Two\nlines", "format": "markdown", "html": ""},
    customField9=None,
    customField11=True,
    links={"customField3": ADA, "customField4": [ADA], "customField6": {"href": None}},
)


def test_every_kind_of_value_hidden_is_listed_in_the_order_of_its_number():
    after = _wp(project=PROJECT_B, links={"customFields": {"href": "/x"}})
    assert wp_mapping.dropped_custom_fields(BEFORE, after, set()) == [
        "customField2",
        "customField3",
        "customField4",
        "customField10",
        "customField11",
    ]
    updated = wp_mapping.updated_work_package(
        BEFORE,
        after,
        {"project_id": 4},
        {"project_id"},
        rescheduled=None,
        custom_field_names={"customField2": "Lens type", "customField10": "Notes"},
    )
    assert [f.model_dump() for f in updated.custom_fields_hidden] == [
        {"key": "customField2", "name": "Lens type", "value": "Lens"},
        {"key": "customField3", "name": None, "value": "Ada Lovelace (ID: 5)"},
        {"key": "customField4", "name": None, "value": "Ada Lovelace (ID: 5)"},
        {"key": "customField10", "name": "Notes", "value": "Two\nlines"},
        {"key": "customField11", "name": None, "value": "Yes"},
    ]
    assert updated.custom_fields_removed == []
    assert render(updated).endswith(
        HIDDEN_NOTE + "  - **Lens type** (`customField2`): Lens\n"
        "  - **customField3**: Ada Lovelace (ID: 5)\n"
        "  - **customField4**: Ada Lovelace (ID: 5)\n"
        "  - **Notes** (`customField10`): Two lines\n"
        "  - **customField11**: Yes\n"
    )


def _updated(after, requested, names=None):
    return wp_mapping.updated_work_package(
        copy.deepcopy(BEFORE),
        after,
        dict.fromkeys(requested, 4),
        set(requested),
        rescheduled=None,
        custom_field_names=names,
    )


def test_a_type_change_removes_the_fields_the_new_type_doesn_t_use():
    """OpenProject deletes the values: the answer says removed, never that
    they are kept or come back."""
    after = _wp(type_=BUG, customField2="Lens")
    updated = _updated(after, ["type_id"], {"customField10": "Notes"})
    assert updated.custom_fields_hidden == []
    assert [f.model_dump() for f in updated.custom_fields_removed] == [
        {"key": "customField3", "name": None, "value": "Ada Lovelace (ID: 5)"},
        {"key": "customField4", "name": None, "value": "Ada Lovelace (ID: 5)"},
        {"key": "customField10", "name": "Notes", "value": "Two\nlines"},
        {"key": "customField11", "name": None, "value": "Yes"},
    ]
    text = render(updated)
    assert text.endswith(
        REMOVED_NOTE + "  - **customField3**: Ada Lovelace (ID: 5)\n"
        "  - **customField4**: Ada Lovelace (ID: 5)\n"
        "  - **Notes** (`customField10`): Two lines\n"
        "  - **customField11**: Yes\n"
    )
    assert "hidden" not in text.split("**Lock Version**")[-1]
    assert "comes back" not in text and "keeps" not in text


def test_a_move_with_a_type_change_removes_too():
    """With the type changed, OpenProject resets the custom values whether or
    not the project changed as well."""
    after = _wp(project=PROJECT_B, type_=BUG)
    updated = _updated(after, ["project_id", "type_id"])
    assert updated.custom_fields_hidden == []
    assert [f.key for f in updated.custom_fields_removed] == [
        "customField2",
        "customField3",
        "customField4",
        "customField10",
        "customField11",
    ]
    assert REMOVED_NOTE in render(updated)


def test_a_type_change_openproject_made_itself_removes_too():
    """The type compared, not the call's arguments: a type changed without
    type_id (a status change, say) counts the same."""
    after = _wp(type_=BUG)
    updated = _updated(after, ["status_id"])
    assert updated.custom_fields_hidden == []
    assert len(updated.custom_fields_removed) == 5


def test_a_field_kept_or_set_by_the_call_isn_t_hidden():
    after = _wp(project=PROJECT_B, customField2=None, customField10="Kept")
    hidden = wp_mapping.dropped_custom_fields(
        BEFORE, after, {"project_id", "customField3", "customField4"}
    )
    assert hidden == ["customField11"]


def test_without_a_move_or_a_type_change_nothing_is_hidden():
    """A field missing from the answer of an update that changed neither the
    project nor the type isn't one OpenProject hid or removed."""
    assert wp_mapping.dropped_custom_fields(BEFORE, _wp(), {"subject"}) == []
    updated = _updated(_wp(), ["subject"])
    assert updated.custom_fields_hidden == updated.custom_fields_removed == []


def test_a_name_comes_from_the_schema_where_it_has_one():
    schema = {
        "_type": "Schema",
        "customField2": {"type": "String", "name": "Lens type"},
        "customField3": {"type": "User"},
        "customField4": {"type": "[]User", "name": ""},
    }
    names = wp_mapping.custom_field_names(
        schema, ["customField2", "customField3", "customField4", "customField9"]
    )
    assert names == {"customField2": "Lens type"}


def test_a_name_that_reads_as_list_syntax_is_quoted():
    after = _wp(project=PROJECT_B)
    updated = wp_mapping.updated_work_package(
        copy.deepcopy(BEFORE),
        after,
        {"project_id": 4},
        {"project_id"},
        rescheduled=None,
        custom_field_names={"customField2": "Lens **type**"},
    )
    assert '  - **"Lens **type**"** (`customField2`): Lens\n' in render(updated)
