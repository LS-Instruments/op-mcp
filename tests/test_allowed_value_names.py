"""get_work_package_allowed_values names every kind of allowed value (#356).

Network-free. The forms and the collections they link are the responses
recorded on OpenProject 15-18 (tests/contract/fixtures, #360). The recordings
have no list, hierarchy, user or budget field (the scratch project has none),
so those fields are built in the shape OpenProject's representers give them at
v15.5.1, v16.6.10, v17.9.10 and v18.0.1, and added to the recorded form:
``CustomFieldInjector`` (lib/api/v3/utilities/custom_field_injector.rb),
``CustomOptionRepresenter``, ``HierarchyItemRepresenter``,
``PrincipalRepresenter`` and the budgets module's ``BudgetRepresenter``.
"""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from openproject_mcp.tools.work_packages import ALLOWED_VALUES_LIMIT

FIXTURES = Path(__file__).parent / "contract" / "fixtures"
MAJORS = ("15", "16", "17", "18")

# The collections the recorded edit forms link, by the end of their path.
LINKED = {
    "available_relation_candidates": "allowed_parents",
    "available_assignees": "allowed_assignees",
    "available_projects": "allowed_projects",
}


def _recorded(major: str, name: str) -> Any:
    return json.loads((FIXTURES / major / f"{name}.json").read_text(encoding="utf-8"))[
        "body"
    ]


def _collection(elements: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "_type": "Collection",
        "total": len(elements),
        "count": len(elements),
        "_embedded": {"elements": elements},
    }


class _Client:
    """Answers with the recordings of one major, plus the given collections."""

    def __init__(self, major: str, form: dict[str, Any], collections=None):
        self.major = major
        self.form = form
        self.collections = collections or {}

    async def get_work_package(self, wp_id):
        return _recorded(self.major, "work_package")

    async def get_work_package_form(self, wp_id, changes, current=None):
        return self.form

    async def get_by_href(self, href):
        path = href.split("?")[0]
        for suffix, name in LINKED.items():
            if path.endswith(suffix):
                return _recorded(self.major, name)
        return self.collections[path]


async def _allowed(tool_text, client: _Client, fields: list[str]) -> dict[str, str]:
    """The "Allowed ..." line printed under each requested field."""
    text = await tool_text(
        "get_work_package_allowed_values", client, work_package_id=1, fields=fields
    )
    lines = text.splitlines()
    allowed = {}
    for i, line in enumerate(lines):
        if line.startswith("**") and "(`" in line:
            field = line.split("(`", 1)[1].split("`)", 1)[0]
            allowed[field] = lines[i + 1]
    return allowed


def _line(pairs: list[tuple[Any, str]], total: int | None = None) -> str:
    """The "Allowed" line of these (ID, name) pairs: each "name (ID: n)",
    "Unknown" for no name (#277 area 7)."""
    count = (
        str(len(pairs)) if total in (None, len(pairs)) else f"{len(pairs)} of {total}"
    )
    return f"  Allowed ({count}): " + ", ".join(f"{n} (ID: {i})" for i, n in pairs)


@pytest.mark.parametrize("major", MAJORS)
async def test_parent_candidates_are_named_by_their_subject(tool_text, major):
    form = _recorded(major, "work_package_form")
    candidates = _recorded(major, "allowed_parents")
    elements = candidates["_embedded"]["elements"]

    allowed = await _allowed(tool_text, _Client(major, form), ["parent"])

    assert allowed["parent"] == _line(
        [(e["id"], e["subject"]) for e in elements], candidates["total"]
    )
    assert "Unknown (ID: " not in allowed["parent"]


def _option(option_id: int, value: str) -> dict[str, Any]:
    # CustomOptionRepresenter: self link titled by the option, id and value.
    return {
        "_type": "CustomOption",
        "id": option_id,
        "value": value,
        "_links": {
            "self": {"href": f"/api/v3/custom_options/{option_id}", "title": value}
        },
    }


@pytest.mark.parametrize("major", MAJORS)
@pytest.mark.parametrize("multi", [False, True])
async def test_list_custom_field_options_are_named_by_their_value(
    tool_text, major, multi
):
    form = copy.deepcopy(_recorded(major, "work_package_form"))
    options = [_option(11, "Low"), _option(12, "High")]
    # inject_list_schema: schema_with_allowed_collection, so a form embeds the
    # options and links them, titled by CustomOption#to_s (the value).
    form["_embedded"]["schema"]["customField7"] = {
        "type": "[]CustomOption" if multi else "CustomOption",
        "name": "Severity",
        "required": False,
        "hasDefault": False,
        "writable": True,
        "location": "_links",
        "_embedded": {"allowedValues": options},
        "_links": {
            "allowedValues": [
                {"href": o["_links"]["self"]["href"], "title": o["value"]}
                for o in options
            ]
        },
    }

    allowed = await _allowed(tool_text, _Client(major, form), ["customField7"])

    assert allowed["customField7"] == _line([(11, "Low"), (12, "High")])


