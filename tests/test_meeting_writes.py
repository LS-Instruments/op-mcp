"""The tools that write meetings (#661): creating and changing one, filling its
agenda and recording outcomes. Network-free.

What they hold on to: nobody is e-mailed unasked, and the answer says whether
people are; nothing is lost without a word; a write whose answer is lost never
reads as not done; and OpenProject's refusals say what to do.
"""

import copy
import json

import pytest
from fastmcp.exceptions import ToolError
from fixtures.hal import collection
from pydantic import ValidationError
from result_cases import FIXTURES
from test_meetings import SERIES, _item, _link, _meeting, _section
from tool_args import validate_args

from openproject_mcp.api.errors import (
    Conflict,
    NotFound,
    OpenProjectAPIError,
    ServerError,
    TransportError,
)
from openproject_mcp.api.errors import ValidationError as Refused
from openproject_mcp.tools import meetings

MISSING = NotFound(404, "The requested resource could not be found.")
LOST = TransportError(0, "The connection was closed.")
BO, CY = _link("users", 5, "Bo Berg"), _link("users", 6, "Cy Dahl")
WRITES = ("create", "update", "delete")


def _stored(**changes):
    """A meeting on 17.6+, with its notifications off."""
    links = changes.pop("links", {})
    meeting = _meeting(lockVersion=3, notify=False, **changes)
    meeting["_links"] |= links
    return meeting


def _placed(number=11, section=1, **changes):
    """An agenda item with the links a write's answer has."""
    links = {"meeting": _link("meetings", 7, "Weekly")} | changes.pop("links", {})
    href = f"/api/v3/meeting_agenda_items/{number}"
    links["self"] = {"href": href}
    return _item(number, section, links=links, lockVersion=2, **changes)


def _placed_section(number=1, title="Status", nested=False, **changes):
    path = "meetings/7/sections" if nested else "meeting_sections"
    links = {"self": _link(path, number), "meeting": _link("meetings", 7, "Weekly")}
    section = _section(number, title, _links=links, **changes)
    if nested:
        del section["backlog"]
    return section


class _Server:
    """Answers each call with the value given for it, raises it, or calls it
    with the arguments; a meeting's PATCH answers the meeting changed."""

    def __init__(self, meeting=None, **answers):
        self.answers = {
            "get_meeting": meeting or _stored(),
            "get_meeting_sections": collection([_placed_section()]),
            "get_meeting_agenda_items": collection([_placed()]),
            "get_meeting_section": _placed_section(),
            "get_meeting_agenda_item": _placed(),
            "get_project": {"id": 3},
            "test_connection": {"coreVersion": "18.0.3"},
            "update_meeting": self._patched,
            "delete_meeting": True,
            "delete_meeting_section": True,
            "delete_meeting_agenda_item": True,
            **answers,
        }
        self.calls = []

    @staticmethod
    def _patched(current, payload):
        changed = {k: v for k, v in payload.items() if k != "_links"}
        links = current["_links"] | payload.get("_links", {})
        return {**current, **changed, "_links": links}

    def __getattr__(self, name):
        if name.startswith("_") or name not in self.answers:
            raise AttributeError(name)

        async def call(*args):
            self.calls.append((name, args))
            answer = self.answers[name]
            if isinstance(answer, list):
                answer = answer.pop(0)
            if callable(answer):
                answer = answer(*args)
            if isinstance(answer, Exception):
                raise answer
            return copy.deepcopy(answer)

        return call

    def sent(self, name):
        return [args for called, args in self.calls if called == name]

    @property
    def writes(self):
        return [name for name, _ in self.calls if name.startswith(WRITES)]


@pytest.fixture
def error(tool_text):
    async def call(tool, server, **arguments):
        with pytest.raises(ToolError) as caught:
            await tool_text(tool, server, **arguments)
        return str(caught.value)

    return call


# --- create_meeting -----------------------------------------------------------

NEW = {"project_id": 3, "title": "Weekly", "starts_at": "2027-01-07T10:00:00+01:00"}


async def test_a_new_meeting_invites_nobody(call_tool):
    server = _Server(create_meeting=_stored(state="draft"))
    arguments = {
        **NEW,
        "duration_hours": 1.5,
        "location": "Room 1",
        "participant_ids": [5, 6, 5],
    }
    result = await call_tool("create_meeting", arguments, server)
    assert server.sent("create_meeting") == [
        (
            {
                "title": "Weekly",
                "startTime": "2027-01-07T10:00:00+01:00",
                "duration": "PT90M",
                "notify": False,
                "location": "Room 1",
                "_links": {
                    "project": {"href": "/api/v3/projects/3"},
                    "participants": [
                        {"href": "/api/v3/users/5"},
                        {"href": "/api/v3/users/6"},
                    ],
                },
            },
        )
    ]
    text = result.content[0].text
    assert text.startswith("✅ Meeting #7 created\n")
    assert "**State**: draft\n" in text
    assert "**Notifications**: off, nobody was e-mailed\n" in text
    assert result.structured_content["notify"] is False


