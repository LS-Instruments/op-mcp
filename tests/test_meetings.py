"""The meeting tools (#661): what is coming up, on the agenda and decided.
Network-free.

What OpenProject's API gives depends on its version: the state, the
participants, the series and the agenda from 17.4, the outcomes and a series'
backlog from 17.6. A tool never shows a part it wasn't given as
an empty one.
"""

import copy
import json

import pytest
from fastmcp.exceptions import ToolError
from fixtures.hal import collection
from pydantic import ValidationError
from result_cases import VERSIONS, FakeClient, collections_of, load
from tool_args import validate_args

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.tools import meetings

NOT_FOUND = OpenProjectAPIError(404, "The requested resource could not be found.")
FORBIDDEN = OpenProjectAPIError(403, "Access denied.")
UNDISCLOSED = "urn:openproject-org:api:v3:undisclosed"
WITH_AGENDA = [version for version in VERSIONS if int(version) >= 17]
WITHOUT_AGENDA = [version for version in VERSIONS if int(version) < 17]


def _link(kind, number, title=None):
    return {"href": f"/api/v3/{kind}/{number}"} | ({"title": title} if title else {})


def _meeting(number=7, agenda=True, **changes):
    """A meeting as 17.4+ sends it, or as an older version (``agenda``
    False)."""
    links = {
        "project": _link("projects", 3, "Pump"),
        "author": _link("users", 4, "Ann Lee"),
    }
    meeting = {
        "id": number,
        "title": "Weekly",
        "startTime": "2027-01-07T09:00:00.000Z",
        "duration": 1.5,
        "location": "Room 1",
        "createdAt": "2026-12-01T09:00:00.000Z",
        "updatedAt": "2026-12-02T09:00:00.000Z",
        "_embedded": {"attachments": collection([])},
    }
    if agenda:
        meeting |= {"duration": "PT1H30M", "state": "open"}
        links |= {
            "participants": [_link("users", 5, "Bo Berg")],
            "agendaItems": {"href": f"/api/v3/meetings/{number}/agenda_items"},
        }
    return {**meeting, "_links": links, **changes}


def _item(number, section=1, *, outcomes=(), links=None, **changes):
    """An agenda item as 17.6+ sends it; ``outcomes`` None: as 17.4 does."""
    item = {
        "id": number,
        "itemType": "simple",
        "title": f"Topic {number}",
        "notes": {"raw": ""},
        "_links": {"section": _link("meeting_sections", section, "Later")}
        | (links or {}),
    }
    if outcomes is not None:
        item["_links"]["outcomes"] = []
        item["_embedded"] = {"outcomes": list(outcomes)}
    return {**item, **changes}


def _section(number, title="Status", **changes):
    return {"id": number, "title": title, "backlog": False, **changes}


class _Meetings:
    """Answers each call with the value given for it, or raises it."""

    def __init__(self, **answers):
        self.answers = {"test_connection": {"coreVersion": "17.5.1"}, **answers}
        self.calls = []

    def __getattr__(self, name):
        if name not in self.answers:
            raise AttributeError(name)

        async def call(*args, **kwargs):
            self.calls.append((name, args or tuple(kwargs.values())))
            answer = self.answers[name]
            if isinstance(answer, Exception):
                raise answer
            return copy.deepcopy(answer)

        return call

    def called(self, name):
        return [args for called, args in self.calls if called == name]


def _with(items=(), sections=(), **changes):
    return _Meetings(
        get_meeting=_meeting(**changes),
        get_meeting_agenda_items=collection(list(items)),
        get_meeting_sections=collection(list(sections)),
    )


def _recorded(version, **fixtures):
    bodies = {method: load(version, name) for method, name in fixtures.items()}
    assert None not in bodies.values(), (version, fixtures)
    server = {"coreVersion": f"{version}.1.0"}
    return FakeClient(bodies, {"test_connection": server}, collections_of(bodies))


async def _error(tool_text, tool, client, **arguments):
    with pytest.raises(ToolError) as caught:
        await tool_text(tool, client, **arguments)
    return str(caught.value)


# --- list_meetings ------------------------------------------------------------


