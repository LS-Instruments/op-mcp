"""Meeting tools: what is coming up, on the agenda and decided; and creating
meetings, filling their agendas and recording outcomes (#661).

A write reads the meeting first. That says what the write will take away or
whom it will e-mail, so that op-mcp can refuse what nobody asked for, and gives
the lock version, so that it never overwrites someone else's change. OpenProject
keeps no copy of what a write replaces or deletes: the answer gives it, and so
does the error when OpenProject's answer is lost.
"""

import asyncio
import contextlib
import json
from collections.abc import Iterator, Sequence
from datetime import datetime
from typing import Annotated, Any, Literal, cast

from pydantic import Field

from openproject_mcp import compat
from openproject_mcp.api.errors import (
    AuthError,
    Conflict,
    NotFound,
    OpenProjectAPIError,
    ServerError,
    TransportError,
    UnreadableAnswer,
)
from openproject_mcp.api.types import (
    Collection,
    MeetingAgendaItem,
    MeetingSection,
)
from openproject_mcp.api.types import Meeting as MeetingResource
from openproject_mcp.arguments import InvalidArgument, nothing_to_update
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import id_of_href
from openproject_mcp.mapping import meetings as meetings_mapping
from openproject_mcp.params import (
    ADDITIVE,
    DESTRUCTIVE,
    READ_ONLY,
    NonEmptyIdList,
    OptionalWorkPackageRef,
)
from openproject_mcp.registry import Area
from openproject_mcp.results.meetings import (
    AddedMeetingAgendaItem,
    AddedMeetingOutcome,
    AddedMeetingSection,
    CreatedMeeting,
    DeletedMeeting,
    DeletedMeetingAgendaItem,
    DeletedMeetingSection,
    Meeting,
    MeetingList,
    UpdatedMeeting,
    UpdatedMeetingAgendaItem,
)
from openproject_mcp.services import meetings as meeting_queries
from openproject_mcp.services import work_package_refs
from openproject_mcp.services.meetings import State, Timing
from openproject_mcp.tool_errors import (
    OPENPROJECT_ERROR,
    after_write,
    failure,
    require_created,
    require_updated,
    tool_error,
)
from openproject_mcp.utils.paging import MAX_PAGE_SIZE, check_paging, fetch_window

AREA = Area("meetings", "Meetings")


@AREA.tool(annotations=READ_ONLY)
async def list_meetings(
    project_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Only this project's meetings (ID; see list_projects), "
            "not its subprojects'. Omit for the meetings of every project you "
            "can see.",
        ),
    ] = None,
    timing: Annotated[
        Timing,
        Field(
            description="upcoming (the default): meetings that haven't ended, "
            "the next one first; past: those that have started, the latest "
            "first; all: both, the latest first. One going on now is upcoming "
            "and past."
        ),
    ] = "upcoming",
    offset: Annotated[
        int,
        Field(
            ge=0,
            description="0-based index of the first meeting to show; each "
            "answer gives the offset of the next page when there is one",
        ),
    ] = 0,
    page_size: Annotated[
        int,
        Field(ge=1, le=MAX_PAGE_SIZE, description="Number of meetings to show (1-100)"),
    ] = 20,
    client: OpenProjectClient = CLIENT,
) -> MeetingList:
    """List meetings with their time, place, state and project, a page at a
    time: the upcoming ones unless asked otherwise. get_meeting gives one's
    agenda, outcomes and participants.

    Times are in UTC: give them to the user in their own time zone. Cancelled
    meetings and templates aren't listed. Of a meeting series, only the dates
    OpenProject has opened are meetings, usually the next one: say so when the
    user asks about later dates.
    """
    check_paging(offset=offset, page_size=page_size, most=MAX_PAGE_SIZE)
    filters = meeting_queries.list_filters(project_id)
    order = meeting_queries.order(timing)
    result = cast(
        Collection[MeetingResource],
        await fetch_window(
            lambda page, size: compat.get_meetings(
                client, timing, filters, order, page, size
            ),
            offset,
            page_size,
        ),
    )
    if project_id is not None and not result.get("total"):
        # OpenProject answers an unknown project with an empty list too: a
        # project the key can't see is Not found, not one without meetings.
        await client.get_project(project_id)
    return meetings_mapping.meeting_list(
        result, offset, timing=timing, server=await _server(client, result)
    )


async def _server(
    client: OpenProjectClient, result: Collection[MeetingResource]
) -> str:
    """The server's name for a notice, read only when there will be one."""
    if all(map(compat.sends_agenda, result["_embedded"]["elements"])):
        return ""
    return await compat.server_name(client)


def _no_meeting(e: NotFound, meeting_id: int, doing: str) -> Exception:
    return tool_error(
        e,
        f"Failed to {doing}: {e}\n\nMeeting #{meeting_id} doesn't exist or was "
        "cancelled, its project's Meetings module is off, or the API key's "
        'user lacks the "View meetings" permission there; OpenProject '
        "doesn't say which.",
    )


