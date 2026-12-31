"""The work-package reference lists, activities and allowed values as result
models (#277, area 7): list_types, list_statuses, list_priorities,
list_work_package_activities and get_work_package_allowed_values.
Network-free.

- The text, line by line, where the parity check (tests/parity.py) can't
  guard it (ADR 0006, Q8; #277 area 7): the lines a flag adds, the headings
  and footers in the singular for one, an activity's kind, its user (named,
  unnamed, hidden or none), its whole comment and every change, and the
  report's values whole and as sent (its Allowed lines as a list prints
  them, on one line, #463), a hidden one as hidden, a link that
  names no resource as none, and the schema's own _links as an unknown
  field.
- The structured content: what each tool publishes, the proposed changes
  among it, and the strict reads (#277, Q6 (a)).
"""

import copy

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal

from openproject_mcp.tools import work_packages as wp

BROKEN = "Line\nbreak\r\nname"
# BROKEN on an Allowed line, which prints a name as a list does (#463).
JOINED = "Line break name"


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


async def test_the_reference_lists_state_each_item_and_that_they_are_whole(tool_text):
    """Each item with its ID and a line for each flag that is set, then the
    footer, which says the list is whole (#368). A type's isDefault is what
    OpenProject enables by default in new projects (#277 area 7, decision 5);
    a priority's line marks one OpenProject no longer offers, not the active
    ones."""
    client = _Client(
        types=_collection(TYPES),
        statuses=_collection(STATUSES),
        priorities=_collection(PRIORITIES),
    )
    assert await tool_text("list_types", client) == (
        "✅ **Available Work Package Types:**\n\n"
        "- **Task** (ID: 1)\n"
        "  ✓ Enabled by default in new projects\n"
        "- **Milestone** (ID: 2)\n"
        "  ✓ Milestone\n"
        "- **Line break name** (ID: 3)\n"
        "- **Gate** (ID: 4)\n"
        "  ✓ Enabled by default in new projects\n"
        "  ✓ Milestone\n"
        "\n📄 **Pagination**: Showing 1-4 of 4 work package types total: the "
        "whole list\n"
    )
    assert await tool_text("list_statuses", client) == (
        "✅ **Available Work Package Statuses:**\n\n"
        "- **New** (ID: 1)\n"
        "  Position: 1\n"
        "  ✓ Default status\n"
        "- **In progress** (ID: 7)\n"
        "  Position: 7\n"
        "- **Closed** (ID: 13)\n"
        "  Position: 13\n"
        "  ✓ Closed status\n"
        "- **Line break name** (ID: 14)\n"
        "  Position: 14\n"
        "  ✓ Closed status\n"
        "\n📄 **Pagination**: Showing 1-4 of 4 statuses total: the whole list\n"
    )
    assert await tool_text("list_priorities", client) == (
        "✅ **Available Work Package Priorities:**\n\n"
        "- **Low** (ID: 7)\n"
        "  Position: 1\n"
        "- **Normal** (ID: 8)\n"
        "  Position: 2\n"
        "  ✓ Default priority\n"
        "- **Line break name** (ID: 9)\n"
        "  Position: 3\n"
        "  ✗ Inactive: no longer offered (work packages that have it keep it)\n"
        "\n📄 **Pagination**: Showing 1-3 of 3 priorities total: the whole list\n"
    )


@pytest.mark.parametrize(
    ("tool", "key", "elements", "heading", "noun"),
    [
        ("list_types", "types", TYPES[:1], "Type", "work package type"),
        ("list_statuses", "statuses", STATUSES[:1], "Status", "status"),
        ("list_priorities", "priorities", PRIORITIES[:1], "Priority", "priority"),
    ],
    ids=["type", "status", "priority"],
)
async def test_a_reference_list_of_one_says_so_in_the_singular(
    tool, key, elements, heading, noun, tool_text
):
    text = await tool_text(tool, _Client(**{key: _collection(elements)}))
    assert text.startswith(f"✅ **Available Work Package {heading}:**\n\n"), text
    assert text.endswith(f"Showing 1-1 of 1 {noun} total: the whole list\n"), text


