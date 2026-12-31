"""The notification tools (#55): what's new for the API key's user, and
marking it read or unread. Network-free.

OpenProject 15-18 answer a change with 204 and nothing else, so the tool reads
back what it did, and refuse a whole filter for one ID that isn't the user's
(400). Marking all happens only when the call says so.
"""

import copy
import json
from typing import get_args

import pytest
from fastmcp.exceptions import ToolError
from pydantic import ValidationError
from result_cases import FIXTURES, VERSIONS, load
from tool_args import validate_args

from openproject_mcp.api.errors import ErrorDetail, OpenProjectAPIError
from openproject_mcp.mapping import notifications as notifications_mapping
from openproject_mcp.services import notifications as queries
from openproject_mcp.tools import notifications

LIST = "list_notifications"
MARK = "mark_notifications_read"

UNREAD = {"readIAN": {"operator": "=", "values": ["f"]}}
READ = {"readIAN": {"operator": "=", "values": ["t"]}}


def _ids(*ids):
    return {"id": {"operator": "=", "values": [str(i) for i in ids]}}


def _notification(notification_id, *, read=False, reason="mentioned", **links):
    return {
        "_type": "Notification",
        "id": notification_id,
        "readIAN": read,
        "reason": reason,
        "createdAt": "2026-12-30T08:15:00.250Z",
        "_embedded": {"details": []},
        "_links": {
            "resource": {"href": "/api/v3/work_packages/44", "title": "Bench\n**x**"},
            "project": {"href": "/api/v3/projects/9", "title": "Optics"},
            "actor": {"href": "/api/v3/users/15", "title": "Ada Lovelace"},
            "activity": {"href": "/api/v3/activities/119"},
            **links,
        },
    }


ALERT = _notification(6, reason="dateAlert", actor=None, activity=None) | {
    "_embedded": {
        "details": [
            {"_type": "Values::Property", "property": "dueDate", "value": "2027-01-04"}
        ]
    }
}


def _collection(elements, total=None):
    return {
        "total": len(elements) if total is None else total,
        "count": len(elements),
        "_embedded": {"elements": copy.deepcopy(elements)},
    }


def _refused(what):
    message = f"Filters {what} filter has invalid values."
    return OpenProjectAPIError(
        400, message, [ErrorDetail("InvalidQuery", None, message)]
    )


class _Notifications:
    """Answers each read with the next of ``answers`` (the last one again
    after that), or raises it; a change succeeds unless ``refusal`` is given."""

    def __init__(self, *answers, refusal=None):
        self.answers, self.refusal = list(answers), refusal
        self.reads, self.changes = [], []

    async def get_notifications(
        self, filters=None, sort_by=None, offset=None, page_size=None
    ):
        self.reads.append((json.loads(filters or "[]"), sort_by, offset, page_size))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return copy.deepcopy(answer)

    def _change(self, action, filters):
        self.changes.append((action, json.loads(filters)))
        if self.refusal:
            raise self.refusal
        return True

    async def mark_notifications_read(self, filters):
        return self._change("read", filters)

    async def mark_notifications_unread(self, filters):
        return self._change("unread", filters)


async def _error(tool_text, tool, client, **arguments) -> str:
    with pytest.raises(ToolError) as caught:
        await tool_text(tool, client, **arguments)
    return str(caught.value)


# --- reading ------------------------------------------------------------------


async def test_the_unread_ones_are_listed(call_tool):
    client = _Notifications(_collection([_notification(5), ALERT]))
    result = await call_tool(LIST, {}, client)
    assert result.content[0].text == (
        "🔔 **Notifications (unread), newest first:**\n\n"
        '- Work package: **"Bench **x**"** (ID: 44)\n'
        "  Reason: mentioned, unread\n"
        "  From: Ada Lovelace (ID: 15)\n"
        "  Project: Optics (ID: 9)\n"
        "  Activity ID: 119\n"
        "  Notification ID: 5, created 2026-12-30T08:15:00.250Z\n"
        "\n"
        '- Work package: **"Bench **x**"** (ID: 44)\n'
        "  Reason: dateAlert, unread\n"
        "  Date: due_date 2027-01-04\n"
        "  Project: Optics (ID: 9)\n"
        "  Notification ID: 6, created 2026-12-30T08:15:00.250Z\n"
        "\n📄 **Pagination**: Showing 1-2 of 2 unread notifications total: the whole list\n"
    )
    first, alert = result.structured_content["items"]
    assert first["work_package"] == {"id": 44, "name": "Bench\n**x**"}
    assert first["activity_id"] == 119 and first["date_alert"] is None
    assert alert["actor"] is None and alert["activity_id"] is None
    assert alert["date_alert"] == {"field": "due_date", "value": "2027-01-04"}
    # Listing changes nothing.
    assert client.reads == [([UNREAD], queries.NEWEST_FIRST, 1, 20)]
    assert client.changes == []


