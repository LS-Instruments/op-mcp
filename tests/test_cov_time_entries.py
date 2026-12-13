"""Time entry write tools and failure paths. Network-free.

Complements tests/test_time_entry_hours.py (listing, duration parsing) and
tests/test_create_time_entry_user.py (user attribution).
"""

from datetime import date

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.mapping import UNDISCLOSED
from openproject_mcp.mapping.time_entries import time_entry_list
from openproject_mcp.presentation import render
from openproject_mcp.results import Notice, Page, Ref
from openproject_mcp.results.time_entries import (
    CreatedTimeEntry,
    TimeEntry,
    TimeEntryList,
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
        "**Work Package**: #101 Calibrate laser module\n"
        "**User**: Ada Lovelace (ID: 3)\n"
        "**Activity**: Development (ID: 3)\n"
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
    assert result.endswith(
        "**User**: Ada Lovelace (ID: 3)\n"
        "**Activity**: Development (ID: 3)\n"
        "**Comment**: Alignment\n"
    )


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
# The text carries every fact the JSON carries (ADR 0006, #277 area 3): hours
# to every digit, a running timer as running, the lists' shared pieces, and a
# write's work package, user and activity with their IDs. The parity check
# finds a fact missing from the text (tests/test_parity.py); these tests give
# the text itself (the list's link shapes: tests/test_time_entry_lines.py).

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
        "project": ENTRY["_links"]["project"],
        "workPackage": WORK_PACKAGE_LINK,
        "user": ENTRY["_links"]["user"],
        "activity": {"href": None},
    },
}
ANSWERS = {"every field": ENTRY, "bare": BARE}


# What a write confirms after its first lines: its hours, date, project, work
# package, user, activity and comment (the list's order), the names with
# their IDs.
WRITTEN = {
    "every field": (
        "**Hours**: 1.5\n"
        "**Date**: 2026-11-03\n"
        "**Project**: CS Tasks (ID: 98)\n"
        "**Work Package**: #101 Calibrate laser module\n"
        "**User**: Ada Lovelace (ID: 3)\n"
        "**Activity**: Development (ID: 3)\n"
        "**Comment**: Alignment\n"
    ),
    "bare": (
        "**Hours**: none yet, its timer is running\n"
        "**Date**: 2026-11-03\n"
        "**Project**: CS Tasks (ID: 98)\n"
        "**Work Package**: #101 Calibrate laser module\n"
        "**User**: Ada Lovelace (ID: 3)\n"
    ),
}


@pytest.mark.parametrize("name", ANSWERS)
async def test_the_create_text(tool_text, name):
    answer = ANSWERS[name]
    text = await tool_text(
        "create_time_entry",
        _Client(result=answer),
        work_package_id=101,
        hours=1.5,
        spent_on="2026-11-03",
        activity_id=3,
    )
    assert text == (
        "✅ Time entry created successfully!\n\n"
        f"**ID**: #{answer['id']}\n{WRITTEN[name]}"
    )


@pytest.mark.parametrize("name", ANSWERS)
async def test_the_update_text(tool_text, name):
    """update_time_entry's confirmation names the work package and the user
    too, as create_time_entry's does (#277 area 3)."""
    answer = ANSWERS[name]
    text = await tool_text(
        "update_time_entry",
        _Client(result=answer),
        time_entry_id=answer["id"],
        comment="x",
    )
    assert text == (
        f"✅ Time entry #{answer['id']} updated successfully!\n\n{WRITTEN[name]}"
    )