async def test_a_meeting_needs_little(tool_text):
    server = _Server(create_meeting=_stored(state="draft"))
    await tool_text("create_meeting", server, **NEW)
    ((payload,),) = server.sent("create_meeting")
    assert payload["duration"] == "PT60M" and "location" not in payload
    assert list(payload["_links"]) == ["project"]  # OpenProject adds the key's user


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"starts_at": "2027-01-07T10:00:00"}, "has no offset from UTC"),
        ({"duration_hours": 0.333}, "is not a whole number of minutes"),
    ],
)
async def test_a_time_op_mcp_would_have_to_guess_is_refused(error, changes, why):
    server = _Server()
    text = await error("create_meeting", server, **NEW | changes)
    assert text.startswith("Invalid input: ") and why in text
    assert server.writes == []


def test_an_empty_list_of_participants_is_refused():
    """OpenProject would ignore it without a word."""
    for tool, given in (
        (meetings.create_meeting, NEW),
        (meetings.update_meeting, {"meeting_id": 7}),
    ):
        with pytest.raises(ValidationError):
            validate_args(tool, **given, participant_ids=[])


def test_a_meeting_cannot_be_cancelled_by_its_state():
    with pytest.raises(ValidationError):
        validate_args(meetings.update_meeting, meeting_id=7, state="cancelled")


async def test_an_unknown_project_is_not_found(error):
    server = _Server(get_project=MISSING)
    assert (await error("create_meeting", server, **NEW)).startswith("Not found: ")
    assert server.writes == []


# --- update_meeting -----------------------------------------------------------


async def test_only_what_is_given_is_changed(call_tool):
    server = _Server()
    arguments = {"meeting_id": 7, "title": "New", "location": ""}
    result = await call_tool("update_meeting", arguments, server)
    ((current, payload),) = server.sent("update_meeting")
    assert current["lockVersion"] == 3
    assert payload == {"title": "New", "location": None}
    text = result.content[0].text
    assert "**Title**: New\n" in text and "**Location**: not set\n" in text
    assert "**Taken off the participants**: none\n" in text
    assert "⚠️" not in text


async def test_an_update_needs_a_change(error):
    server = _Server()
    text = await error("update_meeting", server, meeting_id=7)
    assert text.startswith("Invalid input: ") and "participant_ids" in text
    assert server.writes == []


async def test_new_participants_replace_the_list_and_the_answer_names_who_left(
    call_tool,
):
    server = _Server(_stored(links={"participants": [BO, CY]}))
    arguments = {"meeting_id": 7, "participant_ids": [6]}
    server.answers["update_meeting"] = _stored(links={"participants": [CY]})
    result = await call_tool("update_meeting", arguments, server)
    ((_, payload),) = server.sent("update_meeting")
    assert payload == {"_links": {"participants": [{"href": "/api/v3/users/6"}]}}
    data = result.structured_content
    assert data["participants"] == [{"id": 6, "name": "Cy Dahl"}]
    assert data["removed_participants"] == [{"id": 5, "name": "Bo Berg"}]
    assert data["notices"] == []


async def test_an_answer_with_other_participants_is_read_again(call_tool):
    before, after = _stored(), _stored(links={"participants": [CY]})
    server = _Server(get_meeting=[before, after], update_meeting=before)
    arguments = {"meeting_id": 7, "participant_ids": [6]}
    result = await call_tool("update_meeting", arguments, server)
    assert result.structured_content["participants"][0]["id"] == 6
    assert result.structured_content["notices"] == []

    server = _Server(update_meeting=before)
    result = await call_tool("update_meeting", arguments, server)
    (notice,) = result.structured_content["notices"]
    assert notice["code"] == "participants_differ"
    assert notice["message"] in result.content[0].text


def _older(version="17.5.1", **changes):
    """A server of 17.4 or 17.5, whose sections don't say "backlog"."""
    sections = collection([_placed_section(nested=True)])
    server = {"coreVersion": version}
    return _Server(get_meeting_sections=sections, test_connection=server, **changes)


async def test_a_version_that_only_adds_participants_refuses_to_take_one_off(error):
    server = _older()
    text = await error("update_meeting", server, meeting_id=7, participant_ids=[6])
    assert text.startswith("Unavailable: ") and "Nothing was changed" in text
    assert "17.5.1" in text and server.writes == []


async def test_a_version_that_only_adds_participants_gets_the_new_ones(tool_text):
    server = _older(update_meeting=_stored(links={"participants": [BO, CY]}))
    text = await tool_text(
        "update_meeting", server, meeting_id=7, participant_ids=[5, 6]
    )
    ((_, payload),) = server.sent("update_meeting")
    assert payload == {"_links": {"participants": [{"href": "/api/v3/users/6"}]}}
    assert "**Participants** (2)" in text


def _offering(*paths):
    """What the API's description says, which every key can read, on a server
    that hides its version from the key; the meeting has no section."""
    base = ("/api/v3/meetings/{id}/agenda_items", *paths)
    return {
        "get_api_spec": {"paths": dict.fromkeys(base, {})},
        "test_connection": {},
        "get_meeting_sections": collection([]),
    }


