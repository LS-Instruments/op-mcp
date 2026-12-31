"""The results of the meeting tools (tools/meetings.py, #661).

What OpenProject's API gives of a meeting depends on its version: every
supported one gives the title, the time and the place; 17.4 added the state,
the participants, the series and the agenda, and 17.6 the outcomes. A part a
version doesn't give is null, never [], and a notice says so, so a missing
agenda can't read as an empty one.

The models hold what a tool that creates a meeting, fills its agenda or
records an outcome would return too: such a result can extend them. No hidden
fields. Left out, and minor to add: who wrote an item or an outcome, an item's
votes and the agenda's order by votes (18), and whether OpenProject e-mails
the participants.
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