async def test_the_delete_text(tool_text):
    text = await tool_text("delete_time_entry", _Client(), time_entry_id=7)
    assert text == "✅ Time entry #7 deleted successfully"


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
# Each entry as the list prints it.
LISTED = {
    501: (
        "**Time Entry #501**\n"
        "  Hours: 1.5\n"
        "  Date: 2026-11-03\n"
        "  Project: CS Tasks (ID: 98)\n"
        "  Work Package: #101 Calibrate laser module\n"
        "  User: Ada Lovelace (ID: 3)\n"
        "  Activity: Development (ID: 3)\n"
        "  Comment: Alignment\n\n"
    ),
    502: (
        "**Time Entry #502**\n"
        "  Hours: none yet, its timer is running\n"
        "  Date: 2026-11-03\n"
        "  Project: CS Tasks (ID: 98)\n"
        "  Work Package: #101 Calibrate laser module\n"
        "  User: Ada Lovelace (ID: 3)\n\n"
    ),
    # 20 minutes, to every digit, as the JSON gives it.
    503: (
        "**Time Entry #503**\n"
        "  Hours: 0.3333333333333333\n"
        "  Date: 2026-11-03\n"
        "  Project: CS Tasks (ID: 98)\n"
        "  Work Package: #101 Calibrate laser module\n"
        "  User: Ada Lovelace (ID: 3)\n"
        "  Activity: Development (ID: 3)\n"
        "  Comment: Alignment\n\n"
    ),
    504: (
        "**Time Entry #504**\n"
        "  Hours: 1.5\n"
        "  Date: 2026-11-03\n"
        "  Project: CS Tasks (ID: 98)\n"
        "  Work Package: #101 Calibrate laser\n"
        "  User: Ada Lovelace (ID: 3)\n"
        "  Activity: Development (ID: 3)\n"
        "  Comment: Aligned the mirrors\n\n"
    ),
    505: (
        "**Time Entry #505**\n"
        "  Hours: 1.5\n"
        "  Date: 2026-11-03\n"
        "  Project: CS Tasks (ID: 98)\n"
        "  Work Package: #101 Calibrate laser module\n"
        "  User: Ada Lovelace (ID: 3)\n"
        "  Activity: Development (ID: 3)\n\n"
    ),
}
# Each list, with the total of its hours (a running timer counts as 0).
LISTS = {
    "the shapes": (
        [ENTRY, BARE, {**ENTRY, "id": 503, "hours": "PT20M"}],
        "1.8333333333333333",
    ),
    "line breaks": ([BROKEN, BLANK_COMMENT], "3.0"),
    "one": ([ENTRY], "1.5"),
}


@pytest.mark.parametrize("name", LISTS)
async def test_the_list_text(tool_text, name):
    """A whole list: its entries, their total and the footer that says the
    list is whole ("1 time entry" for one, #418)."""
    elements, total_hours = LISTS[name]
    count = len(elements)
    result = {"_embedded": {"elements": elements}, "count": count}
    text = await tool_text("list_time_entries", _Client(listed=result))
    noun = "time entry" if count == 1 else "time entries"
    assert text == (
        f"✅ **Found {count} {noun}:**\n\n"
        + "".join(LISTED[element["id"]] for element in elements)
        + f"**Total Hours**: {total_hours}\n\n"
        f"📄 **Pagination**: Showing 1-{count} of {count} {noun} total: the whole "
        "list\n"
    )


async def test_the_text_of_a_list_the_safety_limit_cut(tool_text):
    """More on the server than the client read: the warning says the total
    covers only the entries shown, and the footer gives the whole list's."""
    elements, total_hours = LISTS["the shapes"]
    result = {"_embedded": {"elements": elements}, "count": 3, "total": 7}
    text = await tool_text("list_time_entries", _Client(listed=result))
    assert text == (
        "✅ **Found 3 time entries:**\n\n"
        "⚠️ Showing 3 of 7 time entries: the list was cut at the safety limit. "
        "Totals below cover only the entries shown; narrow the filters.\n\n"
        + "".join(LISTED[element["id"]] for element in elements)
        + f"**Total Hours**: {total_hours}\n\n"
        "📄 **Pagination**: Showing 1-3 of 7 time entries total\n"
    )


async def test_the_text_of_an_empty_list(tool_text):
    result = {"_embedded": {"elements": []}, "count": 0}
    text = await tool_text("list_time_entries", _Client(listed=result))
    assert text == "No time entries found."


PAST_THE_END = Page(
    offset=41, count=0, total=3, total_exact=True, next_offset=None, truncated=False
)


@pytest.mark.parametrize(
    "page", [None, PAST_THE_END], ids=["empty list", "past the end"]
)
def test_an_empty_list_prints_its_notices(page):
    """time_entry_list sends no notice today; with no entries on the page, a
    notice would still follow the text, as it does after a list's entries."""
    result = time_entry_list({"count": 0, "total": 0, "_embedded": {"elements": []}})
    if page is not None:
        result = result.model_copy(update={"page": page})
    notice = Notice(code="example", field=None, message="Note.")
    noticed = result.model_copy(update={"notices": [notice]})
    assert render(noticed) == render(result) + "\n⚠️ Note.\n"