async def test_a_hidden_version_that_only_adds_participants(tool_text, error):
    """17.4 and 17.5 would store Bo and Cy twice."""
    both = _stored(links={"participants": [BO, CY]})
    server = _Server(both, **_offering())
    text = await error("update_meeting", server, meeting_id=7, participant_ids=[6])
    assert text.startswith("Unavailable: ") and server.writes == []
    await tool_text("update_meeting", server, meeting_id=7, participant_ids=[5, 6, 7])
    ((_, payload),) = server.sent("update_meeting")
    assert payload == {"_links": {"participants": [{"href": "/api/v3/users/7"}]}}


async def test_a_hidden_version_that_replaces_participants(tool_text):
    both = _stored(links={"participants": [BO, CY]})
    server = _Server(both, **_offering("/api/v3/meeting_outcomes"))
    await tool_text("update_meeting", server, meeting_id=7, participant_ids=[6, 7])
    ((_, payload),) = server.sent("update_meeting")
    hrefs = [link["href"] for link in payload["_links"]["participants"]]
    assert hrefs == ["/api/v3/users/6", "/api/v3/users/7"]


async def test_a_server_that_tells_nothing_gets_no_new_participants(error):
    server = _Server(test_connection={})
    text = await error("update_meeting", server, meeting_id=7, participant_ids=[6])
    assert text.startswith("Unavailable: ") and "Nothing was changed" in text
    assert server.writes == []


@pytest.mark.parametrize("href", [None, "urn:openproject-org:api:v3:undisclosed"])
async def test_a_participant_the_key_cannot_see_is_not_dropped(error, href):
    server = _Server(_stored(links={"participants": [BO, {"href": href}]}))
    text = await error("update_meeting", server, meeting_id=7, participant_ids=[5, 6])
    assert "hidden" in text and "Nothing was changed" in text
    assert server.writes == []


async def test_a_participant_stored_twice_is_seen(call_tool):
    twice = _stored(links={"participants": [BO, BO, CY]})
    server = _Server(get_meeting=[_stored(), twice], update_meeting=twice)
    arguments = {"meeting_id": 7, "participant_ids": [5, 6]}
    result = await call_tool("update_meeting", arguments, server)
    codes = [notice["code"] for notice in result.structured_content["notices"]]
    assert codes == ["participants_differ"]


async def test_a_new_meeting_without_someone_asked_for_says_so(call_tool):
    server = _Server(create_meeting=_stored(state="draft"))
    result = await call_tool(
        "create_meeting", {**NEW, "participant_ids": [5, 6]}, server
    )
    (notice,) = result.structured_content["notices"]
    assert notice["code"] == "participants_differ"
    assert notice["message"] in result.content[0].text


async def test_a_refused_create_names_both_causes(error):
    server = _Server(create_meeting=OpenProjectAPIError(403, "Not authorized."))
    text = await error("create_meeting", server, **NEW)
    assert text.startswith("Access denied: ")
    assert "Meetings module" in text and '"Create meetings" permission' in text
    server = _Server(create_meeting=OpenProjectAPIError(401, "Unauthenticated."))
    assert "Meetings module" not in await error("create_meeting", server, **NEW)


@pytest.mark.parametrize("answer", [{}, {"id": 7}], ids=["empty", "unreadable"])
async def test_the_earlier_participants_are_never_lost(error, answer):
    server = _Server(update_meeting=answer)
    if answer:
        server.answers["get_meeting"] = [_stored(), LOST]
    text = await error("update_meeting", server, meeting_id=7, participant_ids=[6])
    assert text.startswith("Internal error: ")
    assert '{"participant_ids": [5]}' in text and "before retrying" in text


async def test_without_a_section_the_version_tells(tool_text, error):
    server = _older()
    server.answers["get_meeting_sections"] = collection([])
    text = await error("update_meeting", server, meeting_id=7, participant_ids=[6])
    assert text.startswith("Unavailable: ")
    server = _older(version="17.6.0")
    server.answers["get_meeting_sections"] = collection([])
    await tool_text("update_meeting", server, meeting_id=7, participant_ids=[6])


MAILED = [
    {"title": "New"},
    {"starts_at": "2027-01-08T10:00:00Z"},
    {"duration_hours": 2},
    {"location": "Room 2"},
    {"participant_ids": [6]},
]


@pytest.mark.parametrize("change", MAILED, ids=lambda change: next(iter(change)))
async def test_a_change_that_would_mail_people_asks_first(error, tool_text, change):
    server = _Server(_stored() | {"notify": True})
    text = await error("update_meeting", server, meeting_id=7, **change)
    assert text.startswith("Invalid input: ") and "Nothing was changed" in text
    assert "notify=true" in text and "notify=false" in text
    assert server.writes == []
    # Asked for: the notifications stay on. Not wanted: off, in the same request.
    for notify in (True, False):
        server.calls.clear()
        text = await tool_text(
            "update_meeting", server, meeting_id=7, notify=notify, **change
        )
        ((_, payload),) = server.sent("update_meeting")
        assert payload.get("notify") is (None if notify else False)
        said = "on, OpenProject e-mails the" if notify else "off, nobody was e-mailed"
        assert f"**Notifications**: {said}" in text