async def test_the_upcoming_meetings_are_listed(call_tool):
    client = _Meetings(get_meetings=collection([_meeting()]))
    result = await call_tool("list_meetings", {"project_id": 3}, client)
    assert result.content[0].text == (
        "✅ **Meetings (upcoming):**\n\n"
        "- **Weekly** (ID: 7)\n"
        "  Starts: 2027-01-07T09:00:00.000Z (UTC) | Duration: 1.5 h (90 min) | "
        "State: open\n"
        "  Project: Pump (ID: 3)\n"
        "  Location: Room 1\n"
        "\n📄 **Pagination**: Showing 1-1 of 1 meeting total: the whole list\n"
    )
    data = result.structured_content
    assert data["timing"] == "upcoming" and data["notices"] == []
    assert data["items"][0] == {
        "id": 7,
        "title": "Weekly",
        "starts_at": "2027-01-07T09:00:00Z",
        "duration_hours": 1.5,
        "location": "Room 1",
        "state": "open",
        "project": {"id": 3, "name": "Pump"},
        "series": None,
    }
    assert client.called("test_connection") == []  # no notice names the server


@pytest.mark.parametrize(
    "timing, way", [("upcoming", "asc"), ("past", "desc"), ("all", "desc")]
)
async def test_the_nearest_meeting_comes_first(tool_text, timing, way):
    client = _Meetings(get_meetings=collection([_meeting()]))
    await tool_text("list_meetings", client, timing=timing, project_id=3)
    ((filters, sort_by, page, size),) = client.called("get_meetings")
    assert json.loads(sort_by) == [["start_time", way], ["id", way]]
    assert {"project_id": {"operator": "=", "values": ["3"]}} in json.loads(filters)
    assert (page, size) == (1, 20)


async def test_a_page_gives_the_next_offset(call_tool):
    client = _Meetings(get_meetings=collection([_meeting(1), _meeting(2)], total=5))
    result = await call_tool("list_meetings", {"offset": 2, "page_size": 2}, client)
    assert "Showing 3-4 of 5 meetings total" in result.content[0].text
    assert result.structured_content["page"]["next_offset"] == 4


async def test_an_empty_list_says_what_may_be_hidden(call_tool):
    client = _Meetings(get_meetings=collection([]), get_project={"id": 3})
    result = await call_tool("list_meetings", {"project_id": 3}, client)
    text = result.content[0].text
    assert text.startswith("✅ No meetings found (upcoming).\n")
    assert "Meetings module is off" in text and '"View meetings"' in text
    codes = [notice["code"] for notice in result.structured_content["notices"]]
    assert codes == ["meetings_may_be_hidden"]


async def test_an_unknown_project_is_not_found(tool_text):
    """OpenProject answers it with an empty list, as a project without
    meetings."""
    client = _Meetings(get_meetings=collection([]), get_project=NOT_FOUND)
    text = await _error(tool_text, "list_meetings", client, project_id=99)
    assert text.startswith("Not found: Failed to list meetings: ")


async def test_a_line_break_in_a_title_cannot_read_as_another_meeting(tool_text):
    odd = _meeting(title="One\n- **Two** (ID: 9)", location="Here\nthere")
    text = await tool_text("list_meetings", _Meetings(get_meetings=collection([odd])))
    assert '- **"One - **Two** (ID: 9)"** (ID: 7)\n' in text
    assert "  Location: Here there\n" in text