async def test_linked_options_are_named_by_their_title(tool_text):
    # Defensive: OpenProject 15-18 never link options without embedding them
    # (a form embeds them and, when the field is writable, links them too; a
    # schema outside a form has neither), but a bare link list is still named
    # by each link's title.
    form = copy.deepcopy(_recorded("17", "work_package_form"))
    form["_embedded"]["schema"]["customField7"] = {
        "type": "CustomOption",
        "name": "Severity",
        "writable": True,
        "_links": {
            "allowedValues": [{"href": "/api/v3/custom_options/11", "title": "Low"}]
        },
    }

    allowed = await _allowed(tool_text, _Client("17", form), ["customField7"])

    assert allowed["customField7"] == _line([(11, "Low")])


@pytest.mark.parametrize("major", MAJORS)
async def test_hierarchy_items_are_named_by_their_path(tool_text, major):
    form = copy.deepcopy(_recorded(major, "work_package_form"))
    # inject_hierarchy_schema (and weighted item lists from 16): an allowed
    # link to the custom field's items. Without a parent or depth the list
    # starts with the hierarchy root, which has no label and a null depth
    # (-1 rendered as null): no value a work package can have, so it is left
    # out. Every other item has a label, which another branch can hold too,
    # and top-level items have depth 0; the list is depth first.
    form["_embedded"]["schema"]["customField9"] = {
        "type": "CustomField::Hierarchy::Item",
        "name": "Component",
        "writable": True,
        "_links": {"allowedValues": {"href": "/api/v3/custom_fields/9/items"}},
    }
    items = _collection(
        [
            {"_type": "HierarchyItem", "id": item_id, "label": label, "depth": depth}
            for item_id, label, depth in (
                (20, None, None),
                (21, "Optics", 0),
                (22, "Lens", 1),
                (23, "Coating", 2),
                (24, "Detector", 0),
                (25, "Lens", 1),
            )
        ]
    )
    client = _Client(major, form, {"/api/v3/custom_fields/9/items": items})

    allowed = await _allowed(tool_text, client, ["customField9"])

    assert allowed["customField9"] == _line(
        [
            (21, "Optics"),
            (22, "Optics / Lens"),
            (23, "Optics / Lens / Coating"),
            (24, "Detector"),
            (25, "Detector / Lens"),
        ]
    )


@pytest.mark.parametrize("major", MAJORS)
async def test_budgets_are_named_by_their_subject(tool_text, major):
    form = copy.deepcopy(_recorded(major, "work_package_form"))
    # The work package schema's schema_with_allowed_collection :budget
    # (lib/api/v3/work_packages/schema/work_package_schema_representer.rb),
    # embedding the budgets module's BudgetRepresenter (id, subject) and, as
    # the field is writable, linking each budget titled by its subject.
    form["_embedded"]["schema"]["budget"] = {
        "type": "Budget",
        "name": "Budget",
        "writable": True,
        "_embedded": {
            "allowedValues": [
                {
                    "_type": "Budget",
                    "id": 3,
                    "subject": "Materials",
                    "_links": {
                        "self": {"href": "/api/v3/budgets/3", "title": "Materials"}
                    },
                }
            ]
        },
        "_links": {
            "allowedValues": [{"href": "/api/v3/budgets/3", "title": "Materials"}]
        },
    }

    allowed = await _allowed(tool_text, _Client(major, form), ["budget"])

    assert allowed["budget"] == _line([(3, "Materials")])


@pytest.mark.parametrize("major", MAJORS)
async def test_user_custom_field_principals_are_named(tool_text, major):
    form = copy.deepcopy(_recorded(major, "work_package_form"))
    # inject_user_schema: an allowed link to /principals, whose users, groups
    # and placeholder users all carry PrincipalRepresenter's name.
    form["_embedded"]["schema"]["customField10"] = {
        "type": "User",
        "name": "Reviewer",
        "writable": True,
        "_links": {"allowedValues": {"href": "/api/v3/principals?pageSize=-1"}},
    }
    principals = _collection(
        [
            {"_type": kind, "id": i, "name": name}
            for i, kind, name in (
                (5, "User", "Ada Lovelace"),
                (6, "Group", "Optics team"),
                (7, "PlaceholderUser", "New hire"),
            )
        ]
    )
    client = _Client(major, form, {"/api/v3/principals": principals})

    allowed = await _allowed(tool_text, client, ["customField10"])

    assert allowed["customField10"] == _line(
        [(5, "Ada Lovelace"), (6, "Optics team"), (7, "New hire")]
    )


@pytest.mark.parametrize("major", MAJORS)
async def test_recorded_named_kinds_keep_their_name(tool_text, major):
    """Statuses, types, priorities, versions, users and projects: ``name``."""
    form = _recorded(major, "work_package_form")
    schema = form["_embedded"]["schema"]
    version = "version" if "version" in schema else "targetVersions"
    fields = ["status", "type", "priority", version, "assignee", "project"]

    allowed = await _allowed(tool_text, _Client(major, form), fields)

    for field in fields:
        embedded = (schema[field].get("_embedded") or {}).get("allowedValues")
        if embedded is not None:
            elements, total = embedded, None
        else:
            href = schema[field]["_links"]["allowedValues"]["href"].split("?")[0]
            name = next(n for s, n in LINKED.items() if href.endswith(s))
            collection = _recorded(major, name)
            elements = collection["_embedded"]["elements"]
            total = collection["total"]
        assert elements, field
        assert allowed[field] == _line(
            [(e["id"], e["name"]) for e in elements[:ALLOWED_VALUES_LIMIT]], total
        ), field