@pytest.mark.parametrize("state", ["open", "in_progress"])
async def test_opening_a_draft_with_notifications_on_asks_first(error, state):
    server = _Server(_stored(state="draft") | {"notify": True})
    text = await error("update_meeting", server, meeting_id=7, state=state)
    assert "Nothing was changed" in text and server.writes == []


async def test_a_state_that_mails_nobody_needs_no_answer(tool_text):
    server = _Server(_stored(state="open") | {"notify": True})
    text = await tool_text("update_meeting", server, meeting_id=7, state="closed")
    assert "**State**: closed\n" in text


@pytest.mark.parametrize(
    ("version", "said"),
    [
        ("18.0.3", None),
        ("17.8.0", None),
        ("17.7.2", "OpenProject 17.7.2 sends none for a meeting changed through"),
        (None, "OpenProject may not have sent any: before 17.8"),
    ],
)
async def test_the_answer_says_whether_to_count_on_invitations(
    call_tool, version, said
):
    known = {"coreVersion": version} if version else {}
    server = _Server(_stored(state="draft"), test_connection=known)
    arguments = {"meeting_id": 7, "state": "open", "notify": True}
    result = await call_tool("update_meeting", arguments, server)
    ((_, payload),) = server.sent("update_meeting")
    assert payload == {"state": "open", "notify": True}
    notices = result.structured_content["notices"]
    assert [n["code"] for n in notices] == (["invitations_not_sent"] if said else [])
    assert said is None or said in result.content[0].text


async def test_a_closed_meeting_must_be_reopened_first(error, tool_text):
    server = _Server(_stored(state="closed"))
    for change in ({"title": "x"}, {"title": "x", "state": "open"}, {"notify": True}):
        text = await error("update_meeting", server, meeting_id=7, **change)
        assert "is closed" in text and "state alone" in text
    assert server.writes == []
    text = await tool_text("update_meeting", server, meeting_id=7, state="open")
    assert "**State**: open\n" in text


# --- a date of a series -------------------------------------------------------


@pytest.mark.parametrize("on", [True, False])
async def test_a_date_goes_by_its_series_notifications(error, tool_text, on):
    """17.4 and 17.5 send the date's own setting, which OpenProject ignores."""
    date = _stored(links=SERIES) | {"notify": not on}
    server = _Server(date, get_meeting_series={"notify": on})
    text = await error("update_meeting", server, meeting_id=7, title="x", notify=not on)
    assert "belongs to a meeting series" in text and server.writes == []
    assert server.sent("get_meeting_series") == [(8,)]
    if on:
        for tool, change in (
            ("update_meeting", {"title": "x"}),
            ("delete_meeting", {}),
        ):
            text = await error(tool, server, meeting_id=7, **change)
            assert "Nothing was changed" in text and "notify=true" in text
            assert "for the whole series" in text and "notify=false" not in text
        text = await error("delete_meeting", server, meeting_id=7, notify=False)
        assert "belongs to a meeting series" in text and server.writes == []
        given = {"notify": True}
    else:
        given = {}
    text = await tool_text("update_meeting", server, meeting_id=7, title="x", **given)
    said = "on, OpenProject e-mails" if on else "off, nobody was e-mailed"
    assert f"**Notifications**: {said}" in text


async def test_opening_a_date_of_a_series_sends_no_invitation(tool_text):
    date = _stored(state="draft", links=SERIES)
    server = _Server(date, get_meeting_series={"notify": True})
    text = await tool_text(
        "update_meeting", server, meeting_id=7, state="open", notify=True
    )
    assert "OpenProject sends none for opening one date of a meeting series" in text


async def test_a_series_date_is_cancelled_and_its_backlog_stays(call_tool):
    server = _Server(
        _stored(links=SERIES),
        get_meeting_series={"notify": False},
        get_meeting_agenda_items=collection([_placed(11, 1), _placed(12, 9)]),
        get_meeting_sections=collection(
            [_placed_section(1), _placed_section(9, "Later", backlog=True)]
        ),
    )
    result = await call_tool("delete_meeting", {"meeting_id": 7}, server)
    assert "✅ Meeting #7 cancelled, for good" in result.content[0].text
    items = result.structured_content["agenda_items"]
    assert [item["id"] for item in items] == [11]


async def test_a_series_template_is_not_deleted(error):
    server = _Server(_stored(links=SERIES, template=True))
    text = await error("delete_meeting", server, meeting_id=7)
    assert "template of a meeting series" in text and server.writes == []


# --- delete_meeting -----------------------------------------------------------


