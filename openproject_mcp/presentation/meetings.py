"""The Markdown of the meeting results (tools/meetings.py, #661).

A time is printed as OpenProject sends it, in UTC, and says so. A duration is
in hours, as published, and in minutes, as people plan a meeting. What the
OpenProject version doesn't give reads "not given by this OpenProject", never
as empty; the notice says which version does.

The agenda is a list inside the detail: titles and names are printed as a list
prints them (``list_value``), and notes and outcomes keep their lines, each
after a mark (``marked_lines``), so a list or a table in them stays one and
none of their lines can read as an item of the agenda. The tools that write an
item, a section or an outcome print it the same way.

What a write took away is printed whole, since OpenProject keeps no copy, and
every answer about a meeting says whether the participants are e-mailed.
"""

from datetime import datetime

from openproject_mcp.presentation.attachments import attachment_entry
from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import (
    list_value,
    marked_lines,
    notices_block,
    one_line,
    pagination_footer,
    sent_time,
    truncation_warning,
)
from openproject_mcp.results import Ref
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
    WrittenMeeting,
)

NOUN = "meetings"
SINGULAR = "meeting"
NOT_GIVEN = "not given by this OpenProject"
WORK_PACKAGE = "work_package"


def _time(value: datetime | None) -> str:
    return "not set" if value is None else f"{sent_time(value)} (UTC)"


def _duration(hours: float | None) -> str:
    """Hours to every digit, as published, and as minutes: "1.5 h (90 min)"."""
    return "not set" if hours is None else f"{hours!r} h ({hours * 60:g} min)"


def _named(ref: Ref, what: str) -> str:
    """A person, project or work package by name and ID, as a list prints
    them."""
    if ref.id is None and ref.name is None:
        return f"hidden (a {what} you can't see)"
    name = list_value(ref.name) if ref.name else f"Unknown {what}"
    return name if ref.id is None else f"{name} (ID: {ref.id})"


def _series(meeting: MeetingSummary) -> str | None:
    """The series' ID, and its name if there is one; None for a single
    meeting."""
    series = meeting.series
    if series is None:
        return None
    name = f" {list_value(series.name)}" if series.name else ""
    return ("hidden" if series.id is None else f"#{series.id}") + name


def _entry(meeting: MeetingSummary) -> str:
    text = f"- **{list_value(meeting.title)}** (ID: {meeting.id})\n"
    text += f"  Starts: {_time(meeting.starts_at)}"
    text += f" | Duration: {_duration(meeting.duration_hours)}"
    if meeting.state is not None:
        text += f" | State: {one_line(meeting.state)}"
    text += f"\n  Project: {_named(meeting.project, 'project')}"
    if (series := _series(meeting)) is not None:
        text += f" | Series: {series}"
    if meeting.location is not None:
        text += f"\n  Location: {one_line(meeting.location)}"
    return text + "\n"


@render.register
def _(result: MeetingList) -> str:
    footer = pagination_footer(result.page, NOUN, singular=SINGULAR)
    end = footer + notices_block(result.notices)
    every = "all: past and upcoming" if result.timing == "all" else result.timing
    if not result.items:
        where = "on this page" if footer else "found"
        return f"✅ No meetings {where} ({every}).\n" + end
    text = f"✅ **Meetings ({every}):**\n\n"
    text += truncation_warning(result.page, NOUN, singular=SINGULAR)
    return text + "".join(_entry(meeting) for meeting in result.items) + end


def _work_package(kind: str, ref: Ref | None, indent: str) -> str:
    """The line of the work package an item or an outcome is, or names."""
    if ref is not None:
        return f"{indent}Work package: {_named(ref, 'work package')}\n"
    if kind == WORK_PACKAGE:
        return f"{indent}Work package: deleted\n"
    return ""


def _outcome(outcome: MeetingOutcome) -> str:
    text = f"  - Outcome #{outcome.id}: {one_line(outcome.kind)}\n"
    text += _work_package(outcome.kind, outcome.work_package, "    ")
    return text + (marked_lines(outcome.notes) if outcome.notes else "")


