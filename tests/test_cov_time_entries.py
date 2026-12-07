"""Time entry write tools and failure paths. Network-free.

Complements tests/test_time_entry_hours.py (listing, duration parsing) and
tests/test_create_time_entry_user.py (user attribution).
"""

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.utils.formatting import (
    format_created_time_entry,
    format_deleted_time_entry,
    format_time_entries,
    format_time_entry_activities,
    format_updated_time_entry,
)

# A write's answer, as OpenProject 16-18 send it (15 has no entity): the
# work package, user and activity both linked, the link's title naming them,
# and embedded (tests/contract/fixtures/*/time_entry_created.json).
WORK_PACKAGE_LINK = {
    "href": "/api/v3/work_packages/101",
    "title": "Calibrate laser module",
}
ENTRY = {
    "_type": "TimeEntry",
    "id": 501,
    "ongoing": False,
    "hours": "PT1H30M",
    "spentOn": "2026-11-03",
    "comment": {"format": "plain", "raw": "Alignment", "html": "<p>Alignment</p>"},
    "_embedded": {
        "workPackage": {"id": 101, "subject": "Calibrate laser module"},
        "activity": {"id": 3, "name": "Development"},
        "user": {"id": 3, "name": "Ada Lovelace"},
    },
    "_links": {
        "self": {"href": "/api/v3/time_entries/501"},
        "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
        "entity": {**WORK_PACKAGE_LINK, "displayId": "101"},
        "workPackage": WORK_PACKAGE_LINK,
        "user": {"href": "/api/v3/users/3", "title": "Ada Lovelace"},
        "activity": {
            "href": "/api/v3/time_entries/activities/3",
            "title": "Development",
        },
    },
}


class _Client:
    def __init__(
        self,
        result=ENTRY,
        fail_with=None,
        delete_ok=True,
        listed=None,
        activities=(),
    ):
        self.result = result
        self.listed = {"_embedded": {"elements": []}} if listed is None else listed
        self.activities = list(activities)
        self.fail_with = fail_with
        self.delete_ok = delete_ok
        self.calls = []

    def _maybe_fail(self):
        if self.fail_with:
            raise self.fail_with

    async def get_time_entries(self, filters=None):
        self.calls.append(("list", filters))
        self._maybe_fail()
        return self.listed

    async def create_time_entry(self, data):
        self.calls.append(("create", dict(data)))
        self._maybe_fail()
        return self.result

    async def update_time_entry(self, time_entry_id, data):
        self.calls.append(("update", time_entry_id, dict(data)))
        self._maybe_fail()
        return self.result

    async def delete_time_entry(self, time_entry_id):
        self.calls.append(("delete", time_entry_id))
        self._maybe_fail()
        return self.delete_ok

    async def get_time_entry_activities(self, work_package_id=None, project_id=None):
        self.calls.append(("activities", work_package_id, project_id))
        self._maybe_fail()
        return self.activities


async def test_create_sends_payload_and_reports_details(tool_text):
    fake = _Client()
    result = await tool_text(
        "create_time_entry",
        fake,
        work_package_id=101,
        hours=1.5,
        spent_on="2026-11-03",
        activity_id=3,
        comment="Alignment",
    )
    assert fake.calls == [
        (
            "create",
            {
                "work_package_id": 101,
                "hours": "1.5",
                "spent_on": "2026-11-03",
                "activity_id": 3,
                "comment": "Alignment",
            },
        )
    ]
    assert result.startswith("✅ Time entry created successfully!\n\n**ID**: #501\n")
    assert "**Date**: 2026-11-03\n" in result
    assert result.endswith(
        "**Work Package**: Calibrate laser module\n"
        "**Activity**: Development\n"
        "**User**: Ada Lovelace\n"
        "**Comment**: Alignment\n"
    )


@pytest.mark.parametrize("tool", ["create", "update"])
async def test_write_tools_show_hours_as_a_number(tool_text, tool):
    if tool == "create":
        result = await tool_text(
            "create_time_entry",
            _Client(),
            work_package_id=101,
            hours=1.5,
            spent_on="2026-11-03",
            activity_id=3,
        )
    else:
        result = await tool_text(
            "update_time_entry", _Client(), time_entry_id=501, hours=1.5
        )
    assert "**Hours**: 1.5\n" in result  # not OpenProject's "PT1H30M" (#94)


async def test_update_sends_only_given_fields(tool_text):
    fake = _Client()
    result = await tool_text(
        "update_time_entry",
        fake,
        time_entry_id=501,
        hours=2.25,
        spent_on="2026-11-04",
        activity_id=4,
        comment="",
    )
    assert fake.calls == [
        (
            "update",
            501,
            {
                "hours": "2.25",
                "spent_on": "2026-11-04",
                "activity_id": 4,
                "comment": "",
            },
        )
    ]
    assert result.startswith("✅ Time entry #501 updated successfully!\n\n")
    assert "**Date**: 2026-11-03\n" in result
    assert result.endswith("**Activity**: Development\n**Comment**: Alignment\n")