async def test_a_date_of_a_series_names_it(call_tool):
    meeting = _meeting()
    meeting["_links"]["recurringMeeting"] = _link("recurring_meetings", 8)
    client = _Meetings(get_meetings=collection([meeting]))
    result = await call_tool("list_meetings", {}, client)
    assert "Project: Pump (ID: 3) | Series: #8\n" in result.content[0].text
    assert result.structured_content["items"][0]["series"] == {"id": 8, "name": None}


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("timing", ["all", "upcoming", "past"])
async def test_recorded_lists(call_tool, version, timing):
    fixture = "meetings_collection" + ("" if timing == "all" else f"_{timing}")
    client = _recorded(version, get_meetings=fixture)
    result = await call_tool("list_meetings", {"timing": timing}, client)
    data, text = result.structured_content, result.content[0].text
    titles = [item["title"] for item in data["items"]]
    assert ("Contract weekly" in titles) is (timing != "past")
    assert ("Contract kick-off" in titles) is (timing != "upcoming")
    assert "Contract cancelled" not in titles
    assert all(item["duration_hours"] for item in data["items"])
    starts = [item["starts_at"] for item in data["items"]]
    assert starts == sorted(starts, reverse=timing != "upcoming")
    states = {item["state"] for item in data["items"]}
    codes = [notice["code"] for notice in data["notices"]]
    if version in WITH_AGENDA:
        assert None not in states and codes == []
    else:
        assert states == {None} and codes == ["not_given_by_version"]
        assert "doesn't say a meeting's state or its series" in text


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("why", ["no_permission", "module_off", "unknown_project"])
async def test_hidden_meetings_are_an_empty_list(call_tool, version, why):
    client = _recorded(version, get_meetings=f"meetings_collection_{why}")
    result = await call_tool("list_meetings", {"timing": "all"}, client)
    assert result.structured_content["items"] == []
    assert "leaves meetings out without a word" in result.content[0].text


# --- get_meeting --------------------------------------------------------------

FULL = {
    "sections": [
        _section(1),
        _section(2, None),
        _section(3, "Agenda backlog", backlog=True),
    ],
    "items": [
        _item(
            11,
            notes={"raw": "Compare:\n\n- labour\n- parts"},
            durationInMinutes=10,
            links={"presenter": _link("users", 5, "Bo Berg")},
            outcomes=[
                {
                    "id": 21,
                    "kind": "decision",
                    "notes": {"raw": "Buy two:\none in May"},
                    "_links": {},
                },
                {
                    "id": 22,
                    "kind": "work_package",
                    "notes": None,
                    "_links": {"workPackage": _link("work_packages", 31, "Order")},
                },
            ],
        ),
        _item(
            12,
            itemType="work_package",
            title=None,
            links={"workPackage": {"href": UNDISCLOSED, "title": "Undisclosed"}},
        ),
        _item(13, itemType="work_package", title=None),
        _item(14, 2),
        _item(15, 3),
    ],
}


async def test_the_agenda_reads_in_order(tool_text):
    text = await tool_text("get_meeting", _with(**FULL), meeting_id=7)
    assert text == (
        "✅ **Meeting #7: Weekly**\n\n"
        "**Starts**: 2027-01-07T09:00:00.000Z (UTC)\n"
        "**Duration**: 1.5 h (90 min)\n"
        "**Location**: Room 1\n"
        "**State**: open\n"
        "**Project**: Pump (ID: 3)\n"
        "**Series**: none, a single meeting\n"
        "**Author**: Ann Lee (ID: 4)\n"
        "**Created**: 2026-12-01T09:00:00.000Z\n"
        "**Updated**: 2026-12-02T09:00:00.000Z\n"
        "**Participants** (1):\n"
        "- Bo Berg (ID: 5)\n"
        "**Attachments**: none\n\n"
        "## Agenda (4 items, plus 1 in the backlog)\n\n"
        "### Section #1: Status (3 items)\n\n"
        "- Item #11: **Topic 11**\n"
        "  Kind: simple | Duration: 0.16666666666666666 h (10 min) | "
        "Presenter: Bo Berg (ID: 5)\n"
        "  Notes:\n"
        "    | Compare:\n"
        "    |\n"
        "    | - labour\n"
        "    | - parts\n"
        "  Outcomes:\n"
        "  - Outcome #21: decision\n"
        "    | Buy two:\n"
        "    | one in May\n"
        "  - Outcome #22: work_package\n"
        "    Work package: Order (ID: 31)\n"
        "- Item #12\n"
        "  Kind: work_package\n"
        "  Work package: hidden (a work package you can't see)\n"
        "  Outcomes: none\n"
        "- Item #13\n"
        "  Kind: work_package\n"
        "  Work package: deleted\n"
        "  Outcomes: none\n\n"
        "### Section #2: (no title) (1 item)\n\n"
        "- Item #14: **Topic 14**\n"
        "  Kind: simple\n"
        "  Outcomes: none\n\n"
        "### Section #3: Agenda backlog (1 item)\n"
        "Backlog: topics kept for later, not on this meeting's agenda.\n\n"
        "- Item #15: **Topic 15**\n"
        "  Kind: simple\n"
        "  Outcomes: none\n"
    )


