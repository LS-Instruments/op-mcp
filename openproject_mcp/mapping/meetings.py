"""Meetings (``api.types.Meeting``) as the meeting tools' results (#661).

What a version doesn't send (``compat.sends_agenda``, ``sends_outcomes``) is
null, with a notice; ``server`` names OpenProject in it ("OpenProject
16.6.10", ``compat.server_name``).
"""

from collections.abc import Sequence
from typing import Any

from openproject_mcp import compat
from openproject_mcp.api.types import (
    Collection,
    Formattable,
    MeetingAgendaItem,
)
from openproject_mcp.api.types import Meeting as MeetingResource
from openproject_mcp.api.types import MeetingOutcome as OutcomeResource
from openproject_mcp.api.types import MeetingSection as SectionResource
from openproject_mcp.mapping.attachments import attachment
from openproject_mcp.mapping.base import (
    hours_of,
    id_of_href,
    page_of_window,
    ref_of_link,
    timestamp_of,
)
from openproject_mcp.results import Notice, Ref
from openproject_mcp.results.meetings import (
    AddedMeetingAgendaItem,
    AddedMeetingOutcome,
    AddedMeetingSection,
    Agenda,
    AgendaItem,
    AgendaSection,
    CreatedMeeting,
    DeletedMeeting,
    DeletedMeetingAgendaItem,
    DeletedMeetingSection,
    Meeting,
    MeetingList,
    MeetingOutcome,
    MeetingSummary,
    UpdatedMeeting,
    UpdatedMeetingAgendaItem,
)

_AGENDAS = ".".join(map(str, compat.MEETING_AGENDAS))
_OUTCOMES = ".".join(map(str, compat.MEETING_OUTCOMES))

# The notices' codes: a part this OpenProject's API doesn't give; a template;
# an empty list that may hide meetings.
NOT_GIVEN = "not_given_by_version"
OUTCOMES_NOT_GIVEN = "outcomes_not_given_by_version"
SERIES_BACKLOG_NOT_GIVEN = "series_backlog_not_given_by_version"
TEMPLATE = "meeting_template"
MAY_BE_HIDDEN = "meetings_may_be_hidden"
# Of a written meeting: notifications are on, but nobody was invited; the
# participants aren't the ones asked for.
INVITATIONS_NOT_SENT = "invitations_not_sent"
PARTICIPANTS_DIFFER = "participants_differ"


def _starting(server: str) -> str:
    """``server`` at the start of a sentence."""
    return server[:1].upper() + server[1:]


def _summary_fields(meeting: MeetingResource) -> dict[str, Any]:
    """The fields of ``MeetingSummary``. Before 17.4 the duration is a number
    of hours, from then on an ISO 8601 duration: ``hours_of`` reads both."""
    links = meeting.get("_links") or {}
    return {
        "id": meeting["id"],
        "title": meeting["title"],
        "starts_at": timestamp_of(meeting.get("startTime")),
        "duration_hours": hours_of(meeting.get("duration")),
        "location": meeting.get("location") or None,
        "state": meeting.get("state"),
        "project": ref_of_link(links.get("project")),
        "series": ref_of_link(links.get("recurringMeeting")),
    }


def meeting_list(
    result: Collection[MeetingResource], offset: int, *, timing: str, server: str
) -> MeetingList:
    """The window of ``timing`` meetings list_meetings fetched from ``offset``
    on."""
    elements = (result.get("_embedded") or {}).get("elements") or []
    page = page_of_window(result, offset)
    notices = []
    if any(not compat.sends_agenda(meeting) for meeting in elements):
        notices.append(
            Notice(
                code=NOT_GIVEN,
                field=None,
                message=f"{_starting(server)} doesn't say a meeting's state or "
                f"its series through its API; OpenProject {_AGENDAS} and later do.",
            )
        )
    if page.total == 0:
        notices.append(
            Notice(
                code=MAY_BE_HIDDEN,
                field=None,
                message="OpenProject leaves meetings out without a word where "
                "the project's Meetings module is off, or the API key's user "
                'lacks the "View meetings" permission in the project.',
            )
        )
    return MeetingList(
        timing=timing,
        items=[MeetingSummary(**_summary_fields(meeting)) for meeting in elements],
        page=page,
        notices=notices,
    )