async def _whole_agenda(
    client: OpenProjectClient, meeting_id: int
) -> tuple[Collection[MeetingAgendaItem], Collection[MeetingSection]]:
    """The meeting's agenda items and sections, read at the same time."""
    try:
        async with asyncio.TaskGroup() as group:
            items = group.create_task(client.get_meeting_agenda_items(meeting_id))
            sections = group.create_task(client.get_meeting_sections(meeting_id))
    except ExceptionGroup as failed:
        raise failed.exceptions[0]  # noqa: B904
    return items.result(), sections.result()


@AREA.tool(annotations=READ_ONLY, failing="get meeting #{meeting_id}")
async def get_meeting(
    meeting_id: Annotated[
        int, Field(gt=0, description="Meeting ID (see list_meetings)")
    ],
    offset: Annotated[
        int,
        Field(
            ge=0,
            description="For a long agenda: 0-based index of the first agenda "
            "item to show, counted through all sections; each answer gives the "
            "offset of the next items when there are more",
        ),
    ] = 0,
    page_size: Annotated[
        int,
        Field(
            ge=1, le=MAX_PAGE_SIZE, description="Number of agenda items to show (1-100)"
        ),
    ] = 50,
    client: OpenProjectClient = CLIENT,
) -> Meeting:
    """Get a meeting: its time, place, state, participants and attached files,
    and its agenda in order, with each item's notes and outcomes (what was
    noted, decided or agreed to do).

    An agenda longer than page_size comes in pages. The answer says how many
    items there are in all: read the rest before you summarise the meeting.

    OpenProject gives the agenda, state, participants and series from 17.4 on,
    and the outcomes from 17.6. On an older version the answer says which parts
    are missing: tell the user that they are unknown, not that there are none.

    Times are in UTC: give them to the user in their own time zone. A cancelled
    meeting can't be read any more; before 17.4 it still can, without saying
    that it was cancelled.
    """
    check_paging(offset=offset, page_size=page_size, most=MAX_PAGE_SIZE)
    items: Collection[MeetingAgendaItem] | None = None
    sections: Collection[MeetingSection] | None = None
    server = ""
    try:
        meeting = await client.get_meeting(meeting_id)
        if compat.sends_agenda(meeting):
            items, sections = await _whole_agenda(client, meeting_id)
    except NotFound as e:
        raise _no_meeting(e, meeting_id, f"get meeting #{meeting_id}") from e
    if (
        items is None
        or sections is None
        or not all(map(compat.sends_outcomes, items["_embedded"]["elements"]))
        or meetings_mapping.lacks_series_backlog(meeting, sections)
    ):
        server = await compat.server_name(client)
    return meetings_mapping.meeting(
        meeting, items, sections, offset=offset, page_size=page_size, server=server
    )


# --- writing ------------------------------------------------------------------

MeetingId = Annotated[int, Field(gt=0, description="Meeting ID (see list_meetings)")]
AgendaItemId = Annotated[
    int, Field(gt=0, description="The agenda item's ID (see get_meeting)")
]
_STARTS_AT = Field(
    description="When it starts, with the user's offset from UTC: "
    "2027-03-04T14:00:00+01:00. A time without an offset is refused"
)
StartsAt = Annotated[datetime, _STARTS_AT]
OptionalStartsAt = Annotated[datetime | None, _STARTS_AT]
_HOURS = Field(gt=0, description="How long it lasts, in hours: 0.5 is 30 minutes")
Hours = Annotated[float, _HOURS]
OptionalHours = Annotated[float | None, _HOURS]
OptionalNotes = Annotated[str | None, Field(description="Notes (Markdown)")]
OptionalItemHours = Annotated[
    float | None,
    Field(gt=0, le=24, description="Time planned for it, in hours: 0.25 is 15 minutes"),
]
OptionalPresenterId = Annotated[
    int | None,
    Field(
        gt=0,
        description="Who presents it (user ID): someone who may see the "
        "project's meetings",
    ),
]


async def _meeting_to_change(
    client: OpenProjectClient, meeting_id: int, doing: str
) -> MeetingResource:
    """The meeting as it is before a write, on a version that writes them."""
    try:
        meeting = await client.get_meeting(meeting_id)
    except NotFound as e:
        raise _no_meeting(e, meeting_id, doing) from e
    compat.require_meeting_writes(meeting)
    return meeting


def _require_not_closed(meeting: MeetingResource) -> None:
    if meeting.get("state") == "closed":
        raise InvalidArgument(
            f"meeting #{meeting['id']} is closed, and OpenProject changes nothing in "
            "a closed meeting. Nothing was changed. If the user agrees, reopen it "
            "first with update_meeting, with state alone (open or in_progress)."
        )


def _taken(lost: Any) -> str:
    text = json.dumps(lost, ensure_ascii=False)
    return f"What it took away, which OpenProject doesn't keep: {text}"


def _with_taken(check: str, lost: Any) -> str:
    """``check`` for a write whose answer can't be read, with what it took
    away before it."""
    return f"{_taken(lost)}. {check}" if lost else check


