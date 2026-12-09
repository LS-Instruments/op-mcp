"""The work-package reference lists, activities and allowed values as result
models (#277, area 7): list_types, list_statuses, list_priorities,
list_work_package_activities and get_work_package_allowed_values.
Network-free.

- Byte-identity: each tool's text is the one it wrote before it returned a
  result model (utils/formatting.py's builders, which the area's parity text
  pull request moves these tests off: ADR 0006, Q8), for the answer shapes
  the unit tests use: names with line breaks, every flag, activities with
  long, internal and empty comments, changes past the third, plain-string
  changes, users named by their link, looked up, hidden or not linked;
  forms with every kind of value, allowed values embedded, linked, read from
  a collection or plain, a cut list, read-only fields, unknown fields,
  validation errors and proposed changes.
- The structured content: what each tool publishes, the hidden echo of the
  proposed changes, and the strict reads (#277, Q6 (a)).
"""

import copy

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal

from openproject_mcp.tools import work_packages as wp
from openproject_mcp.utils import formatting

BROKEN = "Line\nbreak\r\nname"


def _collection(elements):
    return {
        "_type": "Collection",
        "total": len(elements),
        "count": len(elements),
        "_embedded": {"elements": copy.deepcopy(elements)},
    }


class _Client:
    """Answers with the given bodies; the users by ID for the activities."""

    def __init__(self, **bodies):
        self.bodies = bodies
        self.hrefs = []

    async def get_types(self, project_id=None, scope="projects"):
        return copy.deepcopy(self.bodies["types"])

    async def get_statuses(self):
        return copy.deepcopy(self.bodies["statuses"])

    async def get_priorities(self):
        return copy.deepcopy(self.bodies["priorities"])

    async def get_work_package_activities(self, wp_id):
        return copy.deepcopy(self.bodies["activities"])

    async def get_user(self, user_id):
        users = self.bodies.get("users", {})
        if user_id not in users:
            from openproject_mcp.api.errors import OpenProjectAPIError

            raise OpenProjectAPIError(404, "The requested resource could not be found.")
        return {"_type": "User", "id": user_id, "name": users[user_id]}

    async def get_work_package(self, wp_id):
        return copy.deepcopy(self.bodies["current"])

    async def get_work_package_form(self, wp_id, changes, current=None):
        return copy.deepcopy(self.bodies["form"])

    async def get_create_form(self, project_id, changes, scope="projects"):
        return copy.deepcopy(self.bodies["form"])

    async def get_by_href(self, href):
        self.hrefs.append(href)
        return copy.deepcopy(self.bodies["linked"])


# --- types, statuses, priorities ---------------------------------------------------

TYPES = [
    *hal.TYPES,
    {"id": 3, "name": BROKEN, "isDefault": False, "isMilestone": False},
    {"id": 4, "name": "Gate", "isDefault": True, "isMilestone": True},
]
STATUSES = [
    *hal.STATUSES,
    {"id": 14, "name": BROKEN, "position": 14, "isDefault": False, "isClosed": True},
]
PRIORITIES = [
    *hal.PRIORITIES,
    {"id": 9, "name": BROKEN, "position": 3, "isDefault": False, "isActive": False},
]


@pytest.mark.parametrize(
    ("tool", "key", "elements", "before"),
    [
        ("list_types", "types", TYPES, formatting.format_type_list),
        ("list_statuses", "statuses", STATUSES, formatting.format_status_list),
        ("list_priorities", "priorities", PRIORITIES, formatting.format_priority_list),
        ("list_types", "types", [], formatting.format_type_list),
        ("list_statuses", "statuses", [], formatting.format_status_list),
        ("list_priorities", "priorities", [], formatting.format_priority_list),
    ],
    ids=["types", "statuses", "priorities", "no type", "no status", "no priority"],
)
async def test_a_reference_list_writes_the_text_it_wrote(
    tool, key, elements, before, tool_text
):
    text = await tool_text(tool, _Client(**{key: _collection(elements)}))
    assert text == before(elements)