async def test_the_filters_and_the_page(call_tool):
    client = _Notifications(_collection([_notification(5, read=True)] * 2, total=9))
    arguments = {
        "show": "read",
        "reasons": ["mentioned", "dateAlert"],
        "project_id": 9,
        "offset": 2,
        "page_size": 2,
    }
    result = await call_tool(LIST, arguments, client)
    assert client.reads == [
        (
            [
                READ,
                {"reason": {"operator": "=", "values": ["mentioned", "dateAlert"]}},
                {"project": {"operator": "=", "values": ["9"]}},
            ],
            queries.NEWEST_FIRST,
            2,
            2,
        )
    ]
    assert result.structured_content["page"]["next_offset"] == 4
    assert "offset=4" in result.content[0].text


async def test_all_of_them_sends_no_filter(tool_text):
    client = _Notifications(_collection([_notification(5, read=True)]))
    text = await tool_text(LIST, client, show="all")
    assert text.startswith("🔔 **Notifications (all), newest first:**")
    assert client.reads[0][0] == []


@pytest.mark.parametrize(
    "show, none", [("unread", "unread "), ("read", "read "), ("all", "")]
)
async def test_none(tool_text, show, none):
    text = await tool_text(LIST, _Notifications(_collection([])), show=show)
    assert text == f"✅ No {none}notifications found."


async def test_a_page_past_the_end_gives_the_total(tool_text):
    text = await tool_text(LIST, _Notifications(_collection([], total=5)), offset=40)
    assert text.startswith("✅ No unread notifications on this page.\n")
    assert "5 unread notifications total" in text


async def test_an_unknown_reason_names_the_known_ones(tool_text):
    client = _Notifications(_collection([]))
    text = await _error(tool_text, LIST, client, reasons=["overdue"])
    assert text.startswith("Invalid input: reasons.0: ")
    assert all(f"'{reason}'" in text for reason in queries.REASONS)
    assert client.reads == []


@pytest.mark.parametrize("given", ["dateAlert", "date_alert", ["date_alert"]])
async def test_forms_of_a_reason(tool_text, given):
    client = _Notifications(_collection([]))
    await tool_text(LIST, client, reasons=given)
    assert client.reads[0][0][1]["reason"]["values"] == ["dateAlert"]


async def test_a_reason_this_server_refuses(tool_text):
    """15 to 17.8 refuse dateAlert without the Enterprise plan."""
    client = _Notifications(_refused("Reason"))
    text = await _error(tool_text, LIST, client, reasons=["dateAlert"])
    assert text == (
        "Invalid input: Failed to list notifications: Filters Reason filter has "
        "invalid values.\n\nBefore OpenProject 17.9, filtering by dateAlert needs "
        "its Enterprise plan."
    )
    text = await _error(tool_text, LIST, client, reasons=["mentioned"])
    assert text.endswith("Filters Reason filter has invalid values.")


def test_the_reasons_match_the_schema():
    assert get_args(notifications.Reason) == queries.REASONS


@pytest.mark.parametrize(
    "arguments",
    [
        {"offset": -1},
        {"page_size": 0},
        {"page_size": 101},
        {"project_id": 0},
        {"show": "new"},
    ],
)
def test_the_schema_refuses(arguments):
    with pytest.raises(ValidationError):
        validate_args(notifications.list_notifications, **arguments)


# --- marking --------------------------------------------------------------------


async def test_some_are_marked_read(call_tool):
    client = _Notifications(
        _collection([_notification(5, read=True), _notification(7, read=True)]),
        _collection([_notification(8)], total=3),
    )
    result = await call_tool(MARK, {"notification_ids": [7, 5, 7]}, client)
    assert result.content[0].text == (
        "✅ Marked as read: notifications #7, #5\n   Unread notifications now: 3\n"
    )
    assert result.structured_content == {
        "read": True,
        "notification_ids": [7, 5],
        "unread_count": 3,
        "notices": [],
    }
    assert client.changes == [("read", [_ids(7, 5), UNREAD])]
    assert [read[0] for read in client.reads] == [[_ids(7, 5), READ], [UNREAD]]