@contextlib.contextmanager
def _sending(doing: str, done: str, check: str, lost: Any = None) -> Iterator[None]:
    """Around the request of a write: what to do when OpenProject refuses it
    because someone else changed the same thing, and when its answer is lost,
    so that nobody takes the write for not done. ``done`` is what OpenProject
    may have done, ``check`` how to see it, ``lost`` what it took away."""
    kept = f" {_taken(lost)}" if lost else ""
    try:
        yield
    except Conflict as e:
        raise tool_error(
            e,
            f"Failed to {doing}: {e}\n\nSomeone changed it at the same moment, so "
            f"this change was not made. {check}, and ask the user again if what "
            "they agreed to no longer fits.",
        ) from e
    except (TransportError, ServerError, UnreadableAnswer) as e:
        # An unreadable answer to a write says so itself.
        may = (
            "" if isinstance(e, UnreadableAnswer) else f"OpenProject may have {done}. "
        )
        raise tool_error(
            e, f"Failed to {doing}: {e}\n\n{may}{check} before retrying.{kept}"
        ) from e


@contextlib.contextmanager
def _reading(done: str, check: str) -> Iterator[None]:
    """Around reading the answer to a write that OpenProject made."""
    try:
        yield
    except Exception as e:
        raise after_write(e, done, check) from e