async def test_the_agenda_as_data(call_tool):
    result = await call_tool("get_meeting", {"meeting_id": 7}, _with(**FULL))
    agenda = result.structured_content["agenda"]
    assert (agenda["total_items"], agenda["next_offset"]) == (5, None)
    first, hidden, deleted = agenda["sections"][0]["items"]
    assert first["notes"] == "Compare:\n\n- labour\n- parts"
    assert first["duration_hours"] == pytest.approx(1 / 6)
    assert [o["kind"] for o in first["outcomes"]] == ["decision", "work_package"]
    assert first["outcomes"][1]["work_package"] == {"id": 31, "name": "Order"}
    assert hidden["work_package"] == {"id": None, "name": None}
    assert deleted["work_package"] is None and deleted["kind"] == "work_package"
    assert [s["backlog"] for s in agenda["sections"]] == [False, False, True]


def _item_ids(result):
    sections = result.structured_content["agenda"]["sections"]
    return [[item["id"] for item in section["items"]] for section in sections]


async def test_a_long_agenda_comes_in_pages_across_its_sections(call_tool):
    pages, offset = [], 0
    while offset is not None:
        arguments = {"meeting_id": 7, "offset": offset, "page_size": 2}
        result = await call_tool("get_meeting", arguments, _with(**FULL))
        pages.append(_item_ids(result))
        text = result.content[0].text
        assert "of 5 items in all, the backlog's included, from offset" in text
        following = result.structured_content["agenda"]["next_offset"]
        assert (f"Use `offset={following}`" in text) is (following is not None)
        offset = following
    assert pages == [[[11, 12], [], []], [[13], [14], []], [[], [], [15]]]


async def test_a_page_past_the_end_of_the_agenda_says_so(tool_text):
    text = await tool_text("get_meeting", _with(**FULL), meeting_id=7, offset=50)
    assert "0 of 5 items in all, the backlog's included, from offset 50 on" in text
    assert "which is past the end" in text
    assert "### Section #1: Status (3 items, none of them on this page)" in text


async def test_an_agenda_without_sections_is_empty(tool_text):
    text = await tool_text("get_meeting", _with(), meeting_id=7)
    assert text.endswith("**Agenda**: empty\n") and "⚠️" not in text
    text = await tool_text("get_meeting", _with(), meeting_id=7, offset=5)
    assert "from offset 5 on, which is past the end" in text


async def test_an_older_version_never_shows_a_missing_agenda_as_empty(call_tool):
    client = _Meetings(
        get_meeting=_meeting(agenda=False),
        test_connection={"coreVersion": "16.6.10"},
    )
    result = await call_tool("get_meeting", {"meeting_id": 7}, client)
    text, data = result.content[0].text, result.structured_content
    for part in ("State", "Series", "Participants", "Agenda and outcomes"):
        assert f"**{part}**: not given by this OpenProject\n" in text
    assert "OpenProject 16.6.10 doesn't give a meeting's agenda" in text
    assert "OpenProject 17.4 and later give them (the outcomes from 17.6 on)" in text
    assert data["agenda"] is data["participants"] is data["state"] is None
    assert data["duration_hours"] == 1.5
    assert [call for call, _ in client.calls] == ["get_meeting", "test_connection"]


async def test_17_4_gives_no_outcomes_and_does_not_list_the_backlog(call_tool):
    """The backlog's item comes, its section doesn't: it is shown last, as the
    backlog, under the title its link has; every listed section isn't it."""
    section = {"id": 1, "title": "Status"}
    client = _with([_item(11, outcomes=None), _item(12, 9, outcomes=None)], [section])
    result = await call_tool("get_meeting", {"meeting_id": 7}, client)
    text = result.content[0].text
    assert _item_ids(result) == [[11], [12]]
    assert "### Section #9: Later (1 item)\n" in text
    assert "## Agenda (1 item, plus 1 in the backlog)\n" in text
    assert text.count("Backlog: topics kept for later") == 1
    assert "Whether this is the backlog" not in text
    assert "  Outcomes: not given by this OpenProject\n" in text
    assert "Outcomes: none" not in text
    assert "OpenProject 17.5.1 doesn't give the outcomes" in text
    first, later = result.structured_content["agenda"]["sections"]
    assert first["backlog"] is False and later["backlog"] is True
    assert first["items"][0]["outcomes"] is None