async def test_one_is_marked_unread(tool_text):
    client = _Notifications(_collection([_notification(5)]))
    text = await tool_text(MARK, client, notification_ids=[5], read=False)
    assert text.startswith("✅ Marked as unread: notification #5\n")
    assert client.changes == [("unread", [_ids(5), READ])]


@pytest.mark.parametrize(
    "read, action, other", [(True, "read", UNREAD), (False, "unread", READ)]
)
async def test_all_are_marked_only_in_the_other_state(call_tool, read, action, other):
    """Without the state, OpenProject would also change the notifications it
    only emails, and they would turn up in the user's list."""
    client = _Notifications(_collection([]))
    result = await call_tool(MARK, {"mark_all": True, "read": read}, client)
    assert result.content[0].text.startswith(
        f"✅ Marked all notifications as {action}\n"
    )
    assert result.structured_content["notification_ids"] is None
    assert client.changes == [(action, [other])]
    assert len(client.reads) == 1


@pytest.mark.parametrize(
    "arguments, why",
    [
        (
            {},
            "say which notifications: pass notification_ids (see "
            "list_notifications), or mark_all=true for every one",
        ),
        (
            {"notification_ids": [5], "mark_all": True},
            "pass notification_ids or mark_all=true, not both: mark_all marks "
            "every notification",
        ),
        (
            {"notification_ids": list(range(1, 102))},
            "pass at most 100 notification_ids at a time (got 101)",
        ),
    ],
)
async def test_which_ones_must_be_plain(tool_text, arguments, why):
    client = _Notifications(_collection([]))
    text = await _error(tool_text, MARK, client, **arguments)
    assert text == f"Invalid input: Failed to mark notifications: {why}"
    assert client.changes == []


async def test_an_empty_list_is_not_all(tool_text):
    client = _Notifications(_collection([]))
    text = await _error(tool_text, MARK, client, notification_ids=[])
    assert text.startswith("Invalid input: notification_ids: ")
    assert client.changes == []


@pytest.mark.parametrize(
    "ids, which",
    [([5], "notification #5 isn't"), ([5, 6], "notifications #5, #6 aren't all")],
)
async def test_someone_elses_notification(tool_text, ids, which):
    client = _Notifications(_collection([]), refusal=_refused("Id"))
    text = await _error(tool_text, MARK, client, notification_ids=ids)
    assert text == (
        f"Not found: Failed to mark notifications: {which} this API key's user's, "
        "or no longer there. Nothing was changed. list_notifications "
        "(show='all') lists the user's own."
    )
    assert client.reads == []


@pytest.mark.parametrize(
    "arguments, refusal, text",
    [
        (
            {"mark_all": True},
            _refused("Read ian"),
            "Invalid input: Failed to mark notifications: Filters Read ian filter "
            "has invalid values.",
        ),
        (
            {"notification_ids": [5]},
            OpenProjectAPIError(401, "Wrong key."),
            "Access denied: Failed to mark notifications: Wrong key.",
        ),
    ],
)
async def test_another_refusal_stays_what_it_is(tool_text, arguments, refusal, text):
    client = _Notifications(_collection([]), refusal=refusal)
    assert await _error(tool_text, MARK, client, **arguments) == text


async def test_one_that_did_not_change_is_told(call_tool):
    client = _Notifications(_collection([_notification(5, read=True)]))
    result = await call_tool(MARK, {"notification_ids": [5, 6]}, client)
    data = result.structured_content
    assert data["notification_ids"] == [5]
    assert [notice["code"] for notice in data["notices"]] == ["not_marked"]
    assert "Not read now: #6." in result.content[0].text


async def test_none_that_changed_is_an_error(tool_text):
    client = _Notifications(_collection([]))
    text = await _error(tool_text, MARK, client, notification_ids=[5])
    assert text.startswith(
        "Not found: Failed to mark notifications: OpenProject accepted the "
        "change, but doesn't list notification #5 as read now: "
    )