ACTIVITIES = [
    {"id": 7, "name": "Development", "default": True},
    {"id": 9, "name": "Testing", "default": False},
    # A name with line breaks, printed on one line (#423).
    {"id": 11, "name": "Code\r\nreview\n", "default": False},
]


@pytest.mark.parametrize(
    "arguments, scope",
    [
        ({"work_package_id": 101}, " for work package #101"),
        ({"work_package_id": 101, "project_id": 98}, " for work package #101"),
        ({"project_id": 98}, " in project #98"),
    ],
    ids=["work package", "both", "project"],
)
async def test_the_activities_text(tool_text, arguments, scope):
    """The activities, the default marked, and the footer that says the
    list is whole (#368)."""
    fake = _Client(activities=ACTIVITIES)
    text = await tool_text("list_time_entry_activities", fake, **arguments)
    assert text == (
        f"✅ **Time entry activities{scope}:**\n\n"
        "- **Development** (ID: 7) (default)\n"
        "- **Testing** (ID: 9)\n"
        "- **Code review** (ID: 11)\n\n"
        "📄 **Pagination**: Showing 1-3 of 3 time entry activities total: the "
        "whole list\n"
    )


async def test_the_text_of_one_activity(tool_text):
    """A list of one names it in the singular (#418)."""
    fake = _Client(activities=ACTIVITIES[:1])
    text = await tool_text("list_time_entry_activities", fake, project_id=98)
    assert text.endswith(
        "📄 **Pagination**: Showing 1-1 of 1 time entry activity total: the "
        "whole list\n"
    )


ENTRY_DATA = {
    "id": 501,
    "hours": 1.5,
    "ongoing": False,
    "spent_on": "2026-11-03",
    "project": {"id": 98, "name": "CS Tasks"},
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
            "ongoing": True,
            "spent_on": "2026-11-03",
            "project": {"id": 98, "name": "CS Tasks"},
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
        {**ENTRY, "_links": {**ENTRY["_links"], "project": {"href": None}}},
        {key: value for key, value in ENTRY.items() if key != "ongoing"},
    ],
    ids=["id only", "no date", "no user", "no project", "no ongoing"],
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


# --- what the parity check can't see -----------------------------------------------


async def test_a_running_timer_says_its_timer_is_running(tool_text):
    """An entry whose timer is running has null hours in the JSON: the text
    says so, where 1.x printed "Hours: 0.0", as for a 0-hour entry. The
    parity check skips nulls, so it can't see this; the total counts the
    entry as 0, as the JSON's does (#277 area 3)."""
    listed = {"_embedded": {"elements": [ENTRY, BARE]}}
    text = await tool_text("list_time_entries", _Client(listed=listed))
    assert "  Hours: none yet, its timer is running\n" in text
    assert "Hours: 0" not in text
    assert "**Total Hours**: 1.5\n" in text
    updated = await tool_text(
        "update_time_entry", _Client(result=BARE), time_entry_id=502, comment="x"
    )
    assert "**Hours**: none yet, its timer is running\n" in updated
    zero = await tool_text(
        "update_time_entry",
        _Client(result={**ENTRY, "hours": "PT0S"}),
        time_entry_id=501,
        comment="x",
    )
    assert "**Hours**: 0.0\n" in zero


@pytest.mark.parametrize(
    "hours, ongoing, shown",
    [
        ("PT1H30M", False, "1.5"),
        (None, True, "none yet, its timer is running"),
        # Neither is what OpenProject 15-18 send (a running timer has no
        # hours yet, a stopped one has them), but each reads as it is.
        ("PT1H30M", True, "1.5, its timer is running"),
        (None, False, "none"),
    ],
    ids=["stopped", "running", "running with hours", "no hours"],
)
async def test_the_hours_say_whether_the_timer_is_running(
    tool_text, hours, ongoing, shown
):
    """Whether the timer is running is published (``ongoing``, #258), so the
    text states it itself, not only through the hours that are null while it
    runs (ADR 0006)."""
    entry = {**ENTRY, "hours": hours, "ongoing": ongoing}
    listed = {"_embedded": {"elements": [entry]}}
    text = await tool_text("list_time_entries", _Client(listed=listed))
    assert f"  Hours: {shown}\n" in text
    written = await tool_text(
        "update_time_entry", _Client(result=entry), time_entry_id=501, comment="x"
    )
    assert f"**Hours**: {shown}\n" in written