def _raw(text: Formattable | None) -> str | None:
    return (text or {}).get("raw") or None


def _outcome(outcome: OutcomeResource) -> MeetingOutcome:
    links = outcome.get("_links") or {}
    return MeetingOutcome(
        id=outcome["id"],
        kind=outcome["kind"],
        notes=_raw(outcome.get("notes")),
        work_package=ref_of_link(links.get("workPackage")),
    )


def _item(item: MeetingAgendaItem) -> AgendaItem:
    links = item.get("_links") or {}
    minutes = item.get("durationInMinutes")
    outcomes = None
    if compat.sends_outcomes(item):
        embedded = (item.get("_embedded") or {}).get("outcomes") or []
        outcomes = [_outcome(outcome) for outcome in embedded]
    return AgendaItem(
        id=item["id"],
        kind=item["itemType"],
        title=item.get("title") or None,
        work_package=ref_of_link(links.get("workPackage")),
        notes=_raw(item.get("notes")),
        duration_hours=None if minutes is None else minutes / 60,
        presenter=ref_of_link(links.get("presenter")),
        outcomes=outcomes,
    )


def _agenda(
    items: Sequence[MeetingAgendaItem],
    sections: Sequence[SectionResource],
    offset: int,
    page_size: int,
) -> Agenda:
    """The page of ``page_size`` items from ``offset`` on, in their sections.

    OpenProject sends the whole agenda. The sections come in order, the items
    in order within each. An item of a section that isn't listed goes in one
    of its own at the end, named by the item's link, so that no item is lost.

    17.4 and 17.5 list every section but the backlog, without a flag, and send
    the items of both (meeting.rb, meeting_agenda_item.rb): a listed section
    isn't the backlog there, and the unlisted one is. Later versions list the
    backlog too, so a section missing there was added while op-mcp read the
    agenda, and whether it is the backlog is unknown.
    """
    # Section ID -> (its title, whether it is the backlog, its items).
    grouped: dict[int, tuple[str | None, bool | None, list[MeetingAgendaItem]]] = {
        section["id"]: (section.get("title") or None, section.get("backlog", False), [])
        for section in sections
    }
    for item in items:
        link = (item.get("_links") or {}).get("section") or {}
        section_id = _section_id(item)
        if section_id is None:
            raise ValueError(f"agenda item #{item['id']} is in no section")
        if section_id not in grouped:
            backlog = None if compat.sends_outcomes(item) else True
            grouped[section_id] = (link.get("title") or None, backlog, [])
        grouped[section_id][2].append(item)

    end = offset + page_size
    start = 0
    shown = []
    for section_id, (title, backlog, members) in grouped.items():
        window = members[max(offset - start, 0) : max(end - start, 0)]
        shown.append(
            AgendaSection(
                id=section_id,
                title=title,
                backlog=backlog,
                total_items=len(members),
                items=[_item(item) for item in window],
            )
        )
        start += len(members)
    return Agenda(
        sections=shown,
        total_items=start,
        offset=offset,
        next_offset=end if end < start else None,
    )


def lacks_series_backlog(
    meeting: MeetingResource, sections: Collection[SectionResource]
) -> bool:
    """Whether the meeting is a date of a series whose backlog this version
    leaves out (17.4 and 17.5). An agenda without sections doesn't tell."""
    return compat.is_series_date(meeting) and any(
        not compat.says_backlog(section)
        for section in sections["_embedded"]["elements"]
    )