def _item(item: AgendaItem) -> str:
    title = f": **{list_value(item.title)}**" if item.title else ""
    text = f"- Item #{item.id}{title}\n"
    text += f"  Kind: {one_line(item.kind)}"
    if item.duration_hours is not None:
        text += f" | Duration: {_duration(item.duration_hours)}"
    if item.presenter is not None:
        text += f" | Presenter: {_named(item.presenter, 'user')}"
    text += "\n" + _work_package(item.kind, item.work_package, "  ")
    if item.notes:
        text += "  Notes:\n" + marked_lines(item.notes)
    if item.outcomes is None:
        return text + f"  Outcomes: {NOT_GIVEN}\n"
    if not item.outcomes:
        return text + "  Outcomes: none\n"
    return text + "  Outcomes:\n" + "".join(map(_outcome, item.outcomes))


def _section(section: AgendaSection) -> str:
    title = list_value(section.title) if section.title else "(no title)"
    total, shown = section.total_items, len(section.items)
    count = f"{total} item{'' if total == 1 else 's'}"
    if shown < total:
        count += f", {shown or 'none'} of them on this page"
    text = f"\n### Section #{section.id}: {title} ({count})\n"
    if section.backlog:
        text += "Backlog: topics kept for later, not on this meeting's agenda.\n"
    elif section.backlog is None:
        text += "Whether this is the backlog is unknown: OpenProject didn't "
        text += "list this section.\n"
    return text + "\n" * bool(section.items) + "".join(map(_item, section.items))


def _agenda(agenda: Agenda | None) -> str:
    if agenda is None:
        return f"**Agenda and outcomes**: {NOT_GIVEN}\n"
    later = sum(s.total_items for s in agenda.sections if s.backlog)
    own = agenda.total_items - later
    count = f"{own} item{'' if own == 1 else 's'}"
    if later:
        count += f", plus {later} in the backlog"
    text = f"## Agenda ({count})\n" + "".join(map(_section, agenda.sections))
    if not agenda.sections:
        text = "**Agenda**: empty\n"
    shown = sum(len(section.items) for section in agenda.sections)
    if agenda.offset == 0 and agenda.next_offset is None:
        return text  # the whole agenda: its heading and sections say so
    text += f"\n📄 **Pagination**: {shown} of {agenda.total_items} items in all"
    if later:
        text += ", the backlog's included"
    text += f", from offset {agenda.offset} on"
    if not shown:
        text += ", which is past the end"
    text += "\n"
    if agenda.next_offset is not None:
        text += f"   Use `offset={agenda.next_offset}` to see the next items\n"
    return text


@render.register
def _(result: Meeting) -> str:
    people, author = result.participants, result.author
    location = "not set" if result.location is None else result.location
    text = f"✅ **Meeting #{result.id}: {result.title}**\n\n"
    text += f"**Starts**: {_time(result.starts_at)}\n"
    text += f"**Duration**: {_duration(result.duration_hours)}\n"
    text += f"**Location**: {location}\n"
    text += f"**State**: {result.state or NOT_GIVEN}\n"
    text += f"**Project**: {_named(result.project, 'project')}\n"
    if result.agenda is None and result.series is None:
        text += f"**Series**: {NOT_GIVEN}\n"
    else:
        text += f"**Series**: {_series(result) or 'none, a single meeting'}\n"
    text += f"**Author**: {_named(author, 'user') if author else 'Unknown'}\n"
    text += f"**Created**: {sent_time(result.created_at)}\n"
    text += f"**Updated**: {sent_time(result.updated_at)}\n"
    if people:
        text += f"**Participants** ({len(people)}):\n"
        text += "".join(f"- {_named(person, 'user')}\n" for person in people)
    else:
        text += f"**Participants**: {NOT_GIVEN if people is None else 'none'}\n"
    if result.attachments:
        text += f"**Attachments** ({len(result.attachments)}):\n"
        files = (attachment_entry(file, listed=True) for file in result.attachments)
        text += "".join(files)
    else:
        text += "**Attachments**: none\n\n"
    return text + _agenda(result.agenda) + notices_block(result.notices)


# --- what the writing tools answer --------------------------------------------


def _people(label: str, people: list[Ref]) -> str:
    if not people:
        return f"**{label}**: none\n"
    text = f"**{label}** ({len(people)}):\n"
    return text + "".join(f"- {_named(person, 'user')}\n" for person in people)