async def test_a_delete_names_what_went_with_the_meeting(call_tool):
    outcomes = [{"id": 1, "kind": "decision", "notes": {"raw": "Yes"}, "_links": {}}]
    work = _placed(
        12,
        itemType="work_package",
        title=None,
        links={"workPackage": _link("work_packages", 30, "Order")},
    )
    server = _Server(
        get_meeting_agenda_items=collection([_placed(outcomes=outcomes), work])
    )
    result = await call_tool("delete_meeting", {"meeting_id": 7}, server)
    data = result.structured_content
    assert data["agenda_items"] == [
        {"id": 11, "name": "Topic 11"},
        {"id": 12, "name": "Order"},
    ]
    assert (data["outcomes"], data["files"], data["notified"]) == (1, 0, False)
    assert server.writes == ["delete_meeting"]
    assert "nobody was e-mailed" in result.content[0].text


async def test_cancelling_with_notifications_on_asks_first(error, tool_text):
    server = _Server(_stored() | {"notify": True})
    text = await error("delete_meeting", server, meeting_id=7)
    assert "Nothing was changed" in text and server.writes == []
    text = await tool_text("delete_meeting", server, meeting_id=7, notify=True)
    assert "OpenProject e-mails a cancellation" in text
    assert server.writes == ["delete_meeting"]
    server.calls.clear()
    text = await tool_text("delete_meeting", server, meeting_id=7, notify=False)
    assert "off, nobody was e-mailed" in text
    assert server.writes == ["update_meeting", "delete_meeting"]
    assert server.sent("update_meeting")[0][1] == {"notify": False}


async def test_a_cancellation_that_cannot_be_sent_is_refused(error):
    server = _Server()
    text = await error("delete_meeting", server, meeting_id=7, notify=True)
    assert "has notifications off" in text and server.writes == []


async def test_nothing_is_deleted_while_people_would_be_mailed(error):
    on = _stored() | {"notify": True}
    server = _Server(on, update_meeting=on)
    text = await error("delete_meeting", server, meeting_id=7, notify=False)
    assert text.startswith("OpenProject error: ") and "Nothing was deleted" in text
    assert server.writes == ["update_meeting"]
    server = _Server(on, update_meeting={})
    text = await error("delete_meeting", server, meeting_id=7, notify=False)
    assert text.startswith("Internal error: OpenProject may have turned the")
    assert server.writes == ["update_meeting"]


async def test_a_refused_delete_says_the_notifications_are_off_now(error):
    on = _stored() | {"notify": True}
    server = _Server(on, delete_meeting=OpenProjectAPIError(403, "No."))
    text = await error("delete_meeting", server, meeting_id=7, notify=False)
    assert "still there" in text and "notifications are off now" in text
    server = _Server(on, delete_meeting=LOST)
    text = await error("delete_meeting", server, meeting_id=7, notify=False)
    assert "may have deleted meeting #7 after turning its notifications off" in text
    assert "Topic 11" in text
    text = await error("delete_meeting", _Server(delete_meeting=MISSING), meeting_id=7)
    assert text.startswith("Not found: ") and "notifications" not in text


# --- the agenda ---------------------------------------------------------------

MEETING_LINK = {"href": "/api/v3/meetings/7"}


async def test_a_section_is_added(tool_text):
    server = _Server(create_meeting_section=_placed_section(4, "Risks"))
    text = await tool_text("add_meeting_section", server, meeting_id=7, title="Risks")
    assert server.sent("create_meeting_section") == [
        ({"title": "Risks", "_links": {"meeting": MEETING_LINK}},)
    ]
    assert "✅ Section #4 added" in text and "**Meeting**: Weekly (ID: 7)" in text


async def test_a_deleted_section_gives_its_items_whole(call_tool):
    kept = _placed(12, 2)
    gone = _placed(11, 1, notes={"raw": "a\nb"})
    server = _Server(get_meeting_agenda_items=collection([gone, kept]))
    arguments = {"meeting_id": 7, "section_id": 1}
    result = await call_tool("delete_meeting_section", arguments, server)
    (item,) = result.structured_content["items"]
    assert (item["id"], item["notes"]) == (11, "a\nb")
    assert "    | a\n    | b\n" in result.content[0].text
    assert server.sent("delete_meeting_section") == [(1, None)]


async def test_the_backlog_is_not_deleted(error):
    server = _Server(get_meeting_section=_placed_section(backlog=True))
    text = await error("delete_meeting_section", server, meeting_id=7, section_id=1)
    assert "is the backlog" in text and server.writes == []


async def test_a_topic_is_added_with_all_it_can_have(tool_text):
    server = _Server(create_meeting_agenda_item=_placed())
    text = await tool_text(
        "add_meeting_agenda_item",
        server,
        meeting_id=7,
        title="Topic 11",
        section_id=1,
        notes="a\nb",
        duration_hours=0.25,
        presenter_id=5,
    )
    assert server.sent("create_meeting_agenda_item") == [
        (
            {
                "itemType": "simple",
                "title": "Topic 11",
                "notes": {"raw": "a\nb"},
                "durationInMinutes": 15,
                "_links": {
                    "meeting": MEETING_LINK,
                    "section": {"href": "/api/v3/meeting_sections/1"},
                    "presenter": {"href": "/api/v3/users/5"},
                },
            },
        )
    ]
    assert "- Item #11: **Topic 11**" in text and "**Section**: Later (ID: 1)" in text