@pytest.mark.parametrize(
    ("tool", "key", "empty"),
    [
        ("list_types", "types", "No work package types found."),
        ("list_statuses", "statuses", "No statuses found."),
        ("list_priorities", "priorities", "No priorities found."),
    ],
    ids=["types", "statuses", "priorities"],
)
async def test_an_empty_reference_list_says_so(tool, key, empty, tool_text):
    assert await tool_text(tool, _Client(**{key: _collection([])})) == empty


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


async def test_the_activities_state_each_one_whole(tool_text):
    """Each activity's kind in op-mcp's words, who made it with the user's ID
    ("Unknown" for a name the API key can't see or no user named), its time,
    its whole comment, line by line (#59), and every change, each on one line
    (#423), then the footer, which says the list is whole (#368). A blank change has no
    text to give."""
    client = _Client(activities=_collection(ACTIVITIES), users={3: "Ada Lovelace"})
    text = await tool_text("list_work_package_activities", client, work_package_id=42)
    assert text == (
        "✅ Work Package #42 Activities (4):\n\n"
        "**Activity #1** - comment\n"
        "  By: Ada Lovelace (ID: 3)\n"
        "  Date: 2026-12-05T21:08:11.501Z\n"
        "  Comment: note 1\n\n"
        "**Activity #2** - comment\n"
        "  By: Unknown (ID: 5)\n"
        "  Date: 2026-12-05T21:08:11.501Z\n"
        '  Comment (each of its lines after "| "):\n'
        f"    | Long\n{'    | note Long\n' * 39}    | note \n"
        "  🔒 Internal comment\n\n"
        "**Activity #3** - changes\n"
        "  By: Line break name (ID: 4)\n"
        "  Date: 2026-12-05T21:08:11.501Z\n"
        "  Changes:\n"
        "    - Status changed from New to In progress\n"
        "    - Subject changed\n"
        "    - Priority set to High\n"
        "    - Assignee set to Ada\n\n"
        "**Activity #4** - changes\n"
        "  By: Unknown\n"
        "  Date: 2026-12-06T08:00:00.000Z\n"
        "  Changes:\n"
        "    - Due date set to 2026-12-24\n\n"
        "\n📄 **Pagination**: Showing 1-4 of 4 activities total: the whole list\n"
    )


async def test_one_activity_and_none_are_said_so(tool_text):
    one = _Client(activities=_collection(ACTIVITIES[:1]), users={3: "Ada Lovelace"})
    text = await tool_text("list_work_package_activities", one, work_package_id=42)
    assert text.startswith("✅ Work Package #42 Activity (1):\n\n"), text
    assert text.endswith("Showing 1-1 of 1 activity total: the whole list\n"), text
    none = _Client(activities=_collection([]))
    text = await tool_text("list_work_package_activities", none, work_package_id=42)
    assert text == "No activities found for work package #42."


async def test_a_user_the_api_key_cant_see_is_hidden(tool_text):
    """Where OpenProject says the API key can't see the user (the undisclosed
    link), the activity reads so, as time entries word it."""
    hidden = _activity(
        1, _links={"user": {"href": "urn:openproject-org:api:v3:undisclosed"}}
    )
    client = _Client(activities=_collection([hidden]))
    text = await tool_text("list_work_package_activities", client, work_package_id=42)
    assert "  By: hidden (a user you can't see)\n" in text, text


@pytest.mark.parametrize(
    ("sent", "kind"),
    [
        ("Activity::Comment", "comment"),
        ("Activity", "changes"),
        ("Activity::WorkflowEvent", "workflow_event"),
    ],
)
async def test_an_activitys_kind_is_op_mcps_word_for_its_type(sent, kind, call_tool):
    """OpenProject's _type in op-mcp's words, snake_case like every other kind
    (#277 area 7, decision 1); a _type OpenProject may add, by its last
    segment."""
    client = _Client(
        activities=_collection([_activity(1, _type=sent)]), users={3: "Ada"}
    )
    result = await call_tool(
        "list_work_package_activities", {"work_package_id": 42}, client
    )
    assert result.structured_content["items"][0]["kind"] == kind
    assert f"**Activity #1** - {kind}\n" in result.content[0].text