def _written(meeting: WrittenMeeting) -> str:
    location = "not set" if meeting.location is None else meeting.location
    text = f"**Title**: {meeting.title}\n"
    text += f"**Starts**: {_time(meeting.starts_at)}\n"
    text += f"**Duration**: {_duration(meeting.duration_hours)}\n"
    text += f"**Location**: {location}\n"
    text += f"**State**: {meeting.state or NOT_GIVEN}\n"
    text += f"**Project**: {_named(meeting.project, 'project')}\n"
    text += f"**Series**: {_series(meeting) or 'none, a single meeting'}\n"
    text += _people("Participants", meeting.participants)
    if meeting.notify:
        text += "**Notifications**: on, OpenProject e-mails the participants\n"
    else:
        text += "**Notifications**: off, nobody was e-mailed\n"
    return text


@render.register
def _(result: CreatedMeeting) -> str:
    text = f"✅ Meeting #{result.id} created\n\n" + _written(result)
    return text + notices_block(result.notices)


@render.register
def _(result: UpdatedMeeting) -> str:
    text = f"✅ Meeting #{result.id} updated\n\n" + _written(result)
    text += _people("Taken off the participants", result.removed_participants)
    return text + notices_block(result.notices)


@render.register
def _(result: DeletedMeeting) -> str:
    series = result.series
    text = f"✅ Meeting #{result.id} "
    if series is None:
        text += "deleted, for good\n\n**Series**: none, a single meeting\n"
    else:
        name = f" {list_value(series.name)}" if series.name else ""
        number = "hidden" if series.id is None else f"#{series.id}"
        text += "cancelled, for good\n\n"
        text += f"**Series**: {number}{name}, whose other dates stay\n"
    text += f"**Title**: {result.title}\n"
    text += f"**Was to start**: {_time(result.starts_at)}\n"
    text += f"**Project**: {_named(result.project, 'project')}\n"
    if result.agenda_items:
        text += f"**Agenda items gone with it** ({len(result.agenda_items)}):\n"
        for item in result.agenda_items:
            title = "(no title to show)" if item.name is None else list_value(item.name)
            text += f"- {title} (ID: {item.id})\n"
    else:
        text += "**Agenda items gone with it**: none\n"
    outcomes = NOT_GIVEN if result.outcomes is None else result.outcomes
    text += f"**Outcomes gone with them**: {outcomes}\n"
    text += f"**Files gone with it**: {result.files}\n"
    if result.notified:
        return text + "**Notifications**: on, OpenProject e-mails a cancellation\n"
    return text + "**Notifications**: off, nobody was e-mailed\n"


def _of_meeting(meeting: Ref) -> str:
    return f"**Meeting**: {_named(meeting, 'meeting')}\n"


@render.register
def _(result: AddedMeetingSection) -> str:
    text = f"✅ Section #{result.id} added to the agenda\n\n"
    return text + f"**Title**: {result.title}\n" + _of_meeting(result.meeting)


@render.register
def _(result: DeletedMeetingSection) -> str:
    title = "(no title)" if result.title is None else result.title
    text = f"✅ Section #{result.id} deleted\n\n**Title**: {title}\n"
    text += _of_meeting(result.meeting)
    if not result.items:
        return text + "**Items deleted with it**: none\n"
    text += f"**Items deleted with it** ({len(result.items)}; OpenProject keeps no "
    return text + "copy):\n\n" + "".join(map(_item, result.items))


Placed = AddedMeetingAgendaItem | UpdatedMeetingAgendaItem | DeletedMeetingAgendaItem


def _placed(item: Placed) -> str:
    section = item.section
    name = list_value(section.name) if section.name else "(no title)"
    text = f"**Section**: {name} (ID: {section.id})\n" + _of_meeting(item.meeting)
    return text + "\n" + _item(item)


@render.register
def _(result: AddedMeetingAgendaItem) -> str:
    return "✅ Agenda item added\n\n" + _placed(result)


@render.register
def _(result: UpdatedMeetingAgendaItem) -> str:
    text = "✅ Agenda item updated\n\n" + _placed(result)
    if result.previous_notes is not None:
        text += "\n**Notes before the change** (OpenProject keeps no copy):\n"
        text += marked_lines(result.previous_notes)
    return text


@render.register
def _(result: DeletedMeetingAgendaItem) -> str:
    text = "✅ Agenda item deleted, with its outcomes (OpenProject keeps no copy)\n\n"
    return text + _placed(result)


@render.register
def _(result: AddedMeetingOutcome) -> str:
    item = result.agenda_item
    name = f" {list_value(item.name)}" if item.name else ""
    text = f"✅ Outcome recorded\n\n**Agenda item**: #{item.id}{name}\n\n"
    return text + _outcome(result)