async def test_the_reference_lists_publish_each_item(call_tool):
    client = _Client(
        types=_collection(TYPES),
        statuses=_collection(STATUSES),
        priorities=_collection(PRIORITIES),
    )
    types = (await call_tool("list_types", {}, client)).structured_content
    assert types["items"][-1] == {
        "id": 4,
        "name": "Gate",
        "is_default": True,
        "is_milestone": True,
    }
    assert types["items"][2]["name"] == BROKEN  # as sent; the text joins it
    statuses = (await call_tool("list_statuses", {}, client)).structured_content
    assert statuses["items"][-1] == {
        "id": 14,
        "name": BROKEN,
        "position": 14,
        "is_default": False,
        "is_closed": True,
    }
    priorities = (await call_tool("list_priorities", {}, client)).structured_content
    assert priorities["items"][-1] == {
        "id": 9,
        "name": BROKEN,
        "position": 3,
        "is_default": False,
        "is_active": False,
    }
    for data, count in ((types, 4), (statuses, 4), (priorities, 3)):
        assert data["page"] == {
            "offset": 0,
            "count": count,
            "total": count,
            "total_exact": True,
            "next_offset": None,
            "truncated": False,
        }
        assert data["notices"] == []


@pytest.mark.parametrize(
    ("tool", "key", "element"),
    [
        ("list_types", "types", {"id": 1, "name": "Task", "isDefault": True}),
        ("list_statuses", "statuses", {"id": 1, "name": "New", "isClosed": False}),
        ("list_priorities", "priorities", {"id": 7, "name": "Low", "isActive": True}),
    ],
    ids=["types", "statuses", "priorities"],
)
async def test_a_reference_list_reads_its_items_strictly(tool, key, element, tool_text):
    """OpenProject 15-18 send every type's, status's and priority's flags
    (and a status's and priority's position): an answer without them is an
    Internal error (#277, Q6 (a)), where 1.x left the line out."""
    with pytest.raises(ToolError, match=r"^Internal error: "):
        await tool_text(tool, _Client(**{key: _collection([element])}))


# --- activities -----------------------------------------------------------------------


def _activity(activity_id, **fields):
    activity = {
        "_type": "Activity::Comment",
        "id": activity_id,
        "comment": {"format": "markdown", "raw": f"note {activity_id}", "html": ""},
        "details": [],
        "internal": False,
        "createdAt": "2026-12-05T21:08:11.501Z",
        "_links": {"user": {"href": "/api/v3/users/3"}},
    }
    activity.update(fields)
    return activity


ACTIVITIES = [
    _activity(1),
    # A long comment of several lines, internal, by a user the key can't see.
    _activity(
        2,
        comment={"format": "markdown", "raw": "Long\nnote " * 40},
        internal=True,
        _links={"user": {"href": "/api/v3/users/5"}},
    ),
    # Changes alone, past the third, one empty and one a plain string, by a
    # user named by the link's title.
    _activity(
        3,
        _type="Activity",
        comment={"format": "markdown", "raw": ""},
        details=[
            {"format": "custom", "raw": "Status changed from New to\nIn progress"},
            "Subject changed",
            {"format": "custom", "raw": ""},
            {"format": "custom", "raw": "Priority set to High"},
            {"format": "custom", "raw": "Assignee set to Ada"},
        ],
        _links={"user": {"href": "/api/v3/users/4", "title": BROKEN}},
    ),
    # No user link, and no comment at all.
    {
        "_type": "Activity",
        "id": 4,
        "details": [{"format": "custom", "raw": "Due date set to 2026-12-24"}],
        "createdAt": "2026-12-06T08:00:00.000Z",
        "_links": {},
    },
]


@pytest.mark.parametrize("activities", [ACTIVITIES, []], ids=["activities", "none"])
async def test_the_activities_write_the_text_they_wrote(activities, tool_text):
    client = _Client(activities=_collection(activities), users={3: "Ada Lovelace"})
    text = await tool_text("list_work_package_activities", client, work_package_id=42)
    names = {3: "Ada Lovelace"} if activities else {}
    assert text == formatting.format_activities(activities, 42, names)


async def test_the_activities_publish_each_one(call_tool):
    client = _Client(activities=_collection(ACTIVITIES), users={3: "Ada Lovelace"})
    data = (
        await call_tool("list_work_package_activities", {"work_package_id": 42}, client)
    ).structured_content
    assert data["work_package_id"] == 42
    first, hidden, changes, anonymous = data["items"]
    assert first == {
        "id": 1,
        "kind": "Activity::Comment",
        "user": {"id": 3, "name": "Ada Lovelace"},
        "created_at": "2026-12-05T21:08:11.501000Z",
        "comment": "note 1",
        "internal": False,
        "details": [],
    }
    # The whole comment, as raw Markdown; a user the key can't see by ID.
    assert hidden["comment"] == "Long\nnote " * 40
    assert hidden["internal"] is True
    assert hidden["user"] == {"id": 5, "name": None}
    # Every change, as OpenProject words it.
    assert changes["comment"] is None
    assert changes["details"] == [
        "Status changed from New to\nIn progress",
        "Subject changed",
        "",
        "Priority set to High",
        "Assignee set to Ada",
    ]
    assert changes["user"] == {"id": 4, "name": BROKEN}
    assert anonymous["user"] is None and anonymous["internal"] is False