async def test_a_work_package_is_added_to_the_agenda(tool_text):
    server = _Server(create_meeting_agenda_item=_placed())
    await tool_text("add_meeting_agenda_item", server, meeting_id=7, work_package_id=30)
    ((payload,),) = server.sent("create_meeting_agenda_item")
    assert payload["itemType"] == "work_package" and "title" not in payload
    assert payload["_links"]["workPackage"] == {"href": "/api/v3/work_packages/30"}


@pytest.mark.parametrize(
    ("tool", "both"),
    [
        ("add_meeting_agenda_item", {"title": "x", "work_package_id": 3}),
        (
            "add_meeting_outcome",
            {"agenda_item_id": 11, "notes": "x", "work_package_id": 3},
        ),
    ],
)
async def test_a_text_or_a_work_package_not_both_or_neither(error, tool, both):
    server = _Server()
    neither = {k: v for k, v in both.items() if k == "agenda_item_id"}
    for given in (both, neither):
        text = await error(tool, server, meeting_id=7, **given)
        assert text.startswith("Invalid input: ") and "give either" in text
    assert server.writes == []


async def test_replaced_notes_are_in_the_answer(call_tool):
    before = _placed(notes={"raw": "Old:\n- one"})
    after = _placed(notes={"raw": "New"}, section=2)
    server = _Server(
        get_meeting_agenda_item=before,
        update_meeting_agenda_item=after,
        get_meeting_section=_placed_section(2),
    )
    arguments = {"meeting_id": 7, "agenda_item_id": 11, "notes": "New"}
    result = await call_tool(
        "update_meeting_agenda_item", {**arguments, "section_id": 2}, server
    )
    ((current, payload, under),) = server.sent("update_meeting_agenda_item")
    assert (current["lockVersion"], under) == (2, None)
    assert payload == {
        "notes": {"raw": "New"},
        "_links": {"section": {"href": "/api/v3/meeting_sections/2"}},
    }
    assert result.structured_content["previous_notes"] == "Old:\n- one"
    assert "    | Old:\n    | - one\n" in result.content[0].text


async def test_an_item_that_is_a_work_package_keeps_its_title(error):
    server = _Server(get_meeting_agenda_item=_placed(itemType="work_package"))
    given = {"meeting_id": 7, "agenda_item_id": 11}
    text = await error("update_meeting_agenda_item", server, **given, title="x")
    assert "update_work_package" in text and server.writes == []
    text = await error("update_meeting_agenda_item", server, **given)
    assert text.startswith("Invalid input: ")


async def test_a_presenter_and_a_duration_are_cleared_by_name(error, tool_text):
    server = _Server(update_meeting_agenda_item=_placed())
    given = {"meeting_id": 7, "agenda_item_id": 11, "clear": ["duration", "presenter"]}
    await tool_text("update_meeting_agenda_item", server, **given)
    ((_, payload, _),) = server.sent("update_meeting_agenda_item")
    assert payload == {
        "durationInMinutes": None,
        "_links": {"presenter": {"href": None}},
    }
    for both in ({"duration_hours": 1}, {"presenter_id": 5}):
        text = await error("update_meeting_agenda_item", server, **given, **both)
        assert "both set and in clear" in text


async def test_a_deleted_item_is_given_whole(call_tool):
    server = _Server(get_meeting_agenda_item=_placed(notes={"raw": "Keep me"}))
    arguments = {"meeting_id": 7, "agenda_item_id": 11}
    result = await call_tool("delete_meeting_agenda_item", arguments, server)
    assert result.structured_content["notes"] == "Keep me"
    assert server.sent("delete_meeting_agenda_item") == [(11, None)]


async def test_17_4_writes_an_agenda_under_its_meeting(tool_text):
    """There the new paths answer 404, and the parts' own links say where."""

    def under(answer):
        return lambda payload, meeting_id=None: answer if meeting_id else MISSING

    nested = {"self": _link("meetings/7/agenda_items", 11)}
    item = _placed(links=nested)
    item["_links"]["self"] = nested["self"]
    server = _Server(
        create_meeting_section=under(_placed_section(nested=True)),
        create_meeting_agenda_item=under(item),
        get_meeting_section=_placed_section(nested=True),
        get_meeting_agenda_item=item,
        update_meeting_agenda_item=item,
    )
    ids = {"meeting_id": 7}
    await tool_text("add_meeting_section", server, **ids, title="x")
    await tool_text("add_meeting_agenda_item", server, **ids, title="x", section_id=1)
    await tool_text(
        "update_meeting_agenda_item", server, **ids, agenda_item_id=11, notes=""
    )
    await tool_text("delete_meeting_agenda_item", server, **ids, agenda_item_id=11)
    await tool_text("delete_meeting_section", server, **ids, section_id=1)
    assert server.sent("create_meeting_section")[1][1] == 7
    payload, under_meeting = server.sent("create_meeting_agenda_item")[1]
    assert payload["_links"]["section"] == {"href": "/api/v3/meetings/7/sections/1"}
    assert under_meeting == 7
    assert server.sent("update_meeting_agenda_item")[0][2] == 7
    assert server.sent("delete_meeting_agenda_item") == [(11, 7)]
    assert server.sent("delete_meeting_section") == [(1, 7)]