async def test_update_without_fields(tool_text):
    fake = _Client()
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text("update_time_entry", fake, time_entry_id=7)
    assert str(caught.value) == (
        "Invalid input: Failed to update time entry: no field to update: pass at "
        "least one of hours, spent_on, activity_id, comment"
    )
    assert fake.calls == []


async def test_delete(tool_text):
    fake = _Client()
    assert (
        await tool_text("delete_time_entry", fake, time_entry_id=7)
        == "✅ Time entry #7 deleted successfully"
    )
    assert fake.calls == [("delete", 7)]


# The refused delete is reported once, not wrapped a second time.
async def test_delete_refused(tool_text):
    fake = _Client(delete_ok=False)
    with pytest.raises(ToolError, match=r"^OpenProject error: ") as caught:
        await tool_text("delete_time_entry", fake, time_entry_id=7)
    assert str(caught.value) == "OpenProject error: Failed to delete time entry #7"
    assert fake.calls == [("delete", 7)]


@pytest.mark.parametrize(
    "tool, arguments, prefix",
    [
        ("list_time_entries", {}, "Failed to list time entries"),
        (
            "create_time_entry",
            {
                "work_package_id": 1,
                "hours": 1,
                "spent_on": "2026-11-03",
                "activity_id": 3,
            },
            "Failed to create time entry",
        ),
        (
            "update_time_entry",
            {"time_entry_id": 1, "hours": 1},
            "Failed to update time entry",
        ),
        ("delete_time_entry", {"time_entry_id": 1}, "Failed to delete time entry"),
        (
            "list_time_entry_activities",
            {"project_id": 3},
            "Failed to list time entry activities",
        ),
    ],
)
async def test_api_failure_is_reported(tool_text, tool, arguments, prefix):
    fake = _Client(fail_with=OpenProjectAPIError(422, "422 Unprocessable"))
    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await tool_text(tool, fake, **arguments)
    assert str(caught.value) == f"Invalid input: {prefix}: 422 Unprocessable"


# --- the result models (ADR 0002, #277) ---------------------------------------------
#
# Before they returned result models, the tools wrote their text with
# utils.formatting's time-entry formatters. The renderers write the same
# text, byte for byte, for every answer these tests give (and for every
# recorded one: tests/contract/test_contract.py; the list's link shapes:
# tests/test_time_entry_lines.py).

# An entry without a comment, activity or timer hours, on 15 (no entity).
BARE = {
    **ENTRY,
    "id": 502,
    "hours": None,
    "ongoing": True,
    "comment": {"format": "plain", "raw": "", "html": ""},
    "_embedded": {
        "workPackage": ENTRY["_embedded"]["workPackage"],
        "user": ENTRY["_embedded"]["user"],
    },
    "_links": {
        "self": {"href": "/api/v3/time_entries/502"},
        "workPackage": WORK_PACKAGE_LINK,
        "user": ENTRY["_links"]["user"],
        "activity": {"href": None},
    },
}
ANSWERS = {"every field": ENTRY, "bare": BARE}


@pytest.mark.parametrize("answer", ANSWERS.values(), ids=ANSWERS)
async def test_the_create_text_is_todays(tool_text, answer):
    text = await tool_text(
        "create_time_entry",
        _Client(result=answer),
        work_package_id=101,
        hours=1.5,
        spent_on="2026-11-03",
        activity_id=3,
    )
    assert text == format_created_time_entry(answer, answer["id"])


@pytest.mark.parametrize("answer", ANSWERS.values(), ids=ANSWERS)
async def test_the_update_text_is_todays(tool_text, answer):
    text = await tool_text(
        "update_time_entry",
        _Client(result=answer),
        time_entry_id=answer["id"],
        comment="x",
    )
    assert text == format_updated_time_entry(answer, answer["id"])


async def test_the_delete_text_is_todays(tool_text):
    text = await tool_text("delete_time_entry", _Client(), time_entry_id=7)
    assert text == format_deleted_time_entry(7)


# Line breaks in the comment, the subject and the user's name: each printed
# on one line, and no Comment line for one of whitespace only (#423).
BROKEN = {
    **ENTRY,
    "id": 504,
    "comment": {"format": "plain", "raw": "Aligned\r\nthe\n\nmirrors ", "html": ""},
    "_links": {
        **ENTRY["_links"],
        "workPackage": {**WORK_PACKAGE_LINK, "title": "Calibrate\nlaser"},
        "user": {"href": "/api/v3/users/3", "title": "Ada\u2028Lovelace"},
    },
}
BLANK_COMMENT = {
    **ENTRY,
    "id": 505,
    "comment": {"format": "plain", "raw": "\n \n", "html": ""},
}
LISTS = {
    "the shapes": [ENTRY, BARE, {**ENTRY, "id": 503, "hours": "PT20M"}],
    "line breaks": [BROKEN, BLANK_COMMENT],
    "one": [ENTRY],
    "empty": [],
}


