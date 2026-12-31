"""The results of the meeting tools (tools/meetings.py, #661).

What OpenProject's API gives of a meeting depends on its version: every
supported one gives the title, the time and the place; 17.4 added the state,
the participants, the series and the agenda, and 17.6 the outcomes. A part a
version doesn't give is null, never [], and a notice says so, so a missing
agenda can't read as an empty one.

The writing tools need 17.4, those for outcomes 17.6. Their results say what
OpenProject stored, whether it e-mails the participants, and what a delete or a
replaced value took away, since OpenProject gives none of that back. No hidden
fields. Left out, and minor to add: who wrote an item or an outcome, an item's
votes and the agenda's order by votes (18), and whether OpenProject e-mails
the participants of a meeting that is only read.
"""

from datetime import datetime

from pydantic import Field

from openproject_mcp.results.attachments import Attachment
from openproject_mcp.results.base import Notice, Page, Ref, ResultModel


class MeetingSummary(ResultModel):
    """A meeting as a list shows it."""

    id: int = Field(description="Meeting ID: what get_meeting takes as meeting_id.")
    title: str = Field(description="The meeting's title.")
    starts_at: datetime | None = Field(
        description="When it starts, in UTC; null for a template that has no time."
    )
    duration_hours: float | None = Field(
        description="How long it is planned to last, in hours; null when it isn't set."
    )
    location: str | None = Field(
        description="Where it takes place: a room, an address or a link to a "
        "call, as entered; null when it isn't set."
    )
    state: str | None = Field(
        description="draft (being prepared), open (published to the "
        "participants), in_progress (outcomes can be recorded) or closed; "
        "OpenProject may add others. Null before OpenProject 17.4."
    )
    project: Ref = Field(description="The project it belongs to.")
    series: Ref | None = Field(
        description="The meeting series it is a date of, by ID (OpenProject "
        "sends no name); null when it is a single meeting, and before "
        "OpenProject 17.4."
    )


class MeetingList(ResultModel):
    """The meetings list_meetings found."""

    timing: str = Field(
        description="Which meetings were asked for: upcoming, past or all."
    )
    items: list[MeetingSummary] = Field(description="The meetings.")
    page: Page = Field(description="Where these meetings sit in the whole list.")
    notices: list[Notice] = Field(
        description="What to know about this answer. Codes: "
        "not_given_by_version (this OpenProject doesn't give the state and the "
        "series), meetings_may_be_hidden (an empty list, which can leave "
        "meetings out)."
    )


class MeetingOutcome(ResultModel):
    """What was recorded for an agenda item: what the meeting decided, noted or
    agreed to do."""

    id: int = Field(description="Outcome ID.")
    kind: str = Field(
        description="information (a note), decision, or work_package (the "
        "outcome is a work package); OpenProject may add others."
    )
    notes: str | None = Field(
        description="The text recorded (Markdown); null when there is none."
    )
    work_package: Ref | None = Field(
        description="The work package of a work_package outcome; null for the "
        "other kinds, and when that work package was deleted."
    )


class AgendaItem(ResultModel):
    """An item of a meeting's agenda."""

    id: int = Field(description="Agenda item ID.")
    kind: str = Field(
        description="simple (a topic with a title) or work_package (the item is "
        "a work package); OpenProject may add others."
    )
    title: str | None = Field(
        description="The topic; null for an item that is a work package."
    )
    work_package: Ref | None = Field(
        description="The work package to discuss; null for a simple item, and "
        "when that work package was deleted."
    )
    notes: str | None = Field(
        description="The item's notes (Markdown); null when there are none."
    )
    duration_hours: float | None = Field(
        description="The time planned for it, in hours; null when it isn't set."
    )
    presenter: Ref | None = Field(description="Who presents it; null for nobody.")
    outcomes: list[MeetingOutcome] | None = Field(
        description="What was recorded for it, oldest first; [] when nothing "
        "was. Null before OpenProject 17.6, which doesn't give outcomes."
    )


class AgendaSection(ResultModel):
    """A section of a meeting's agenda."""

    id: int = Field(description="Section ID.")
    title: str | None = Field(
        description="The section's title; null for one without a title."
    )
    backlog: bool | None = Field(
        description="true for the backlog: topics kept for later, not on this "
        "meeting's agenda (a series has one for all its meetings). Null when "
        "that is unknown: OpenProject didn't list the section, because it was "
        "added while the agenda was read."
    )
    total_items: int = Field(
        description="How many items the section has, those outside this page included."
    )
    items: list[AgendaItem] = Field(
        description="Its items in the agenda's order, those of this page only."
    )


class Agenda(ResultModel):
    """A meeting's agenda: every section in order, and one page of its items."""

    sections: list[AgendaSection] = Field(
        description="Every section in the agenda's order, the backlog last, "
        "also those without items on this page; [] for an empty agenda. "
        "OpenProject 17.4 and 17.5 give the backlog only when it has items, "
        "and never a series' one with its meetings."
    )
    total_items: int = Field(
        description="How many items all the sections have, the backlog's "
        "included, though those aren't on this meeting's agenda: what offset "
        "counts through."
    )
    offset: int = Field(
        description="0-based index of this page's first item, counted through "
        "every section, the backlog's items last."
    )
    next_offset: int | None = Field(
        description="The offset to pass for the next items; null when there are "
        "no more."
    )