# --- outcomes -----------------------------------------------------------------

OUTCOME = {
    "id": 21,
    "kind": "decision",
    "notes": {"raw": "Yes:\nbuy two"},
    "_links": {"agendaItem": _link("meeting_agenda_items", 11, "Topic 11")},
}
ON_ITEM = {"meeting_id": 7, "agenda_item_id": 11}


async def test_a_decision_is_recorded(tool_text):
    server = _Server(_stored(state="in_progress"), create_meeting_outcome=OUTCOME)
    text = await tool_text(
        "add_meeting_outcome", server, **ON_ITEM, notes="Yes:\nbuy two", kind="decision"
    )
    assert server.sent("create_meeting_outcome") == [
        (
            {
                "kind": "decision",
                "notes": {"raw": "Yes:\nbuy two"},
                "_links": {"agendaItem": {"href": "/api/v3/meeting_agenda_items/11"}},
            },
        )
    ]
    assert "**Agenda item**: #11 Topic 11\n" in text and "    | buy two\n" in text


async def test_a_follow_up_is_recorded(tool_text):
    server = _Server(_stored(state="in_progress"), create_meeting_outcome=OUTCOME)
    await tool_text("add_meeting_outcome", server, **ON_ITEM, work_package_id=30)
    ((payload,),) = server.sent("create_meeting_outcome")
    assert payload["kind"] == "work_package" and "notes" not in payload
    assert payload["_links"]["workPackage"] == {"href": "/api/v3/work_packages/30"}


@pytest.mark.parametrize("state", ["draft", "open", "closed"])
async def test_an_outcome_needs_a_meeting_in_progress(error, state):
    server = _Server(_stored(state=state))
    text = await error("add_meeting_outcome", server, **ON_ITEM, notes="x")
    assert text.startswith("Invalid input: ") and 'state="in_progress"' in text
    assert server.writes == []


async def test_the_backlog_takes_no_outcome(error):
    item = _placed()
    item["_embedded"]["section"] = _section(1, backlog=True)
    server = _Server(_stored(state="in_progress"), get_meeting_agenda_item=item)
    text = await error("add_meeting_outcome", server, **ON_ITEM, notes="x")
    assert "is in the backlog" in text and server.writes == []


# --- refusals and lost answers, for every tool ---------------------------------

AGENDA = {
    "add_meeting_section": ({"title": "x"}, "create_meeting_section"),
    "delete_meeting_section": ({"section_id": 1}, "delete_meeting_section"),
    "add_meeting_agenda_item": ({"title": "x"}, "create_meeting_agenda_item"),
    "update_meeting_agenda_item": (
        {"agenda_item_id": 11, "notes": "x"},
        "update_meeting_agenda_item",
    ),
    "delete_meeting_agenda_item": (
        {"agenda_item_id": 11},
        "delete_meeting_agenda_item",
    ),
}
ON_A_MEETING = AGENDA | {
    "update_meeting": ({"title": "x"}, "update_meeting"),
    "delete_meeting": ({}, "delete_meeting"),
    "add_meeting_outcome": (
        {"agenda_item_id": 11, "notes": "x"},
        "create_meeting_outcome",
    ),
}


@pytest.mark.parametrize("tool", AGENDA)
async def test_the_agenda_of_a_closed_meeting_is_not_changed(error, tool):
    server = _Server(_stored(state="closed"))
    text = await error(tool, server, meeting_id=7, **AGENDA[tool][0])
    assert "is closed" in text and "update_meeting" in text
    assert server.writes == []


@pytest.mark.parametrize("tool", ON_A_MEETING)
async def test_a_meeting_that_is_not_there(error, tool):
    given, _ = ON_A_MEETING[tool]
    server = _Server(get_meeting=MISSING, has_endpoint=True)
    text = await error(tool, server, meeting_id=7, **given)
    assert text.startswith("Not found: ") or text.startswith("Unavailable: ")
    assert server.writes == []


@pytest.mark.parametrize("tool", ON_A_MEETING)
async def test_an_older_version_explains_itself(error, tool):
    server = _Server(_meeting(agenda=False), test_connection={"coreVersion": "16.6.10"})
    text = await error(tool, server, meeting_id=7, **ON_A_MEETING[tool][0])
    needed = "17.6" if tool == "add_meeting_outcome" else "17.4"
    assert text.startswith("Unavailable: ") and needed in text
    assert server.writes == []