def meeting(
    meeting: MeetingResource,
    items: Collection[MeetingAgendaItem] | None,
    sections: Collection[SectionResource] | None,
    *,
    offset: int,
    page_size: int,
    server: str,
) -> Meeting:
    """A meeting as get_meeting shows it, with ``page_size`` items of its
    agenda from ``offset`` on; ``items`` and ``sections`` are None where
    OpenProject doesn't give an agenda."""
    links = meeting.get("_links") or {}
    embedded = meeting["_embedded"]["attachments"]
    files = (embedded.get("_embedded") or {}).get("elements") or []
    notices = []
    if meeting.get("template"):
        notices.append(
            Notice(
                code=TEMPLATE,
                field=None,
                message="This is a template, which meetings are made from, not a "
                "meeting that takes place.",
            )
        )
    agenda = people = None
    if items is None or sections is None:
        notices.append(
            Notice(
                code=NOT_GIVEN,
                field=None,
                message=f"{_starting(server)} doesn't give a meeting's agenda, "
                "outcomes, participants, state or series through its API, so "
                "whether this one has them is unknown: see OpenProject's web "
                f"interface. OpenProject {_AGENDAS} and later give them (the "
                f"outcomes from {_OUTCOMES} on). It may even have been cancelled: "
                "list_meetings leaves cancelled meetings out.",
            )
        )
    else:
        people = participants(meeting)
        elements = items["_embedded"]["elements"]
        agenda = _agenda(elements, sections["_embedded"]["elements"], offset, page_size)
        if any(not compat.sends_outcomes(item) for item in elements):
            notices.append(
                Notice(
                    code=OUTCOMES_NOT_GIVEN,
                    field="agenda",
                    message=f"{_starting(server)} doesn't give the outcomes of "
                    "agenda items through its API, so whether any were recorded "
                    "is unknown: see OpenProject's web interface. OpenProject "
                    f"{_OUTCOMES} and later give them.",
                )
            )
        if lacks_series_backlog(meeting, sections):
            notices.append(
                Notice(
                    code=SERIES_BACKLOG_NOT_GIVEN,
                    field="agenda",
                    message=f"{_starting(server)} doesn't give the backlog of a "
                    "series with its meetings, so whether topics wait there is "
                    "unknown: see OpenProject's web interface. OpenProject "
                    f"{_OUTCOMES} and later give it.",
                )
            )
    fields: dict[str, Any] = {
        **_summary_fields(meeting),
        "author": ref_of_link(links.get("author")),
        "participants": people,
        "attachments": [attachment(file) for file in files],
        "agenda": agenda,
        "created_at": timestamp_of(meeting.get("createdAt")),
        "updated_at": timestamp_of(meeting.get("updatedAt")),
        "notices": notices,
    }
    return Meeting(**fields)


# --- what the writing tools answer --------------------------------------------


def participants(meeting: MeetingResource) -> list[Ref]:
    """A meeting's participants; one the API key can't see has no ID."""
    links = (meeting.get("_links") or {}).get("participants") or []
    return [ref_of_link(link) or Ref(id=None, name=None) for link in links]


def has_participants(meeting: MeetingResource, asked: Sequence[int]) -> bool:
    """Whether these are the meeting's participants, each once."""
    now = [person.id for person in participants(meeting)]
    return len(now) == len(set(now)) and set(now) == set(asked)


def _participants_differ(
    meeting: MeetingResource, asked: Sequence[int] | None
) -> list[Notice]:
    if asked is None or has_participants(meeting, asked):
        return []
    return [
        Notice(
            code=PARTICIPANTS_DIFFER,
            field="participants",
            message="These aren't exactly the participants asked for: compare "
            "the list with the one you gave.",
        )
    ]


def created_meeting(
    meeting: MeetingResource, asked: Sequence[int] | None
) -> CreatedMeeting:
    """``asked``: the IDs of the participants the call gave, if any."""
    return CreatedMeeting(
        **_written_fields(meeting), notices=_participants_differ(meeting, asked)
    )


def updated_meeting(
    meeting: MeetingResource,
    before: MeetingResource,
    *,
    notify: bool,
    asked: Sequence[int] | None,
    invited: bool,
    invitations: bool | None,
    server: str,
) -> UpdatedMeeting:
    """``notify``: whether OpenProject e-mails about the meeting, which a date
    of a series doesn't say itself on every version. ``asked``: the IDs of the participants the call gave. ``invited``:
    whether the change is one OpenProject invites people for, and
    ``invitations`` whether this version does (``compat.sends_invitations``)."""
    now = participants(meeting)
    ids = {person.id for person in now}
    notices = []
    if notify and invited:
        if compat.is_series_date(meeting) and asked is None:
            why = "OpenProject sends none for opening one date of a meeting series"
        elif invitations is False:
            why = f"{server} sends none for a meeting changed through its API"
        elif invitations is None:
            why = (
                "OpenProject may not have sent any: before "
                f"{'.'.join(map(str, compat.MEETING_INVITATIONS))} it sends none "
                "for a meeting changed through its API, and this server doesn't "
                "tell the API key its version"
            )
        else:
            why = None
        if why:
            notices.append(
                Notice(
                    code=INVITATIONS_NOT_SENT,
                    field="notify",
                    message=f"Don't count on invitations: {why}. They can be sent "
                    "from the meeting's page in OpenProject's web interface.",
                )
            )
    notices += _participants_differ(meeting, asked)
    return UpdatedMeeting(
        **{**_written_fields(meeting), "notify": notify},
        removed_participants=[
            person for person in participants(before) if person.id not in ids
        ],
        notices=notices,
    )