@pytest.mark.parametrize(
    "hours, shown",
    [
        ("PT1H30M", "1.5"),
        ("PT2H", "2.0"),
        # 0.33 hours as OpenProject sends them: no float noise.
        ("PT19M48S", "0.33"),
        # 120 hours 20 minutes: every digit, not 120.33.
        ("P5DT20M", "120.33333333333333"),
    ],
)
async def test_a_write_gives_its_hours_to_every_digit(tool_text, hours, shown):
    """create_time_entry's and update_time_entry's Hours line gives the
    JSON's number, where 1.x rounded it to two decimals (#277 area 3)."""
    answer = {**ENTRY, "hours": hours}
    created = await tool_text(
        "create_time_entry",
        _Client(result=answer),
        work_package_id=101,
        hours=1.5,
        spent_on="2026-11-03",
        activity_id=3,
    )
    updated = await tool_text(
        "update_time_entry", _Client(result=answer), time_entry_id=501, comment="x"
    )
    assert f"**Hours**: {shown}\n" in created
    assert f"**Hours**: {shown}\n" in updated


async def test_a_write_names_an_undisclosed_work_package(tool_text):
    """A work package the API key can't see (17.6+) reads "hidden (a work
    package you can't see)", as versions word a hidden project, in a write's
    confirmation as in the list, where 1.x printed "Unknown" for it. The
    parity check can't see it: the reference has no value but nulls."""
    undisclosed = {"href": UNDISCLOSED, "title": "Undisclosed - not visible"}
    answer = {
        **ENTRY,
        "_links": {
            **ENTRY["_links"],
            "entity": undisclosed,
            "workPackage": undisclosed,
        },
    }
    for tool, arguments in (
        (
            "create_time_entry",
            {
                "work_package_id": 101,
                "hours": 1.5,
                "spent_on": "2026-11-03",
                "activity_id": 3,
            },
        ),
        ("update_time_entry", {"time_entry_id": 501, "comment": "x"}),
    ):
        text = await tool_text(tool, _Client(result=answer), **arguments)
        assert "**Work Package**: hidden (a work package you can't see)\n" in text
    listed = {"_embedded": {"elements": [answer]}}
    text = await tool_text("list_time_entries", _Client(listed=listed))
    assert "  Work Package: hidden (a work package you can't see)\n" in text


def test_a_hidden_user_or_activity_says_what_it_is():
    """A project, a user or an activity the API key can't see, a reference
    without ID or name as a hidden work package is, names what is hidden,
    as the work package's line does."""
    hidden = Ref(id=None, name=None)
    entry = TimeEntry(
        id=7801,
        hours=1.5,
        ongoing=False,
        spent_on=date(2026, 11, 3),
        project=hidden,
        work_package=hidden,
        user=hidden,
        activity=hidden,
        comment=None,
    )
    one = Page(
        offset=0, count=1, total=1, total_exact=True, next_offset=None, truncated=False
    )
    listed = render(TimeEntryList(items=[entry], total_hours=1.5, page=one, notices=[]))
    written = render(CreatedTimeEntry(**entry.model_dump()))
    for label, noun in (
        ("Project", "a project"),
        ("Work Package", "a work package"),
        ("User", "a user"),
        ("Activity", "an activity"),
    ):
        assert f"  {label}: hidden ({noun} you can't see)\n" in listed
        assert f"**{label}**: hidden ({noun} you can't see)\n" in written


async def test_a_write_names_what_its_links_name(tool_text):
    """A write's text names the work package, user and activity from the
    answer's links, with their IDs, where 1.x read what the answer embeds
    and printed nothing without it. OpenProject 15-18 embed what they link,
    under the same names, so the text is the same on every answer they
    send."""
    answer = {**ENTRY, "_embedded": {"activity": ENTRY["_embedded"]["activity"]}}
    text = await tool_text(
        "create_time_entry",
        _Client(result=answer),
        work_package_id=101,
        hours=1.5,
        spent_on="2026-11-03",
        activity_id=3,
    )
    assert "**Work Package**: #101 Calibrate laser module\n" in text
    assert "**Activity**: Development (ID: 3)\n" in text
    assert "**User**: Ada Lovelace (ID: 3)\n" in text