@pytest.mark.parametrize("lost", [LOST, ServerError(502, "Bad gateway.")], ids=str)
@pytest.mark.parametrize("tool", [*ON_A_MEETING, "create_meeting"])
async def test_a_lost_answer_does_not_read_as_not_done(error, tool, lost):
    given, method = ON_A_MEETING.get(tool, ({}, "create_meeting"))
    given = NEW if tool == "create_meeting" else {"meeting_id": 7, **given}
    noted = _placed(notes={"raw": "Precious"})
    server = _Server(
        _stored(state="in_progress"),
        get_meeting_agenda_item=noted,
        get_meeting_agenda_items=collection([noted]),
        **{method: lost},
    )
    text = await error(tool, server, **given)
    assert "OpenProject may have " in text and "before retrying" in text
    if method.endswith(("section", "item")) and "create" not in method:
        assert "Precious" in text


@pytest.mark.parametrize("tool", ["update_meeting", "update_meeting_agenda_item"])
async def test_someone_elses_change_is_not_overwritten(error, tool):
    given, method = ON_A_MEETING[tool]
    server = _Server(**{method: Conflict(409, "Conflict.")})
    text = await error(tool, server, meeting_id=7, **given)
    assert text.startswith("Conflict: ") and "was not made" in text
    assert server.writes == [method]  # not sent again


@pytest.mark.parametrize(
    "tool",
    [tool for tool, (_, method) in ON_A_MEETING.items() if "delete" not in method],
)
async def test_an_empty_answer_is_not_a_success(error, tool):
    given, method = ON_A_MEETING[tool]
    server = _Server(_stored(state="in_progress"), **{method: {}})
    text = await error(tool, server, meeting_id=7, **given)
    assert text.startswith("Internal error: OpenProject may have ")


async def test_an_answer_op_mcp_cannot_read_says_the_write_happened(error):
    server = _Server(create_meeting={"id": 7})
    text = await error("create_meeting", server, **NEW)
    assert text.startswith("Internal error: OpenProject created meeting #7, but")


async def test_openprojects_own_refusal_is_passed_on(error):
    server = _Server(create_meeting_agenda_item=Refused(422, "Presenter is invalid."))
    text = await error(
        "add_meeting_agenda_item", server, meeting_id=7, title="x", presenter_id=9
    )
    assert text.startswith("Invalid input: ") and "Presenter is invalid." in text
    server = _Server(get_meeting_section=MISSING, get_meeting_agenda_item=MISSING)
    text = await error("delete_meeting_section", server, meeting_id=7, section_id=5)
    assert "has no section #5" in text
    text = await error(
        "delete_meeting_agenda_item", server, meeting_id=7, agenda_item_id=5
    )
    assert "has no agenda item #5" in text


# --- what OpenProject answered, recorded ----------------------------------------


def _recorded(version, name):
    path = FIXTURES / version / f"{name}.json"
    recorded = json.loads(path.read_text(encoding="utf-8"))
    return recorded["status"], recorded["body"]


def _people(meeting):
    return [link["href"] for link in meeting["_links"]["participants"]]


@pytest.mark.parametrize("version", ["17", "18"])
def test_a_recorded_write_does_what_the_tools_say(version):
    status, new = _recorded(version, "meeting_created")
    assert (status, new["state"], new["notify"]) == (201, "draft", False)
    assert len(_people(new)) == 1  # nobody was given: the API key's user
    _, both = _recorded(version, "meeting_updated")
    _, one = _recorded(version, "meeting_updated_participants_replaced")
    assert len(_people(both)) == 2 and _people(one) == _people(both)[1:]
    assert (one["state"], one["notify"]) == ("open", False)
    assert _recorded(version, "meeting_deleted")[0] == 204
    assert _recorded(version, "error_404_meeting_deleted")[0] == 404


@pytest.mark.parametrize("version", ["17", "18"])
@pytest.mark.parametrize(
    ("name", "status"),
    [
        ("error_409_meeting", 409),
        ("error_meeting_closed", 422),
        ("error_meeting_closed_agenda", 422),
        ("error_meeting_outcome_not_in_progress", 422),
        ("error_meeting_create_no_permission", 403),
        ("error_meeting_create_module_off", 403),
        # Before 17.6 this is the path that works (compat.create_meeting_*).
        ("error_404_meeting_agenda_item_nested", 404),
        ("error_404_meeting_agenda_item", 404),
    ],
)
def test_recorded_refusals_are_the_ones_the_tools_expect(version, name, status):
    assert _recorded(version, name)[0] == status


@pytest.mark.parametrize("version", ["15", "16"])
async def test_15_and_16_cannot_create_a_meeting(error, version):
    status, body = _recorded(version, "error_meeting_create")
    refused = OpenProjectAPIError(status, body["message"])
    known = {"coreVersion": f"{version}.1.0"}
    server = _Server(create_meeting=refused, test_connection=known)
    text = await error("create_meeting", server, **NEW)
    assert text.startswith("Unavailable: ") and "17.4" in text
    # A key that can't read the version is told the same.
    server = _Server(create_meeting=refused, test_connection={}, get_api_spec={})
    text = await error("create_meeting", server, **NEW)
    assert text.startswith("Unavailable: ") and "17.4" in text