async def test_the_activities_publish_each_one(call_tool):
    client = _Client(activities=_collection(ACTIVITIES), users={3: "Ada Lovelace"})
    data = (
        await call_tool("list_work_package_activities", {"work_package_id": 42}, client)
    ).structured_content
    assert data["work_package_id"] == 42
    first, hidden, changes, anonymous = data["items"]
    assert first == {
        "id": 1,
        "kind": "comment",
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
        "comment",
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


WITHOUT_ERRORS = copy.deepcopy(FORM)
del WITHOUT_ERRORS["_embedded"]["validationErrors"]
# A create form's preview, which has no subject yet.
NO_SUBJECT = copy.deepcopy(FORM)
NO_SUBJECT["_embedded"]["validationErrors"]["subject"] = {
    "_type": "Error",
    "message": "Subject can't be blank.",
}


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
    # The proposed changes, which the text echoes, are published (#277 area 7,
    # decision 2).
    assert set(data) == {
        "work_package_id",
        "project_id",
        "proposed_type_id",
        "proposed_status_id",
        "proposed_project_id",
        "fields",
        "validation_errors",
        "notices",
    }
    assert (data["work_package_id"], data["project_id"]) == (5253, None)
    assert (
        data["proposed_type_id"],
        data["proposed_status_id"],
        data["proposed_project_id"],
    ) == (1, 1, 12)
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
    # The type proposed; a new work package's project is project_id.
    assert (
        data["proposed_type_id"],
        data["proposed_status_id"],
        data["proposed_project_id"],
    ) == (1, None, None)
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
# Links without an ID: costsByType's, which names no resource (a collection,
# on OpenProject 15-16), and the undisclosed URN's, which names one the API
# key can't see, alone and in a list; and the schema's own _links, which is
# no field.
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


async def test_links_without_an_id_read_as_none_or_hidden(call_tool):
    """A link that names no resource is null; costsByType's reads as a
    summary OpenProject links, never "none", which would say no units were
    spent. One the API key can't see is the hidden reference, and reads
    "hidden" (#277 area 7, decision 3). The schema's own _links is no
    field: asking for it gives the unknown_field notice, as any other name
    does (decision 4)."""
    client = _Client(current=LINKS_CURRENT, form=LINKS_FORM, linked=LINKED)
    result = await call_tool(
        "get_work_package_allowed_values",
        {"work_package_id": 5253, "fields": LINK_FIELDS},
        client,
    )
    data = result.structured_content
    fields = {field["field"]: field for field in data["fields"]}
    hidden = {"id": None, "name": None}
    assert fields["costsByType"]["current"] is None
    assert fields["costsByType"]["proposed"] is None
    assert fields["version"]["current"] == hidden
    assert fields["version"]["proposed"] == {"id": 4, "name": "Sprint 4"}
    assert fields["targetVersions"]["current"] == [
        hidden,
        {"id": 2, "name": "Sprint 2"},
    ]
    assert fields["targetVersions"]["proposed"] == [hidden]
    assert list(fields) == ["costsByType", "version", "targetVersions"]
    assert data["notices"] == [
        {
            "code": "unknown_field",
            "field": "fields",
            "message": "Unknown field(s): _links. Available: costsByType, "
            "targetVersions, version",
        }
    ]
    assert result.content[0].text == (
        "✅ Allowed values for work package #5253\n"
        "(dry run, nothing was saved)\n\n"
        "**Spent units** (`costsByType`): not given (OpenProject links a summary "
        "of the costs here, not a value) (read-only)\n"
        "  Allowed: any value\n"
        "**Version** (`version`): hidden (a value you can't see) → **Sprint 4 "
        "(ID: 4)** after the change\n"
        "  Allowed: any value\n"
        "**Target versions** (`targetVersions`): hidden (a value you can't "
        "see), Sprint 2 (ID: 2) → **hidden (a value you can't see)** after the "
        "change\n"
        "  Allowed: any value\n"
        "\n⚠️ Unknown field(s): _links. Available: costsByType, targetVersions, "
        "version\n"
    )


async def test_an_allowed_value_the_api_key_cant_see_is_hidden(call_tool):
    """An allowed value linked as the undisclosed URN is the hidden
    reference in the JSON and reads "hidden" in the text, never the link's
    explanatory title (#277 area 7, decision 3)."""
    form = copy.deepcopy(LINKS_FORM)
    form["_embedded"]["schema"]["version"]["_links"] = {
        "allowedValues": [
            UNDISCLOSED_LINK,
            {"href": "/api/v3/versions/4", "title": "Sprint 4"},
        ]
    }
    client = _Client(current=LINKS_CURRENT, form=form, linked=LINKED)
    result = await call_tool(
        "get_work_package_allowed_values",
        {"work_package_id": 5253, "fields": ["version"]},
        client,
    )
    (field,) = result.structured_content["fields"]
    assert field["allowed_values"] == [
        {"id": None, "name": None},
        {"id": 4, "name": "Sprint 4"},
    ]
    assert field["allowed_total"] == 2
    text = result.content[0].text
    assert (
        "  Allowed (2): hidden (a value you can't see), Sprint 4 (ID: 4)\n" in text
    ), text
    assert "Undisclosed" not in text, text


# A parent sent with a null href: none, and how 17.9.8 sends a parent the API
# key can't see (#277 area 5).
NULL_PARENT_FORM = {
    "_type": "Form",
    "_embedded": {
        "payload": {"_links": {"parent": {"href": None}}},
        "schema": {
            "_type": "Schema",
            "_links": {"baseSchema": {"href": "/api/v3/work_packages/schemas/3-1"}},
            "parent": _field("Parent", "WorkPackage"),
        },
    },
}


async def test_an_existing_work_packages_null_parent_reads_as_get_work_package_reads_it(
    call_tool,
):
    """An existing work package's parent sent as null can be one the API key
    can't see (17.9.8): the report words it as get_work_package does. A new
    work package has none to miss: its parent reads "none"."""
    current = {"id": 5253, "_links": {"parent": {"href": None}}}
    client = _Client(current=current, form=NULL_PARENT_FORM, linked=LINKED)
    existing = await call_tool(
        "get_work_package_allowed_values",
        {"work_package_id": 5253, "fields": ["parent"]},
        client,
    )
    assert existing.structured_content["fields"][0]["current"] is None
    assert (
        "**Parent** (`parent`): none (top-level, or one you can't see)\n"
        in existing.content[0].text
    ), existing.content[0].text
    new = await call_tool(
        "get_work_package_allowed_values",
        {"project_id": 98, "fields": ["parent"]},
        client,
    )
    assert "**Parent** (`parent`): none\n" in new.content[0].text, new.content[0].text


async def test_the_allowed_values_state_each_value_whole(tool_text):
    """The report states each field's value whole and as sent (a detail, not
    a list: #419), a reference with its ID, an allowed value's ID labelled
    ("New (ID: 1)") and its name on one line (the Allowed line is a list,
    #463), the proposed changes it publishes, the notices and the
    validation errors."""
    text = await tool_text(
        "get_work_package_allowed_values",
        _form_client(),
        work_package_id=5253,
        type_id=1,
        status_id=1,
        project_id=12,
        fields=EVERY_FIELD,
    )
    users = ", ".join(f"User {n} (ID: {n})" for n in range(1, 51))
    assert text == (
        "✅ Allowed values for work package #5253 with proposed changes: "
        "type_id=1, status_id=1, project_id=12\n"
        "(dry run, nothing was saved)\n\n"
        "**Status** (`status`): In development (ID: 3) → **New (ID: 1)** after "
        "the change (allowed statuses below are the transitions from the saved "
        "status; re-check after the update)\n"
        f"  Allowed (2): New (ID: 1), {JOINED} (ID: 2)\n"
        "**Type** (`type`): Bug (ID: 7) → **Task (ID: 1)** after the change\n"
        "  Allowed (2): Task (ID: 1), Bug (ID: 7)\n"
        "**Priority** (`priority`): Normal (ID: 8)\n"
        "  Allowed: any value\n"
        f"**Assignee** (`assignee`): {BROKEN} (ID: 5)\n"
        f"  Allowed (50 of 75): {users}\n"
        "**Target versions** (`targetVersions`): Sprint 2 (ID: 2), Unknown (ID: "
        "3)\n"
        "  Allowed: none\n"
        "**Subject** (`subject`): Calibrate\n"
        "  Allowed: any value\n"
        "**Description** (`description`): Line one\nline two → "
        f"**{'x' * 250}** after the change\n"
        "  Allowed: any value\n"
        "**Start date** (`startDate`): 2026-11-02 → **2026-11-09** after the "
        "change\n"
        "  Allowed: any value\n"
        "**Work** (`estimatedTime`): P1DT6H\n"
        "  Allowed: any value\n"
        "**Duration** (`duration`): P3D\n"
        "  Allowed: any value\n"
        "**% Complete** (`percentageDone`): 50 (read-only)\n"
        "  Allowed: any value\n"
        "**Manual scheduling** (`scheduleManually`): Yes → **No** after the "
        "change\n"
        "  Allowed (2): Yes, No\n"
        "**Unit cost** (`customField3`): 1.5\n"
        "  Allowed: any value\n"
        "**Severity** (`customField7`): none\n"
        "  Allowed (2): Low (ID: 11), Unknown (ID: 12)\n"
        "\n⚠️ Unknown field(s): bogus. Available: assignee, customField3, "
        "customField7, description, duration, estimatedTime, percentageDone, "
        "priority, scheduleManually, startDate, status, subject, targetVersions, "
        "type\n"
        "\n⚠️ Validation errors (an update with these changes would be "
        "rejected):\n"
        "  - status: Status is invalid because no valid transition exists. "
        "(attribute: status)\n"
        "  - base: Type is invalid.\n"
        "  - base: Start date is invalid.\n"
    )


@pytest.mark.parametrize(
    ("form", "arguments", "heading", "end"),
    [
        (
            WITHOUT_ERRORS,
            {"work_package_id": 5253, "status_id": 1, "fields": ["status"]},
            "✅ Allowed values for work package #5253 with proposed changes: "
            "status_id=1\n",
            "\nNo validation errors: OpenProject would accept these changes.\n",
        ),
        (
            WITHOUT_ERRORS,
            {"work_package_id": 5253, "fields": ["status"]},
            "✅ Allowed values for work package #5253\n",
            f"  Allowed (2): New (ID: 1), {JOINED} (ID: 2)\n",
        ),
        (
            WITHOUT_ERRORS,
            {"project_id": 98, "fields": ["status"]},
            "✅ Allowed values for a new work package in project #98\n",
            f"  Allowed (2): New (ID: 1), {JOINED} (ID: 2)\n",
        ),
        (
            NO_SUBJECT,
            {"project_id": 98, "type_id": 1, "fields": ["subject", "type"]},
            "✅ Allowed values for a new work package in project #98 with proposed "
            "changes: type_id=1\n",
            "  - base: Start date is invalid.\n",
        ),
    ],
    ids=["status, accepted", "nothing proposed", "new", "new, with errors"],
)
async def test_the_allowed_values_heading_states_the_proposed_changes(
    form, arguments, heading, end, tool_text
):
    """The heading states the proposed changes, which the result publishes;
    "No validation errors" follows only proposed changes. A new work
    package's field gives the value it would be created with, and its
    missing subject is no error."""
    text = await tool_text(
        "get_work_package_allowed_values", _form_client(form), **arguments
    )
    assert text.startswith(heading + "(dry run, nothing was saved)\n\n"), text
    assert text.endswith(end), text
    if "work_package_id" not in arguments:
        assert "  - subject: " not in text, text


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