SERIES = {"recurringMeeting": _link("recurring_meetings", 8, "Weekly")}


@pytest.mark.parametrize(
    "links, template, flagged, noted",
    [
        (SERIES, False, False, True),
        (SERIES, False, True, False),
        (SERIES, True, False, False),
        ({}, False, False, False),
    ],
    ids=["17.5 date", "17.6 date", "17.5 template", "17.5 single"],
)
async def test_a_series_backlog_that_is_not_given_is_said(
    call_tool, links, template, flagged, noted
):
    """17.4 and 17.5 send neither the section nor the items of the backlog a
    series keeps for its meetings."""
    section = _section(1) if flagged else {"id": 1, "title": "Status"}
    client = _with(sections=[section], template=template)
    client.answers["get_meeting"]["_links"] |= links
    result = await call_tool("get_meeting", {"meeting_id": 7}, client)
    codes = [notice["code"] for notice in result.structured_content["notices"]]
    assert ("series_backlog_not_given_by_version" in codes) is noted
    message = "OpenProject 17.5.1 doesn't give the backlog of a series"
    assert (message in result.content[0].text) is noted


async def test_a_section_added_while_reading_is_not_called_the_backlog(call_tool):
    """From 17.6 on the backlog is listed, so an unlisted section is new."""
    client = _with([_item(11), _item(12, 9)], [_section(1)])
    result = await call_tool("get_meeting", {"meeting_id": 7}, client)
    text = result.content[0].text
    first, new = result.structured_content["agenda"]["sections"]
    assert first["backlog"] is False and new["backlog"] is None
    assert "Whether this is the backlog is unknown" in text
    assert "## Agenda (2 items)\n" in text


async def test_notes_cannot_read_as_another_item(tool_text):
    notes = "x\n- Item #99: **Fake**\r\n### Section #98\u2028- Outcome #97"
    client = _with([_item(11, notes={"raw": notes})], [_section(1)])
    text = await tool_text("get_meeting", client, meeting_id=7)
    lines = text.splitlines()
    for fake in ("- Item #99: **Fake**", "### Section #98", "- Outcome #97"):
        assert f"    | {fake}" in lines and fake not in lines


async def test_a_template_says_that_it_is_one(tool_text):
    client = _with(template=True, startTime=None)
    text = await tool_text("get_meeting", client, meeting_id=7)
    assert "**Starts**: not set\n" in text and "This is a template" in text


async def test_a_missing_meeting_says_what_it_can_be(tool_text):
    client = _Meetings(get_meeting=NOT_FOUND)
    text = await _error(tool_text, "get_meeting", client, meeting_id=7)
    assert text.startswith("Not found: Failed to get meeting #7: ")
    assert "doesn't exist or was cancelled" in text and '"View meetings"' in text


@pytest.mark.parametrize(
    "failing", ["get_meeting_agenda_items", "get_meeting_sections"]
)
@pytest.mark.parametrize(
    "error, category", [(FORBIDDEN, "Access denied"), (NOT_FOUND, "Not found")]
)
async def test_a_refused_agenda_is_an_error(tool_text, failing, error, category):
    """Never a meeting with a part left out in silence."""
    client = _with(**FULL)
    client.answers[failing] = error
    text = await _error(tool_text, "get_meeting", client, meeting_id=7)
    assert text.startswith(f"{category}: Failed to get meeting #7: ")