@pytest.mark.parametrize("elements", LISTS.values(), ids=LISTS)
@pytest.mark.parametrize("total", [None, 7], ids=["whole", "cut"])
async def test_the_list_text_is_todays(tool_text, elements, total):
    """A whole list, and one the safety limit cut (more on the server than
    the client read)."""
    result = {"_embedded": {"elements": elements}, "count": len(elements)}
    if total is not None:
        result["total"] = total
    text = await tool_text("list_time_entries", _Client(listed=result))
    assert text == format_time_entries(result)


ACTIVITIES = [
    {"id": 7, "name": "Development", "default": True},
    {"id": 9, "name": "Testing", "default": False},
    # A name with line breaks, printed on one line (#423).
    {"id": 11, "name": "Code\r\nreview\n", "default": False},
]


@pytest.mark.parametrize(
    "arguments, wp_id, project_id",
    [
        ({"work_package_id": 101}, 101, None),
        ({"work_package_id": 101, "project_id": 98}, 101, 98),
        ({"project_id": 98}, None, 98),
    ],
    ids=["work package", "both", "project"],
)
async def test_the_activities_text_is_todays(tool_text, arguments, wp_id, project_id):
    fake = _Client(activities=ACTIVITIES)
    text = await tool_text("list_time_entry_activities", fake, **arguments)
    assert text == format_time_entry_activities(ACTIVITIES, wp_id, project_id)


ENTRY_DATA = {
    "id": 501,
    "hours": 1.5,
    "spent_on": "2026-11-03",
    "work_package": {"id": 101, "name": "Calibrate laser module"},
    "user": {"id": 3, "name": "Ada Lovelace"},
    "activity": {"id": 3, "name": "Development"},
    "comment": "Alignment",
}


async def test_a_list_publishes_its_entries_and_their_total(call_tool):
    result = {"_embedded": {"elements": [ENTRY, BARE]}, "count": 2, "total": 9}
    listed = await call_tool("list_time_entries", {}, _Client(listed=result))
    data = listed.structured_content
    assert data["items"] == [
        ENTRY_DATA,
        {
            "id": 502,
            "hours": None,
            "spent_on": "2026-11-03",
            "work_package": {"id": 101, "name": "Calibrate laser module"},
            "user": {"id": 3, "name": "Ada Lovelace"},
            "activity": None,
            "comment": None,
        },
    ]
    assert data["total_hours"] == 1.5
    assert data["page"] == {
        "offset": 0,
        "count": 2,
        "total": 9,
        "total_exact": True,
        "next_offset": None,
        "truncated": True,
    }
    assert data["notices"] == []


async def test_a_list_adds_up_its_hours_without_float_noise(call_tool):
    """The total is the float nearest the exact sum of the durations, as each
    entry's hours are the float nearest its own: 6 and 12 minutes make 0.3
    hours, not 0.30000000000000004, and a running timer counts as 0 (#277
    area 3)."""
    elements = [
        {**ENTRY, "id": 506, "hours": "PT6M"},
        {**ENTRY, "id": 507, "hours": "PT12M"},
        BARE,
    ]
    result = {"_embedded": {"elements": elements}}
    listed = await call_tool("list_time_entries", {}, _Client(listed=result))
    data = listed.structured_content
    assert [item["hours"] for item in data["items"]] == [0.1, 0.2, None]
    assert data["total_hours"] == 0.3


@pytest.mark.parametrize(
    "tool, arguments",
    [
        (
            "create_time_entry",
            {
                "work_package_id": 101,
                "hours": 1.5,
                "spent_on": "2026-11-03",
                "activity_id": 3,
            },
        ),
        ("update_time_entry", {"time_entry_id": 501, "comment": "Alignment"}),
    ],
)
async def test_a_write_publishes_the_entry_openproject_returned(
    call_tool, tool, arguments
):
    result = await call_tool(tool, arguments, _Client())
    assert result.structured_content == ENTRY_DATA


async def test_delete_publishes_the_id(call_tool):
    result = await call_tool("delete_time_entry", {"time_entry_id": 7}, _Client())
    assert result.structured_content == {"id": 7}