async def test_a_server_with_small_pages_is_read_to_the_end(call_tool):
    """An administrator can lower OpenProject's maximum page size: a page then
    holds fewer than asked for, and the rest are on the next ones."""

    class _SmallPages(_Notifications):
        async def get_notifications(
            self, filters=None, sort_by=None, offset=None, page_size=None
        ):
            await super().get_notifications(filters, sort_by, offset, page_size)
            selected = json.loads(filters)
            if selected == [UNREAD]:
                return _collection([])
            size = min(page_size, 50)
            named = [int(i) for i in selected[0]["id"]["values"]]
            page = named[(offset - 1) * size : offset * size]
            return _collection([_notification(i, read=True) for i in page], len(named))

    client = _SmallPages(_collection([]))
    ids = list(range(1, 81))
    result = await call_tool(MARK, {"notification_ids": ids}, client)
    assert result.structured_content["notification_ids"] == ids
    assert result.structured_content["notices"] == []
    assert [read[2] for read in client.reads] == [1, 2, None]


@pytest.mark.parametrize(
    "arguments, names",
    [
        ({"project_id": 9}, "project_id"),
        ({"project_id": 9, "reasons": ["mentioned"]}, "reasons and project_id"),
    ],
)
async def test_none_that_match_says_that_filters_applied(call_tool, arguments, names):
    result = await call_tool(LIST, arguments, _Notifications(_collection([])))
    assert result.content[0].text == (
        "✅ No unread notifications found.\n"
        f"⚠️ Only notifications matching {names} were looked for; there may be "
        "others.\n"
    )
    assert [n["code"] for n in result.structured_content["notices"]] == ["filtered"]


async def test_a_failed_read_back_says_that_they_are_marked(tool_text):
    client = _Notifications(OpenProjectAPIError(503, "Down."))
    text = await _error(tool_text, MARK, client, mark_all=True)
    assert text.startswith(
        "Internal error: OpenProject marked all notifications as read, but op-mcp"
    )
    assert text.endswith("Check it with list_notifications before retrying.")


# --- the recorded answers -------------------------------------------------------


def _recorded(version, name):
    return json.loads((FIXTURES / version / f"{name}.json").read_text())


@pytest.mark.parametrize("version", VERSIONS)
def test_the_recorded_notifications_map_on_every_major(version):
    listed = notifications_mapping.notification_list(
        load(version, "notifications_collection"), 0, show="unread"
    )
    assert {item.reason for item in listed.items} == set(queries.REASONS)
    assert not any(item.read for item in listed.items)
    ids = [item.id for item in listed.items]
    assert ids == sorted(ids, reverse=True)  # newest first
    alerts = [item for item in listed.items if item.reason == "dateAlert"]
    assert {(a.date_alert.field, str(a.date_alert.value)) for a in alerts} == {
        ("start_date", "2027-03-01"),
        ("due_date", "2027-03-05"),
        ("date", "2027-03-08"),
        ("due_date", "None"),
    }
    for item in listed.items:
        nobody = item.reason in ("dateAlert", "reminder")
        assert (item.actor is None) == (item.activity_id is None) == nobody
        assert (item.date_alert is not None) == (item.reason == "dateAlert")


@pytest.mark.parametrize("version", VERSIONS)
def test_the_recorded_changes_and_refusals(version):
    for name in (
        "marked_read",
        "marked_read_again",
        "marked_unread",
        "all_marked_read",
    ):
        assert _recorded(version, f"notifications_{name}")["status"] == 204
    assert load(version, "notifications_unread_count_none")["total"] == 0
    for name, read in (("marked", True), ("unmarked", False)):
        sent = load(version, f"notifications_{name}_collection")["_embedded"]
        assert {n["readIAN"] for n in sent["elements"]} == {read}
    unknown = _recorded(version, "error_notifications_unknown_reason")
    foreign = _recorded(version, "error_notifications_foreign_id")
    for refused in (unknown, foreign):
        assert refused["status"] == 400
        assert refused["body"]["errorIdentifier"].endswith(":InvalidQuery")
    assert _recorded(version, "error_notification_foreign")["status"] == 404


@pytest.mark.parametrize("version", VERSIONS)
def test_every_other_reason_is_a_filter_on_every_major(version):
    """dateAlert needs the Enterprise plan before 17.9, which the recorded
    instances don't have; the tool says so when it is refused."""
    assert _recorded(version, "notifications_collection_reasons")["status"] == 200
    alone = _recorded(version, "notifications_date_alert_filter")["status"]
    assert alone == (400 if int(version) < 17 else 200)