async def test_a_retracted_change_keeps_openprojects_note(call_tool):
    """OpenProject 15-18 send a journal whose changes were undone as
    Activity::Comment, with no details and their own italic note as the
    comment (activity_property_formatters.rb, journal_note): op-mcp passes it
    on as sent, and the descriptions say whose words it is."""
    retracted = _activity(
        9,
        comment={"format": "markdown", "raw": "_The changes were retracted._"},
    )
    client = _Client(activities=_collection([retracted]), users={3: "Ada Lovelace"})
    data = (
        await call_tool("list_work_package_activities", {"work_package_id": 42}, client)
    ).structured_content
    (item,) = data["items"]
    assert (item["kind"], item["comment"], item["details"]) == (
        "Activity::Comment",
        "_The changes were retracted._",
        [],
    )


async def test_an_activity_is_read_strictly(tool_text):
    """OpenProject 15-18 send every activity's kind and time: an answer
    without them is an Internal error (#277, Q6 (a))."""
    activity = _activity(1)
    del activity["createdAt"]
    client = _Client(activities=_collection([activity]), users={3: "Ada"})
    with pytest.raises(ToolError, match=r"^Internal error: "):
        await tool_text("list_work_package_activities", client, work_package_id=42)


# --- allowed values -------------------------------------------------------------------

CURRENT = {
    "id": 5253,
    "lockVersion": 4,
    "subject": "Calibrate",
    "description": {"format": "markdown", "raw": "Line one\nline two", "html": ""},
    "startDate": "2026-11-02",
    "estimatedTime": "P1DT6H",
    "duration": "P3D",
    "percentageDone": 50,
    "scheduleManually": True,
    "customField3": 1.5,
    "_links": {
        "type": {"href": "/api/v3/types/7", "title": "Bug"},
        "status": {"href": "/api/v3/statuses/3", "title": "In development"},
        "priority": {"href": "/api/v3/priorities/8", "title": "Normal"},
        "assignee": {"href": "/api/v3/users/5", "title": BROKEN},
        "version": {"href": None},
        "targetVersions": [
            {"href": "/api/v3/versions/2", "title": "Sprint 2"},
            {"href": "/api/v3/versions/3"},
        ],
    },
}


def _field(name, kind, **fields):
    return {"type": kind, "name": name, "writable": True, **fields}


FORM = {
    "_type": "Form",
    "_embedded": {
        "payload": {
            "lockVersion": 4,
            "subject": "Calibrate",
            "description": {"format": "markdown", "raw": "x" * 250, "html": ""},
            "startDate": "2026-11-09",
            "estimatedTime": "P1DT6H",
            "duration": "P3D",
            "percentageDone": 50,
            "scheduleManually": False,
            "customField3": 1.5,
            "_links": {
                "type": {"href": "/api/v3/types/1", "title": "Task"},
                "status": {"href": "/api/v3/statuses/1", "title": "New"},
                "priority": {"href": "/api/v3/priorities/8", "title": "Normal"},
                "assignee": {"href": "/api/v3/users/5", "title": BROKEN},
                "targetVersions": [
                    {"href": "/api/v3/versions/3"},
                    {"href": "/api/v3/versions/2", "title": "Sprint 2"},
                ],
            },
        },
        "schema": {
            "_type": "Schema",
            "_links": {},
            "status": _field(
                "Status",
                "Status",
                _links={
                    "allowedValues": [
                        {"href": "/api/v3/statuses/1", "title": "New"},
                        {"href": "/api/v3/statuses/2", "title": BROKEN},
                    ]
                },
            ),
            "type": _field(
                "Type",
                "Type",
                _embedded={
                    "allowedValues": [
                        {"_type": "Type", "id": 1, "name": "Task"},
                        {"_type": "Type", "id": 7, "name": "Bug"},
                    ]
                },
            ),
            "priority": _field("Priority", "Priority"),
            "assignee": _field(
                "Assignee",
                "User",
                _links={
                    "allowedValues": {"href": "/api/v3/projects/98/available_assignees"}
                },
            ),
            "targetVersions": _field(
                "Target versions",
                "[]Version",
                _links={"allowedValues": []},
            ),
            "subject": _field("Subject", "String"),
            "description": _field("Description", "Formattable"),
            "startDate": _field("Start date", "Date"),
            "estimatedTime": _field("Work", "Duration"),
            "duration": _field("Duration", "Duration"),
            "percentageDone": _field("% Complete", "Integer", writable=False),
            "scheduleManually": _field(
                "Manual scheduling", "Boolean", allowedValues=[True, False]
            ),
            "customField3": _field("Unit cost", "Float"),
            "customField7": _field(
                "Severity",
                "CustomOption",
                _embedded={
                    "allowedValues": [
                        {"_type": "CustomOption", "id": 11, "value": "Low"},
                        {"_type": "CustomOption", "id": 12},
                    ]
                },
            ),
        },
        "validationErrors": {
            "status": {
                "_type": "Error",
                "message": "Status is invalid because no valid transition exists.",
                "_embedded": {"details": {"attribute": "status"}},
            },
            "base": {
                "_type": "Error",
                "message": "Multiple field constraints have been violated.",
                "_embedded": {
                    "errors": [
                        {"message": "Type is invalid."},
                        {"message": "Start date is invalid.", "_embedded": {}},
                    ]
                },
            },
        },
    },
}