async def test_the_activities_publish_their_scope(call_tool):
    fake = _Client(activities=ACTIVITIES)
    result = await call_tool(
        "list_time_entry_activities", {"work_package_id": 101, "project_id": 98}, fake
    )
    data = result.structured_content
    assert (data["work_package_id"], data["project_id"]) == (101, None)
    assert data["items"] == [
        {"id": 7, "name": "Development", "is_default": True},
        {"id": 9, "name": "Testing", "is_default": False},
        # The JSON keeps the name as OpenProject sent it.
        {"id": 11, "name": "Code\r\nreview\n", "is_default": False},
    ]
    in_project = await call_tool(
        "list_time_entry_activities", {"project_id": 98}, _Client(activities=ACTIVITIES)
    )
    data = in_project.structured_content
    assert (data["work_package_id"], data["project_id"]) == (None, 98)


@pytest.mark.parametrize(
    "entry",
    [
        {"id": 9},
        {**ENTRY, "spentOn": None},
        {**ENTRY, "_links": {**ENTRY["_links"], "user": {"href": None}}},
    ],
    ids=["id only", "no date", "no user"],
)
async def test_an_entry_op_mcp_cant_read_is_an_internal_error(tool_text, entry):
    """OpenProject always sends these (#277, Q6): a listed entry without one
    is op-mcp's to report, not a line built from placeholders."""
    listed = {"_embedded": {"elements": [entry]}}
    with pytest.raises(ToolError, match=r"^Internal error: "):
        await tool_text("list_time_entries", _Client(listed=listed))


@pytest.mark.parametrize(
    "tool, arguments, done, check",
    [
        (
            "create_time_entry",
            {
                "work_package_id": 101,
                "hours": 1.5,
                "spent_on": "2026-11-03",
                "activity_id": 3,
            },
            "logged time entry #9 on work package #101",
            "Look for it with list_time_entries (work_package_id=101)",
        ),
        (
            "update_time_entry",
            {"time_entry_id": 9, "comment": "x"},
            "updated time entry #9",
            "Look for time entry #9 with list_time_entries, filtered by its "
            "work_package_id, user_id or from_date/to_date",
        ),
    ],
    ids=["create", "update"],
)
@pytest.mark.parametrize(
    "answer",
    [{"id": 9}, {**ENTRY, "id": 9, "hours": "bogus"}],
    ids=["id only", "unreadable hours"],
)
async def test_an_unreadable_write_answer_says_the_write_happened(
    tool_text, tool, arguments, done, check, answer
):
    """OpenProject logged or changed the time but op-mcp can't read its
    answer, a duration that doesn't read included (Q6 (a)): the error says
    so, so that a retry doesn't log it twice (#277, Q6)."""
    with pytest.raises(ToolError) as caught:
        await tool_text(tool, _Client(result=answer), **arguments)
    message = str(caught.value)
    assert message.startswith(f"Internal error: OpenProject {done}, but op-mcp ")
    assert message.endswith(f"{check} before retrying.")


ACTIVITY = {"id": 7, "name": "Development", "default": False}


@pytest.mark.parametrize("missing", ["default", "id", "name"])
async def test_activities_op_mcp_cant_read_are_an_internal_error(tool_text, missing):
    """OpenProject 15-18 send every activity's ID, name and "default" (#277,
    Q6): an activity without one is op-mcp's to report, where 1.x printed
    "N/A" for the ID, "Unnamed" for the name and read "isDefault"."""
    activity = {key: value for key, value in ACTIVITY.items() if key != missing}
    fake = _Client(activities=[activity])
    with pytest.raises(ToolError, match=r"^Internal error: "):
        await tool_text("list_time_entry_activities", fake, project_id=98)


# --- what the text doesn't say yet (tests/parity_lists.py, GAPS) --------------------


async def test_a_running_timer_prints_0_hours(tool_text):
    """An entry whose timer is running has null hours in the JSON, but the
    text prints "Hours: 0.0", as 1.x did: a recorded gap the parity check
    can't see (it skips nulls). The time entries area's parity text pull
    request makes it read differently from a 0-hour entry and changes this
    test."""
    listed = {"_embedded": {"elements": [BARE]}}
    assert "  Hours: 0.0\n" in await tool_text(
        "list_time_entries", _Client(listed=listed)
    )
    updated = await tool_text(
        "update_time_entry", _Client(result=BARE), time_entry_id=502, comment="x"
    )
    assert "**Hours**: 0.0\n" in updated


async def test_a_write_names_what_its_links_name(tool_text):
    """A write's text names the work package and user from the answer's
    links, where 1.x read what the answer embeds and printed nothing without
    it. OpenProject 15-18 embed what they link, under the same names, so the
    text is the same on every answer they send."""
    answer = {**ENTRY, "_embedded": {"activity": ENTRY["_embedded"]["activity"]}}
    text = await tool_text(
        "create_time_entry",
        _Client(result=answer),
        work_package_id=101,
        hours=1.5,
        spent_on="2026-11-03",
        activity_id=3,
    )
    assert "**Work Package**: Calibrate laser module\n" in text
    assert "**User**: Ada Lovelace\n" in text