def _written_fields(meeting: MeetingResource) -> dict[str, Any]:
    return {
        **_summary_fields(meeting),
        "participants": participants(meeting),
        "notify": meeting["notify"],
    }


def deleted_meeting(
    meeting: MeetingResource,
    items: Sequence[MeetingAgendaItem],
    sections: Sequence[SectionResource],
    *,
    notified: bool,
) -> DeletedMeeting:
    """``meeting`` and its agenda, as they were before the delete. A series'
    backlog, which comes with each of its dates, stays with the series."""
    if compat.is_series_date(meeting):
        kept = {section["id"] for section in sections if section.get("backlog")}
        items = [item for item in items if _section_id(item) not in kept]
    gone = [_item(item) for item in items]
    outcomes = None
    if all(item.outcomes is not None for item in gone):
        outcomes = sum(len(item.outcomes or []) for item in gone)
    fields = _summary_fields(meeting)
    files = meeting["_embedded"]["attachments"]
    return DeletedMeeting(
        **{
            name: fields[name]
            for name in ("id", "title", "starts_at", "project", "series")
        },
        agenda_items=[
            Ref(
                id=item.id,
                name=item.title
                or (item.work_package.name if item.work_package else None),
            )
            for item in gone
        ],
        outcomes=outcomes,
        files=len((files.get("_embedded") or {}).get("elements") or []),
        notified=notified,
    )


def _section_id(item: MeetingAgendaItem) -> int | None:
    link = (item.get("_links") or {}).get("section") or {}
    return id_of_href(link.get("href"))


def _place(part: MeetingAgendaItem | SectionResource, name: str) -> Ref:
    """The section or meeting ``part`` links, which every one has."""
    ref = ref_of_link((part.get("_links") or {}).get(name))
    if ref is None:
        raise ValueError(f"#{part['id']} has no {name}")
    return ref


def added_section(section: SectionResource) -> AddedMeetingSection:
    return AddedMeetingSection(
        id=section["id"],
        title=section.get("title") or "",
        meeting=_place(section, "meeting"),
    )


def deleted_section(
    section: SectionResource, items: Sequence[MeetingAgendaItem]
) -> DeletedMeetingSection:
    return DeletedMeetingSection(
        id=section["id"],
        title=section.get("title") or None,
        meeting=_place(section, "meeting"),
        items=[_item(item) for item in items_of(section["id"], items)],
    )


def items_of(
    section_id: int, items: Sequence[MeetingAgendaItem]
) -> list[MeetingAgendaItem]:
    """The section's items, in the agenda's order."""
    return [item for item in items if _section_id(item) == section_id]


def _placed(item: MeetingAgendaItem) -> dict[str, Any]:
    return {
        **dict(_item(item)),
        "section": _place(item, "section"),
        "meeting": _place(item, "meeting"),
    }


def added_item(item: MeetingAgendaItem) -> AddedMeetingAgendaItem:
    return AddedMeetingAgendaItem(**_placed(item))


def updated_item(
    item: MeetingAgendaItem, previous_notes: str | None
) -> UpdatedMeetingAgendaItem:
    return UpdatedMeetingAgendaItem(**_placed(item), previous_notes=previous_notes)


def deleted_item(item: MeetingAgendaItem) -> DeletedMeetingAgendaItem:
    return DeletedMeetingAgendaItem(**_placed(item))


def notes_of(item: MeetingAgendaItem) -> str | None:
    """An item's notes, raw; None for none."""
    return _raw(item.get("notes"))


def added_outcome(outcome: OutcomeResource) -> AddedMeetingOutcome:
    item = ref_of_link((outcome.get("_links") or {}).get("agendaItem"))
    if item is None:
        raise ValueError(f"outcome #{outcome['id']} has no agenda item")
    return AddedMeetingOutcome(**dict(_outcome(outcome)), agenda_item=item)