LINKED = {
    "total": 75,
    "_embedded": {"elements": [{"id": n, "name": f"User {n}"} for n in range(1, 61)]},
}
EVERY_FIELD = [
    "status",
    "type",
    "priority",
    "assignee",
    "version",
    "subject",
    "description",
    "startDate",
    "estimatedTime",
    "duration",
    "percentageDone",
    "scheduleManually",
    "customField3",
    "customField7",
    "bogus",
    " ",
]


def _form_client(form=FORM):
    return _Client(current=CURRENT, form=form, linked=LINKED)


def _old(form, arguments):
    """What get_work_package_allowed_values wrote before it returned a result
    model, for these arguments."""
    schema = form["_embedded"]["schema"]
    fields = arguments.get("fields")
    requested = (
        [f.strip() for f in fields if f.strip()]
        if fields
        else wp.DEFAULT_ALLOWED_VALUE_FIELDS
    )
    linked = {
        formatting.allowed_field(f, schema): copy.deepcopy(LINKED)
        for f in requested
        if isinstance(schema.get(formatting.allowed_field(f, schema)), dict)
        and wp._linked_href(schema[formatting.allowed_field(f, schema)])
    }
    work_package_id = arguments.get("work_package_id")
    changes = {
        name: arguments[name]
        for name in ("type_id", "status_id")
        if arguments.get(name) is not None
    }
    if work_package_id is not None and arguments.get("project_id") is not None:
        changes["project_id"] = arguments["project_id"]
    return formatting.format_allowed_values(
        form=form,
        current=CURRENT if work_package_id is not None else None,
        requested=requested,
        linked=linked,
        work_package_id=work_package_id,
        project_id=arguments.get("project_id"),
        changes=changes,
    )


WITHOUT_ERRORS = copy.deepcopy(FORM)
del WITHOUT_ERRORS["_embedded"]["validationErrors"]


@pytest.mark.parametrize(
    ("form", "arguments"),
    [
        (FORM, {"work_package_id": 5253}),
        (FORM, {"work_package_id": 5253, "fields": EVERY_FIELD}),
        (
            FORM,
            {
                "work_package_id": 5253,
                "type_id": 1,
                "status_id": 1,
                "project_id": 12,
                "fields": EVERY_FIELD,
            },
        ),
        (WITHOUT_ERRORS, {"work_package_id": 5253, "status_id": 1}),
        (WITHOUT_ERRORS, {"work_package_id": 5253}),
        (FORM, {"project_id": 98, "type_id": 1, "fields": EVERY_FIELD}),
        (WITHOUT_ERRORS, {"project_id": 98}),
        ({"_embedded": {"payload": {}, "schema": {}}}, {"project_id": 98}),
    ],
    ids=[
        "default fields",
        "every field",
        "proposed changes",
        "status, accepted",
        "nothing proposed",
        "new",
        "new, accepted",
        "empty form",
    ],
)
async def test_the_allowed_values_write_the_text_they_wrote(form, arguments, tool_text):
    text = await tool_text(
        "get_work_package_allowed_values", _form_client(form), **arguments
    )
    assert text == _old(form, arguments)