class Meeting(MeetingSummary):
    """A meeting with its participants, files and agenda."""

    author: Ref | None = Field(description="Who created it.")
    participants: list[Ref] | None = Field(
        description="The people invited, or noted as attending. Null before "
        "OpenProject 17.4."
    )
    attachments: list[Attachment] = Field(
        description="Every file attached to the meeting; [] when it has none."
    )
    agenda: Agenda | None = Field(
        description="Its agenda with the outcomes. Null before OpenProject "
        "17.4, which doesn't give it: the meeting may well have one."
    )
    created_at: datetime = Field(description="When it was created.")
    updated_at: datetime = Field(description="When it last changed.")
    notices: list[Notice] = Field(
        description="What to know about this answer. Codes: "
        "not_given_by_version (this OpenProject doesn't give the agenda, the "
        "outcomes, the participants, the state and the series), "
        "outcomes_not_given_by_version (it gives the agenda, but not the "
        "outcomes), series_backlog_not_given_by_version (it doesn't give the "
        "backlog of the meeting's series), meeting_template (a template, not a meeting that takes "
        "place)."
    )


class WrittenMeeting(MeetingSummary):
    """A meeting as OpenProject stored it."""

    participants: list[Ref] = Field(
        description="Everyone on the list of participants now."
    )
    notify: bool = Field(
        description="Whether OpenProject e-mails the participants about this "
        "meeting. false: nobody was e-mailed about this change."
    )
    notices: list[Notice] = Field(
        description="What to know about this answer. Codes: "
        "invitations_not_sent (notifications are on, but this change sent no "
        "invitations, or op-mcp can't tell), participants_differ (OpenProject "
        "kept another list of participants than the one given)."
    )


class CreatedMeeting(WrittenMeeting):
    """The meeting create_meeting created: a draft, its agenda still empty."""


class UpdatedMeeting(WrittenMeeting):
    """The meeting update_meeting changed, as it is now."""

    removed_participants: list[Ref] = Field(
        description="The people this change took off the list of participants; "
        "[] for nobody."
    )


class DeletedMeeting(ResultModel):
    """The meeting delete_meeting deleted or cancelled, and what went with
    it."""

    id: int = Field(description="ID of the meeting, which can't be read any more.")
    title: str = Field(description="Its title.")
    starts_at: datetime | None = Field(
        description="When it was to start, in UTC; null for a template without a time."
    )
    project: Ref = Field(description="The project it belonged to.")
    series: Ref | None = Field(
        description="The meeting series it was a date of, which goes on; null "
        "when it was a single meeting."
    )
    agenda_items: list[Ref] = Field(
        description="The agenda items that went with it, by ID and title (the "
        "work package's subject where the item is one)."
    )
    outcomes: int | None = Field(
        description="How many outcomes went with them; null before OpenProject "
        "17.6, which doesn't give them."
    )
    files: int = Field(description="How many attached files went with it.")
    notified: bool = Field(
        description="Whether OpenProject e-mails the participants that it is cancelled."
    )


class AddedMeetingSection(ResultModel):
    """The section add_meeting_section added to an agenda."""

    id: int = Field(description="Section ID: what takes a section_id.")
    title: str = Field(description="Its title.")
    meeting: Ref = Field(description="The meeting it belongs to.")


class DeletedMeetingSection(ResultModel):
    """The section delete_meeting_section deleted, with its items."""

    id: int = Field(description="ID of the deleted section.")
    title: str | None = Field(description="Its title; null if it had none.")
    meeting: Ref = Field(description="The meeting it belonged to.")
    items: list[AgendaItem] = Field(
        description="The agenda items deleted with it, whole: OpenProject keeps "
        "no copy. [] if it had none."
    )


class PlacedAgendaItem(AgendaItem):
    """An agenda item with the section and the meeting it is in."""

    section: Ref = Field(
        description="The section it is in, by ID; its name is null for one "
        "without a title."
    )
    meeting: Ref = Field(
        description="The meeting it belongs to; for an item of a series' "
        "backlog, the series' template."
    )


class AddedMeetingAgendaItem(PlacedAgendaItem):
    """The item add_meeting_agenda_item added to an agenda."""


class UpdatedMeetingAgendaItem(PlacedAgendaItem):
    """The agenda item update_meeting_agenda_item changed, as it is now."""

    previous_notes: str | None = Field(
        description="The notes this change replaced, whole: OpenProject keeps "
        "no copy. Null when the notes weren't changed or there were none."
    )


class DeletedMeetingAgendaItem(PlacedAgendaItem):
    """The agenda item delete_meeting_agenda_item deleted, whole, with its
    outcomes: OpenProject keeps no copy."""


class AddedMeetingOutcome(MeetingOutcome):
    """The outcome add_meeting_outcome recorded."""

    agenda_item: Ref = Field(
        description="The agenda item it was recorded for, by ID and title; the "
        "name is null for an item that is a work package."
    )