@AREA.tool(annotations=ADDITIVE, requires="meeting_writes")
async def create_meeting(
    project_id: Annotated[
        int, Field(gt=0, description="Project the meeting belongs to (project ID)")
    ],
    title: Annotated[
        str, Field(min_length=1, max_length=255, description="The meeting's title")
    ],
    starts_at: StartsAt,
    duration_hours: Hours = 1.0,
    location: Annotated[
        str | None,
        Field(description="A room, an address or a link to a call"),
    ] = None,
    participant_ids: Annotated[
        NonEmptyIdList,
        Field(
            description="Everyone who takes part (user IDs), the API key's user "
            "too if they do. Omit for the API key's user alone"
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> CreatedMeeting:
    """Create a single meeting, not a series, as a draft. Nobody is e-mailed:
    a new meeting has notifications off.

    Then fill its agenda with add_meeting_section and add_meeting_agenda_item.
    When it is ready, update_meeting opens it, and invites the participants if
    the user wants that.

    Needs the "Create meetings" permission and the project's Meetings module.
    """
    payload: dict[str, Any] = {
        "title": title,
        "startTime": meeting_queries.start(starts_at),
        "duration": meeting_queries.duration(duration_hours),
        "notify": False,
        "_links": {"project": {"href": f"/api/v3/projects/{project_id}"}},
    }
    if location:
        payload["location"] = location
    if participant_ids:
        payload["_links"]["participants"] = meeting_queries.users(participant_ids)
    # OpenProject says only "does not exist" of a project it doesn't find.
    await client.get_project(project_id)
    done = f"created a meeting in project #{project_id}"
    look = f'Look for it with list_meetings (project_id={project_id}, timing="all")'
    with _sending("create meeting", done, look):
        try:
            meeting = await client.create_meeting(payload)
        except AuthError as e:
            if e.status != 403:
                raise
            raise tool_error(
                e,
                f"Failed to create meeting: {e}\n\nEither the Meetings module is "
                f"off in project #{project_id}, or the API key's user lacks the "
                '"Create meetings" permission there; OpenProject doesn\'t say '
                "which. Nothing was created.",
            ) from e
    meeting_id = require_created(meeting, done, look)
    with _reading(f"created meeting #{meeting_id}", "Check it with get_meeting"):
        return meetings_mapping.created_meeting(meeting, participant_ids)


# What OpenProject e-mails the participants about.
_MAILED = {"title", "startTime", "duration", "location", "participants"}


def _series_id(meeting: MeetingResource) -> int | None:
    link = (meeting.get("_links") or {}).get("recurringMeeting") or {}
    return id_of_href(link.get("href"))


async def _notifies(client: OpenProjectClient, meeting: MeetingResource) -> bool:
    """Whether OpenProject e-mails about this meeting. A date of a series goes
    by the series (``get_meeting_series``)."""
    series = _series_id(meeting)
    if series is None:
        return meeting["notify"]
    return bool((await client.get_meeting_series(series)).get("notify"))


def _refuse_for_series(meeting: MeetingResource, now: bool) -> InvalidArgument:
    """The notifications of one date can't be switched."""
    return InvalidArgument(
        f"meeting #{meeting['id']} belongs to a meeting series, whose notifications "
        f"are {'on' if now else 'off'} for all its dates: OpenProject switches them "
        "only for the whole series, on its page in the web interface. Nothing was "
        "changed. Ask the user what they want."
    )


def _ask_about_mail(meeting: MeetingResource, about: str) -> InvalidArgument:
    """Notifications are on, and the call doesn't say whether to e-mail."""
    if _series_id(meeting) is not None:
        return InvalidArgument(
            f"meeting #{meeting['id']} belongs to a meeting series that has "
            f"notifications on, so OpenProject would e-mail its participants "
            f"{about}. Nothing was changed. Ask the user: pass notify=true to let "
            "it. To e-mail nobody, they first have to switch the notifications "
            "off for the whole series, on its page in the web interface."
        )
    return InvalidArgument(
        f"meeting #{meeting['id']} has notifications on, so OpenProject would "
        f"e-mail its participants {about}. Nothing was changed. Ask the user, "
        "then pass notify=true to let it, or notify=false to turn this "
        "meeting's notifications off and e-mail nobody."
    )


def _notifications(
    meeting: MeetingResource,
    now: bool,
    changed: set[str],
    state: str | None,
    notify: bool | None,
) -> bool:
    """Whether the change is one OpenProject invites people for; refuses one
    that would e-mail them although nobody asked for it. ``now``: whether
    notifications are on before it."""
    if notify not in (None, now) and _series_id(meeting) is not None:
        raise _refuse_for_series(meeting, now)
    opened = meeting.get("state") == "draft" and state in ("open", "in_progress")
    if now and notify is None and (opened or changed & _MAILED):
        raise _ask_about_mail(meeting, "about this change")
    turned_on = bool(notify) and not now
    return opened or turned_on or "participants" in changed


async def _participants_to_send(
    client: OpenProjectClient, meeting: MeetingResource, wanted: Sequence[int]
) -> Sequence[int]:
    """The participants to send for the list to become ``wanted``: all of
    them, or, on a version that only adds to the list, the new ones."""
    now = [person.id for person in meetings_mapping.participants(meeting)]
    if None in now:
        raise InvalidArgument(
            f"OpenProject doesn't show the API key everyone who takes part in "
            f"meeting #{meeting['id']}, and a new list would take whoever is "
            "hidden off it. Nothing was changed. The user can change the "
            "participants on the meeting's page in the web interface."
        )
    replaces = await compat.replaces_participants(client)
    if replaces is None:
        raise compat.FeatureUnavailable(
            "This server doesn't tell the API key its version or what its API "
            "offers, so op-mcp can't tell whether it would replace the "
            "participants or add to them. Nothing was changed. The user can "
            "change them on the meeting's page in the web interface."
        )
    if replaces:
        return wanted
    if any(person not in wanted for person in now):
        raise compat.FeatureUnavailable(
            f"{await compat.server_name(client)} can only add participants through "
            "its API, not take any off (17.6 and later can). Nothing was changed. "
            "Give everyone who is on the list now and the new ones, or ask the "
            "user to take people off on the meeting's page."
        )
    return [person for person in wanted if person not in now]


@AREA.tool(
    annotations=None, requires="meeting_writes", failing="update meeting #{meeting_id}"
)
async def update_meeting(
    meeting_id: MeetingId,
    title: Annotated[
        str | None, Field(min_length=1, max_length=255, description="New title")
    ] = None,
    starts_at: OptionalStartsAt = None,
    duration_hours: OptionalHours = None,
    location: Annotated[
        str | None, Field(description="New place; an empty text clears it")
    ] = None,
    participant_ids: Annotated[
        NonEmptyIdList,
        Field(
            description="Everyone who takes part (user IDs): replaces the whole "
            "list, so whoever isn't in it is taken off. To add someone, give the "
            "present participants (see get_meeting) too"
        ),
    ] = None,
    state: Annotated[
        State | None,
        Field(
            description="draft; open (published to the participants); "
            "in_progress (the only state outcomes can be recorded in); closed "
            "(nothing can be changed until it is reopened)"
        ),
    ] = None,
    notify: Annotated[
        bool | None,
        Field(
            description="Whether OpenProject e-mails the participants about this "
            "meeting, now and later. true only when the user asked for it: "
            "switching it on sends the invitations at once, a draft's too, so do "
            "it in the call that opens the meeting; then each change of time, "
            "place or participants sends an e-mail. Omit to keep it as it is"
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> UpdatedMeeting:
    """Change a meeting: its title, time, place, participants or state. Omitted
    parameters stay unchanged; at least one is needed.

    Nobody is e-mailed unasked. Notifications are off unless someone turned
    them on; where they are on, a change that OpenProject would e-mail people
    about is refused until notify says what the user wants.

    To cancel a meeting use delete_meeting. A date of a series is changed
    alone, not the series. Needs the "Edit meetings" permission.
    """
    doing = f"update meeting #{meeting_id}"
    payload: dict[str, Any] = {}
    if title is not None:
        payload["title"] = title
    if starts_at is not None:
        payload["startTime"] = meeting_queries.start(starts_at)
    if duration_hours is not None:
        payload["duration"] = meeting_queries.duration(duration_hours)
    if location is not None:
        payload["location"] = location or None
    changed = {*payload, *(["participants"] if participant_ids else [])}
    if not changed and state is None and notify is None:
        raise nothing_to_update(
            "title",
            "starts_at",
            "duration_hours",
            "location",
            "participant_ids",
            "state",
            "notify",
        )
    before = await _meeting_to_change(client, meeting_id, doing)
    if state is None or changed or notify is not None:
        _require_not_closed(before)
    now = await _notifies(client, before)
    invited = _notifications(before, now, changed, state, notify)
    if state is not None:
        payload["state"] = state
    if notify is not None and notify != now:
        payload["notify"] = notify
    if participant_ids:
        send = await _participants_to_send(client, before, participant_ids)
        if send:
            payload["_links"] = {"participants": meeting_queries.users(send)}
    check = f"Check it with get_meeting (meeting_id={meeting_id})"
    done = f"updated meeting #{meeting_id}"
    had = [person.id for person in meetings_mapping.participants(before)]
    lost = {"participant_ids": had} if participant_ids else None
    with _sending(doing, done, check, lost):
        meeting = await client.update_meeting(before, payload)
    check = _with_taken(check, lost)
    require_updated(meeting, done, check)
    with _reading(done, check):
        if participant_ids and not meetings_mapping.has_participants(
            meeting, participant_ids
        ):
            meeting = await client.get_meeting(meeting_id)
        on = now if _series_id(before) is not None else meeting["notify"]
        server, invitations = "", None
        if invited and on:
            server = await compat.server_name(client)
            invitations = await compat.sends_invitations(client)
        return meetings_mapping.updated_meeting(
            meeting,
            before,
            notify=on,
            asked=participant_ids,
            invited=invited,
            invitations=invitations,
            server=server,
        )


@AREA.tool(
    annotations=DESTRUCTIVE,
    requires="meeting_writes",
    failing="delete meeting #{meeting_id}",
)
async def delete_meeting(
    meeting_id: MeetingId,
    notify: Annotated[
        bool | None,
        Field(
            description="Only for a meeting with notifications on: true lets "
            "OpenProject e-mail the participants that it is cancelled, false "
            "e-mails nobody (not for a date of a series, whose notifications "
            "belong to the series)"
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> DeletedMeeting:
    """Cancel a meeting for good. It can't be undone, or read again.

    A single meeting is deleted with its agenda, notes, outcomes and files. A
    date of a series is cancelled alone: the series and its backlog stay. The
    answer names what went with it, but not the notes: if the user may want
    them, read the meeting with get_meeting first.

    Where notifications are on, OpenProject would e-mail a cancellation, so the
    call is refused until notify says what the user wants. Needs the "Delete
    meetings" permission; notify=false on such a meeting also "Edit meetings",
    since op-mcp switches its notifications off first.
    """
    doing = f"delete meeting #{meeting_id}"
    meeting = await _meeting_to_change(client, meeting_id, doing)
    if meeting.get("template") and _series_id(meeting) is not None:
        raise InvalidArgument(
            f"meeting #{meeting_id} is the template of a meeting series, which "
            "OpenProject deletes only with the series: on the series' page in the "
            "web interface."
        )
    notified = await _notifies(client, meeting)
    if notified and notify is None:
        raise _ask_about_mail(meeting, "that it is cancelled")
    if notify and not notified:
        raise InvalidArgument(
            f"meeting #{meeting_id} has notifications off, so OpenProject sends no "
            "cancellation, and turning them on would first send invitations. "
            "Nothing was deleted. Without notify, the meeting is cancelled and "
            "nobody is e-mailed: the user has to tell the participants."
        )
    if notified and not notify and _series_id(meeting) is not None:
        raise _refuse_for_series(meeting, notified)
    items, sections = await _whole_agenda(client, meeting_id)
    # Read before the delete: a meeting op-mcp can't show isn't deleted.
    deleted = meetings_mapping.deleted_meeting(
        meeting,
        items["_embedded"]["elements"],
        sections["_embedded"]["elements"],
        notified=bool(notify),
    )
    turned_off = ""
    if notified and not notify:
        _require_not_closed(meeting)
        done = f"turned the notifications of meeting #{meeting_id} off, and deleted nothing"
        look = f"Check it with get_meeting (meeting_id={meeting_id})"
        with _sending(doing, done, look):
            answer = await client.update_meeting(meeting, {"notify": False})
        require_updated(answer, done, look)
        if answer.get("notify") is not False:
            raise failure(
                OPENPROJECT_ERROR,
                f"Failed to {doing}: OpenProject left the meeting's notifications "
                "on although op-mcp switched them off, so it would e-mail a "
                "cancellation. Nothing was deleted. Ask the user whether to pass "
                "notify=true.",
            )
        turned_off = " after turning its notifications off"
    try:
        with _sending(
            doing,
            f"deleted meeting #{meeting_id}{turned_off}",
            f"Check with get_meeting (meeting_id={meeting_id}), which doesn't find "
            "it once it is deleted,",
            {
                "title": deleted.title,
                "agenda_items": [item.name for item in deleted.agenda_items],
            },
        ):
            await client.delete_meeting(meeting_id)
    except OpenProjectAPIError as e:
        if not turned_off:
            raise
        raise tool_error(
            e,
            f"Failed to {doing}: {e}\n\nThe meeting is still there, but its "
            "notifications are off now: op-mcp turned them off first.",
        ) from e
    return deleted


async def _section(
    client: OpenProjectClient, meeting_id: int, section_id: int, doing: str
) -> MeetingSection:
    try:
        return await client.get_meeting_section(meeting_id, section_id)
    except NotFound as e:
        raise tool_error(
            e,
            f"Failed to {doing}: {e}\n\nMeeting #{meeting_id} has no section "
            f"#{section_id}: get_meeting shows its sections. OpenProject 17.4 and "
            "17.5 don't take the backlog here.",
        ) from e


async def _agenda_item(
    client: OpenProjectClient, meeting_id: int, item_id: int, doing: str
) -> MeetingAgendaItem:
    try:
        return await client.get_meeting_agenda_item(meeting_id, item_id)
    except NotFound as e:
        raise tool_error(
            e,
            f"Failed to {doing}: {e}\n\nMeeting #{meeting_id} has no agenda item "
            f"#{item_id}: get_meeting shows its items.",
        ) from e


@AREA.tool(
    annotations=ADDITIVE,
    requires="meeting_writes",
    failing="add a section to meeting #{meeting_id}",
)
async def add_meeting_section(
    meeting_id: MeetingId,
    title: Annotated[
        str, Field(min_length=1, max_length=255, description="The section's title")
    ],
    client: OpenProjectClient = CLIENT,
) -> AddedMeetingSection:
    """Add a section to the end of a meeting's agenda, to group its items. An
    agenda needs none: items can stand without sections. Nobody is e-mailed.

    Needs the "Manage agendas" permission.
    """
    doing = f"add a section to meeting #{meeting_id}"
    _require_not_closed(await _meeting_to_change(client, meeting_id, doing))
    payload = {"title": title, "_links": {"meeting": _link("meetings", meeting_id)}}
    done = f"added a section to meeting #{meeting_id}"
    check = f"Check it with get_meeting (meeting_id={meeting_id})"
    with _sending(doing, done, check):
        section = await compat.create_meeting_section(client, meeting_id, payload)
    require_created(section, done, check)
    with _reading(done, check):
        return meetings_mapping.added_section(section)


@AREA.tool(
    annotations=DESTRUCTIVE,
    requires="meeting_writes",
    failing="delete section #{section_id} of meeting #{meeting_id}",
)
async def delete_meeting_section(
    meeting_id: MeetingId,
    section_id: Annotated[
        int, Field(gt=0, description="The section's ID (see get_meeting)")
    ],
    client: OpenProjectClient = CLIENT,
) -> DeletedMeetingSection:
    """Delete a section of a meeting's agenda and every item in it, with their
    notes and outcomes. It can't be undone; the answer gives the deleted items
    whole. Nobody is e-mailed.

    To keep items, first move them to another section with
    update_meeting_agenda_item. The backlog can't be deleted. Needs the "Manage
    agendas" permission.
    """
    doing = f"delete section #{section_id} of meeting #{meeting_id}"
    _require_not_closed(await _meeting_to_change(client, meeting_id, doing))
    section = await _section(client, meeting_id, section_id, doing)
    if section.get("backlog"):
        raise InvalidArgument(
            f"section #{section_id} is the backlog, which OpenProject doesn't "
            "delete. Delete its items one at a time with "
            "delete_meeting_agenda_item."
        )
    items = await client.get_meeting_agenda_items(meeting_id)
    # Read before the delete: a section op-mcp can't show isn't deleted.
    deleted = meetings_mapping.deleted_section(section, items["_embedded"]["elements"])
    with _sending(
        doing,
        f"deleted section #{section_id} with its items",
        f"Check it with get_meeting (meeting_id={meeting_id})",
        deleted.model_dump(mode="json")["items"],
    ):
        await compat.delete_meeting_section(client, meeting_id, section)
    return deleted


def _link(resource: str, number: int) -> dict[str, str]:
    return {"href": f"/api/v3/{resource}/{number}"}


@AREA.tool(
    annotations=ADDITIVE,
    requires="meeting_writes",
    failing="add an agenda item to meeting #{meeting_id}",
)
async def add_meeting_agenda_item(
    meeting_id: MeetingId,
    title: Annotated[
        str | None,
        Field(
            min_length=1,
            max_length=255,
            description="The topic. Give this or work_package_id",
        ),
    ] = None,
    work_package_id: Annotated[
        OptionalWorkPackageRef,
        Field(
            description="The work package to discuss, instead of a title: its "
            "ID, or a project-based ID such as 'PROJ-42'"
        ),
    ] = None,
    section_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Section to put it at the end of (see get_meeting). Omit "
            "for the agenda's last section. The backlog keeps a topic for later",
        ),
    ] = None,
    notes: OptionalNotes = None,
    duration_hours: OptionalItemHours = None,
    presenter_id: OptionalPresenterId = None,
    client: OpenProjectClient = CLIENT,
) -> AddedMeetingAgendaItem:
    """Add an item to a meeting's agenda: a topic with a title, or a work
    package to discuss. Items keep the order they are added in. Nobody is
    e-mailed.

    What a meeting decided goes in an outcome (add_meeting_outcome), not in the
    notes. Needs the "Manage agendas" permission.
    """
    if (title is None) == (work_package_id is None):
        raise InvalidArgument("give either title or work_package_id")
    doing = f"add an agenda item to meeting #{meeting_id}"
    wp_id = None
    if work_package_id is not None:
        wp_id = await work_package_refs.resolve(client, work_package_id)
    _require_not_closed(await _meeting_to_change(client, meeting_id, doing))
    links: dict[str, Any] = {"meeting": _link("meetings", meeting_id)}
    payload: dict[str, Any] = {"_links": links}
    if wp_id is None:
        payload |= {"itemType": "simple", "title": title}
    else:
        payload["itemType"] = "work_package"
        links["workPackage"] = _link("work_packages", wp_id)
    if section_id is not None:
        section = await _section(client, meeting_id, section_id, doing)
        links["section"] = {"href": section["_links"]["self"]["href"]}
    if notes:
        payload["notes"] = {"raw": notes}
    if duration_hours is not None:
        payload["durationInMinutes"] = meeting_queries.minutes(duration_hours)
    if presenter_id is not None:
        links["presenter"] = meeting_queries.user(presenter_id)
    done = f"added an item to the agenda of meeting #{meeting_id}"
    check = f"Check it with get_meeting (meeting_id={meeting_id})"
    with _sending(doing, done, check):
        item = await compat.create_meeting_agenda_item(client, meeting_id, payload)
    require_created(item, done, check)
    with _reading(done, check):
        return meetings_mapping.added_item(item)


@AREA.tool(
    annotations=None,
    requires="meeting_writes",
    failing="update agenda item #{agenda_item_id} of meeting #{meeting_id}",
)
async def update_meeting_agenda_item(
    meeting_id: MeetingId,
    agenda_item_id: AgendaItemId,
    title: Annotated[
        str | None,
        Field(
            min_length=1,
            max_length=255,
            description="New topic; not for an item that is a work package",
        ),
    ] = None,
    notes: Annotated[
        str | None,
        Field(
            description="The whole new notes (Markdown): they replace the old "
            "ones; an empty text clears them"
        ),
    ] = None,
    duration_hours: OptionalItemHours = None,
    presenter_id: OptionalPresenterId = None,
    section_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Move it to the end of this section (see get_meeting), "
            "or to the backlog to keep it for later",
        ),
    ] = None,
    clear: Annotated[
        list[Literal["duration", "presenter"]] | None,
        Field(
            description="Fields to empty: duration, presenter. (A parameter left "
            "out or null is left unchanged; it never clears.)"
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> UpdatedMeetingAgendaItem:
    """Change an item of a meeting's agenda, or move it to another section.
    Omitted parameters stay unchanged; to empty one, name it in clear. At least
    one is needed. Nobody is e-mailed.

    OpenProject keeps no copy of replaced notes: the answer gives them, so that
    they can be put back. Needs the "Manage agendas" permission.
    """
    doing = f"update agenda item #{agenda_item_id} of meeting #{meeting_id}"
    payload: dict[str, Any] = {}
    links: dict[str, Any] = {}
    if title is not None:
        payload["title"] = title
    if notes is not None:
        payload["notes"] = {"raw": notes}
    if duration_hours is not None:
        payload["durationInMinutes"] = meeting_queries.minutes(duration_hours)
    if presenter_id is not None:
        links["presenter"] = meeting_queries.user(presenter_id)
    for field, given in (("duration", duration_hours), ("presenter", presenter_id)):
        if field not in (clear or []):
            continue
        if given is not None:
            raise InvalidArgument(
                f"'{field}' is both set and in clear: pass a new value or clear "
                "it, not both"
            )
        if field == "duration":
            payload["durationInMinutes"] = None
        else:
            links["presenter"] = {"href": None}
    if not payload and not links and section_id is None:
        raise nothing_to_update(
            "title", "notes", "duration_hours", "presenter_id", "section_id", "clear"
        )
    _require_not_closed(await _meeting_to_change(client, meeting_id, doing))
    before = await _agenda_item(client, meeting_id, agenda_item_id, doing)
    if title is not None and before.get("itemType") == "work_package":
        raise InvalidArgument(
            f"agenda item #{agenda_item_id} is a work package, whose subject is its "
            "title. Nothing was changed. update_work_package changes the subject."
        )
    if section_id is not None:
        section = await _section(client, meeting_id, section_id, doing)
        links["section"] = {"href": section["_links"]["self"]["href"]}
    if links:
        payload["_links"] = links
    previous = None if notes is None else meetings_mapping.notes_of(before)
    done = f"updated agenda item #{agenda_item_id}"
    check = f"Check it with get_meeting (meeting_id={meeting_id})"
    with _sending(doing, done, check, previous and {"notes": previous}):
        item = await compat.update_meeting_agenda_item(
            client, meeting_id, before, payload
        )
    if previous:
        done += f" (its notes before: {json.dumps(previous, ensure_ascii=False)})"
    require_updated(item, done, check)
    with _reading(done, check):
        return meetings_mapping.updated_item(item, previous)


@AREA.tool(
    annotations=DESTRUCTIVE,
    requires="meeting_writes",
    failing="delete agenda item #{agenda_item_id} of meeting #{meeting_id}",
)
async def delete_meeting_agenda_item(
    meeting_id: MeetingId,
    agenda_item_id: AgendaItemId,
    client: OpenProjectClient = CLIENT,
) -> DeletedMeetingAgendaItem:
    """Delete an item from a meeting's agenda, with its notes and outcomes. It
    can't be undone; the answer gives the deleted item whole. An item that is a
    work package leaves the agenda, the work package stays. Nobody is e-mailed.

    To keep a topic for later, move it to the backlog with
    update_meeting_agenda_item instead. Needs the "Manage agendas" permission.
    """
    doing = f"delete agenda item #{agenda_item_id} of meeting #{meeting_id}"
    _require_not_closed(await _meeting_to_change(client, meeting_id, doing))
    item = await _agenda_item(client, meeting_id, agenda_item_id, doing)
    # Read before the delete: an item op-mcp can't show isn't deleted.
    deleted = meetings_mapping.deleted_item(item)
    with _sending(
        doing,
        f"deleted agenda item #{agenda_item_id}",
        f"Check it with get_meeting (meeting_id={meeting_id})",
        deleted.model_dump(mode="json"),
    ):
        await compat.delete_meeting_agenda_item(client, meeting_id, item)
    return deleted


@AREA.tool(
    annotations=ADDITIVE,
    requires="meeting_outcomes",
    failing="record an outcome for agenda item #{agenda_item_id}",
)
async def add_meeting_outcome(
    meeting_id: MeetingId,
    agenda_item_id: AgendaItemId,
    notes: Annotated[
        str | None,
        Field(
            min_length=1,
            description="What was noted or decided (Markdown). Give this or "
            "work_package_id",
        ),
    ] = None,
    kind: Annotated[
        Literal["information", "decision"],
        Field(description="What notes are: information (a note) or decision"),
    ] = "information",
    work_package_id: Annotated[
        OptionalWorkPackageRef,
        Field(
            description="The work package that follows from the item, instead of "
            "notes: its ID, or a project-based ID such as 'PROJ-42'. Create it "
            "first with create_work_package"
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> AddedMeetingOutcome:
    """Record an outcome for an agenda item: a note, a decision, or the work
    package that follows from it. An item can have several. Nobody is e-mailed.

    OpenProject takes outcomes only while the meeting is in progress: otherwise
    ask the user before you set that state with update_meeting. An outcome is
    changed or deleted only in the web interface, so agree on the text with the
    user first. Needs the "Manage outcomes" permission.
    """
    if (notes is None) == (work_package_id is None):
        raise InvalidArgument("give either notes or work_package_id")
    doing = f"record an outcome for agenda item #{agenda_item_id}"
    wp_id = None
    if work_package_id is not None:
        wp_id = await work_package_refs.resolve(client, work_package_id)
    meeting = await _meeting_to_change(client, meeting_id, doing)
    if (state := meeting.get("state")) != "in_progress":
        raise InvalidArgument(
            f"meeting #{meeting_id} is {state}, and OpenProject takes outcomes only "
            "while a meeting is in progress. Nothing was recorded. If the user "
            f"agrees, call update_meeting (meeting_id={meeting_id}, "
            'state="in_progress") first, and set the state back afterwards.'
        )
    item = await _agenda_item(client, meeting_id, agenda_item_id, doing)
    if ((item.get("_embedded") or {}).get("section") or {}).get("backlog"):
        raise InvalidArgument(
            f"agenda item #{agenda_item_id} is in the backlog, where OpenProject "
            "takes no outcomes. Nothing was recorded. Move it to a section of the "
            "agenda first, with update_meeting_agenda_item."
        )
    payload: dict[str, Any] = {
        "_links": {"agendaItem": _link("meeting_agenda_items", agenda_item_id)}
    }
    if wp_id is None:
        payload |= {"kind": kind, "notes": {"raw": notes}}
    else:
        payload["kind"] = "work_package"
        payload["_links"]["workPackage"] = _link("work_packages", wp_id)
    done = f"recorded an outcome for agenda item #{agenda_item_id}"
    check = f"Check it with get_meeting (meeting_id={meeting_id})"
    with _sending(doing, done, check):
        outcome = await client.create_meeting_outcome(payload)
    require_created(outcome, done, check)
    with _reading(done, check):
        return meetings_mapping.added_outcome(outcome)