async def test_the_allowed_values_publish_each_field(call_tool):
    client = _form_client()
    result = await call_tool(
        "get_work_package_allowed_values",
        {
            "work_package_id": 5253,
            "type_id": 1,
            "status_id": 1,
            "project_id": 12,
            "fields": EVERY_FIELD,
        },
        client,
    )
    data = result.structured_content
    # The proposed changes are echoed from hidden values (#277, Q1 (a)).
    assert set(data) == {
        "work_package_id",
        "project_id",
        "fields",
        "validation_errors",
        "notices",
    }
    assert (data["work_package_id"], data["project_id"]) == (5253, None)
    fields = {field["field"]: field for field in data["fields"]}
    assert list(fields) == [
        "status",
        "type",
        "priority",
        "assignee",
        "targetVersions",
        "subject",
        "description",
        "startDate",
        "estimatedTime",
        "duration",
        "percentageDone",
        "scheduleManually",
        "customField3",
        "customField7",
    ]
    status = fields["status"]
    assert status["current"] == {"id": 3, "name": "In development"}
    assert status["proposed"] == {"id": 1, "name": "New"}
    assert status["changed"] is True
    assert status["allowed_values"] == [
        {"id": 1, "name": "New"},
        {"id": 2, "name": BROKEN},
    ]
    assert status["allowed_total"] == 2
    # A link the changes leave as it is: the same as current.
    assert fields["priority"]["changed"] is False
    assert fields["priority"]["proposed"] == fields["priority"]["current"]
    assert fields["priority"]["allowed_total"] is None  # any value
    assert fields["priority"]["allowed_values"] == []
    # A collection cut at the limit, with its total.
    assignee = fields["assignee"]
    assert len(assignee["allowed_values"]) == wp.ALLOWED_VALUES_LIMIT
    assert assignee["allowed_total"] == 75
    assert client.hrefs == ["/api/v3/projects/98/available_assignees?pageSize=50"]
    # A list of links, in any order the same versions: no change.
    versions = fields["targetVersions"]
    assert versions["current"] == [
        {"id": 2, "name": "Sprint 2"},
        {"id": 3, "name": None},
    ]
    assert versions["changed"] is False
    assert versions["allowed_values"] == [] and versions["allowed_total"] == 0
    # Text whole and raw; a date as a date; durations as OpenProject sends
    # them (ADR 0005, Q10 (a)); numbers and booleans as sent.
    assert fields["description"]["current"] == "Line one\nline two"
    assert fields["description"]["proposed"] == "x" * 250
    assert fields["startDate"]["proposed"] == "2026-11-09"
    assert fields["estimatedTime"]["current"] == "P1DT6H"
    assert fields["duration"]["current"] == "P3D"
    assert fields["percentageDone"]["current"] == 50
    assert fields["percentageDone"]["writable"] is False
    assert fields["scheduleManually"]["current"] is True
    assert fields["scheduleManually"]["proposed"] is False
    assert fields["scheduleManually"]["allowed_values"] == [True, False]
    assert fields["customField3"]["current"] == 1.5
    assert fields["customField7"]["allowed_values"] == [
        {"id": 11, "name": "Low"},
        {"id": 12, "name": None},
    ]
    assert data["validation_errors"] == [
        {
            "field": "status",
            "attribute": "status",
            "message": "Status is invalid because no valid transition exists.",
        },
        {"field": "base", "attribute": None, "message": "Type is invalid."},
        {"field": "base", "attribute": None, "message": "Start date is invalid."},
    ]
    assert data["notices"] == [
        {
            "code": "unknown_field",
            "field": "fields",
            "message": "Unknown field(s): bogus. Available: assignee, customField3, "
            "customField7, description, duration, estimatedTime, percentageDone, "
            "priority, scheduleManually, startDate, status, subject, "
            "targetVersions, type",
        }
    ]


async def test_a_new_work_package_publishes_its_project(call_tool):
    data = (
        await call_tool(
            "get_work_package_allowed_values",
            {"project_id": 98, "type_id": 1, "fields": ["status", "subject"]},
            _form_client(),
        )
    ).structured_content
    assert (data["work_package_id"], data["project_id"]) == (None, 98)
    status, subject = data["fields"]
    assert status["current"] is None and status["changed"] is False
    assert status["proposed"] == {"id": 1, "name": "New"}
    assert subject["proposed"] == "Calibrate"
    # A new work package's missing subject is left out, as the text leaves it.
    assert [error["field"] for error in data["validation_errors"]] == [
        "status",
        "base",
        "base",
    ]