@pytest.mark.parametrize("version", WITH_AGENDA)
async def test_a_recorded_agenda(call_tool, version):
    client = _recorded(
        version,
        get_meeting="meeting",
        get_meeting_agenda_items="meeting_agenda_items",
        get_meeting_sections="meeting_sections",
    )
    result = await call_tool("get_meeting", {"meeting_id": 1}, client)
    data, text = result.structured_content, result.content[0].text
    assert data["state"] == "in_progress" and data["notices"] == []
    assert len(data["participants"]) == 2
    assert [file["file_name"] for file in data["attachments"]] == [
        "contract-minutes.txt"
    ]
    status, other, backlog = data["agenda"]["sections"]
    assert (status["title"], other["title"]) == (
        "Contract status",
        "Contract any other business",
    )
    assert backlog["backlog"] is True and other["items"] == []
    assert [item["title"] for item in backlog["items"]] == ["Contract later topic"]
    budget, shown, _, deleted = status["items"]
    assert budget["title"] == "Contract budget" and budget["duration_hours"] == 0.25
    assert budget["presenter"]["id"]
    assert shown["work_package"]["name"] == "Contract pump test"
    assert deleted["work_package"] is None
    assert [outcome["kind"] for outcome in budget["outcomes"]] == [
        "decision",
        "work_package",
        "work_package",
    ]
    assert "    | Contract decision:\n    | buy two\n" in text
    assert "Work package: deleted\n" in text


@pytest.mark.parametrize("version", WITH_AGENDA)
async def test_a_recorded_agenda_hides_a_work_package_the_key_cannot_see(
    call_tool, version
):
    client = _recorded(
        version,
        get_meeting="meeting",
        get_meeting_agenda_items="meeting_agenda_items_as_reader",
        get_meeting_sections="meeting_sections",
    )
    result = await call_tool("get_meeting", {"meeting_id": 1}, client)
    text = result.content[0].text
    assert text.count("Work package: hidden (a work package you can't see)\n") == 2
    assert "Contract hidden work" not in text
    assert "Contract hidden work" not in json.dumps(result.structured_content)


@pytest.mark.parametrize("version", WITHOUT_AGENDA)
async def test_a_recorded_meeting_of_an_older_version(call_tool, version):
    client = _recorded(version, get_meeting="meeting")
    result = await call_tool("get_meeting", {"meeting_id": 1}, client)
    data = result.structured_content
    assert data["title"] == "Contract weekly" and data["duration_hours"] == 1.5
    assert data["location"] == "Room 4, first floor" and data["attachments"]
    assert data["agenda"] is None and "agenda" in data["notices"][0]["message"]


@pytest.mark.parametrize("version", WITHOUT_AGENDA)
async def test_an_older_version_still_gives_a_cancelled_meeting(tool_text, version):
    """Without its state, so the answer says that it may be cancelled; from
    17.4 on it is Not found."""
    client = _recorded(version, get_meeting="meeting_cancelled")
    text = await tool_text("get_meeting", client, meeting_id=1)
    assert "It may even have been cancelled: list_meetings leaves cancelled" in text


@pytest.mark.parametrize("version", WITH_AGENDA)
async def test_a_recorded_series(call_tool, version):
    parts = {
        "get_meeting_agenda_items": "meeting_in_series_agenda_items",
        "get_meeting_sections": "meeting_in_series_sections",
    }
    date = _recorded(version, get_meeting="meeting_in_series", **parts)
    result = await call_tool("get_meeting", {"meeting_id": 1}, date)
    series = result.structured_content["series"]
    assert series["id"] and f"**Series**: #{series['id']}\n" in result.content[0].text
    template = _recorded(version, get_meeting="meeting_series_template", **parts)
    result = await call_tool("get_meeting", {"meeting_id": 1}, template)
    codes = [notice["code"] for notice in result.structured_content["notices"]]
    assert codes == ["meeting_template"]


# --- arguments ----------------------------------------------------------------


@pytest.mark.parametrize(
    "tool, arguments",
    [
        (meetings.list_meetings, {"project_id": 0}),
        (meetings.list_meetings, {"timing": "next"}),
        (meetings.list_meetings, {"page_size": 101}),
        (meetings.get_meeting, {}),
        (meetings.get_meeting, {"meeting_id": 0}),
        (meetings.get_meeting, {"meeting_id": 1, "offset": -1}),
        (meetings.get_meeting, {"meeting_id": 1, "page_size": 0}),
    ],
)
def test_wrong_arguments_are_refused(tool, arguments):
    with pytest.raises(ValidationError):
        validate_args(tool, **arguments)