@pytest.mark.parametrize("key", ["name", "writable"])
async def test_a_form_field_is_read_strictly(key, tool_text):
    """OpenProject 15-18 send every form field's name and whether it is
    writable: a form without them is an Internal error (#277, Q6 (a))."""
    form = copy.deepcopy(FORM)
    del form["_embedded"]["schema"]["status"][key]
    with pytest.raises(ToolError, match=r"^Internal error: "):
        await tool_text(
            "get_work_package_allowed_values",
            _form_client(form),
            work_package_id=5253,
            fields="status",
        )


UNDISCLOSED_LINK = {
    "href": "urn:openproject-org:api:v3:undisclosed",
    "title": "Undisclosed - The selected version is invisible because of lacking "
    "permissions.",
}
# Links that name no resource by ID: costsByType's (a collection, on
# OpenProject 15-16) and the undisclosed URN's, alone and in a list; and the
# schema's own _links, which is no field.
LINKS_CURRENT = {
    "id": 5253,
    "_links": {
        "costsByType": {"href": "/api/v3/work_packages/5253/summarized_costs_by_type"},
        "version": UNDISCLOSED_LINK,
        "targetVersions": [
            UNDISCLOSED_LINK,
            {"href": "/api/v3/versions/2", "title": "Sprint 2"},
        ],
    },
}
LINKS_FORM = {
    "_type": "Form",
    "_embedded": {
        "payload": {
            "_links": {
                "version": {"href": "/api/v3/versions/4", "title": "Sprint 4"},
                "targetVersions": [UNDISCLOSED_LINK],
            }
        },
        "schema": {
            "_type": "Schema",
            "_links": {"baseSchema": {"href": "/api/v3/work_packages/schemas/3-1"}},
            "costsByType": _field("Spent units", "Collection", writable=False),
            "version": _field("Version", "Version"),
            "targetVersions": _field("Target versions", "[]Version"),
        },
    },
}
LINK_FIELDS = ["costsByType", "version", "targetVersions", "_links"]


async def test_links_without_an_id_write_the_text_they_wrote(tool_text):
    """A link whose href ends in no ID prints its last segment, as 1.x did
    (ADR 0002, part 6), and asking for the schema's own _links lists it as
    1.x did instead of failing."""
    client = _Client(current=LINKS_CURRENT, form=LINKS_FORM, linked=LINKED)
    text = await tool_text(
        "get_work_package_allowed_values",
        client,
        work_package_id=5253,
        fields=LINK_FIELDS,
    )
    assert "? (ID: summarized_costs_by_type) (read-only)" in text
    assert text == formatting.format_allowed_values(
        form=LINKS_FORM,
        current=LINKS_CURRENT,
        requested=LINK_FIELDS,
        linked={},
        work_package_id=5253,
        project_id=None,
        changes={},
    )


async def test_links_without_an_id_publish_references(call_tool):
    client = _Client(current=LINKS_CURRENT, form=LINKS_FORM, linked=LINKED)
    data = (
        await call_tool(
            "get_work_package_allowed_values",
            {"work_package_id": 5253, "fields": LINK_FIELDS},
            client,
        )
    ).structured_content
    fields = {field["field"]: field for field in data["fields"]}
    hidden = {"id": None, "name": None}
    assert fields["costsByType"]["current"] == hidden
    assert fields["version"]["current"] == hidden
    assert fields["version"]["proposed"] == {"id": 4, "name": "Sprint 4"}
    assert fields["targetVersions"]["current"] == [
        hidden,
        {"id": 2, "name": "Sprint 2"},
    ]
    assert fields["targetVersions"]["proposed"] == [hidden]
    links = fields["_links"]
    assert (links["name"], links["writable"], links["current"]) == (
        "_links",
        True,
        None,
    )
    assert data["notices"] == []
    assert not {"current_link", "proposed_link"} & set(fields["version"])


async def test_a_date_field_with_another_value_is_an_internal_error(tool_text):
    form = copy.deepcopy(FORM)
    form["_embedded"]["payload"]["startDate"] = "next week"
    with pytest.raises(ToolError, match=r"^Internal error: "):
        await tool_text(
            "get_work_package_allowed_values",
            _form_client(form),
            work_package_id=5253,
            fields="startDate",
        )
