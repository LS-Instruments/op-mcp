"""Meeting tools: what is coming up, on the agenda and decided (#661)."""

import asyncio
from typing import Annotated, cast

from pydantic import Field

from openproject_mcp import compat
from openproject_mcp.api.errors import NotFound
from openproject_mcp.api.types import (
    Collection,
    MeetingAgendaItem,
    MeetingSection,
)
from openproject_mcp.api.types import Meeting as MeetingResource
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import meetings as meetings_mapping
from openproject_mcp.params import READ_ONLY
from openproject_mcp.registry import Area
from openproject_mcp.results.meetings import Meeting, MeetingList
from openproject_mcp.services import meetings as meeting_queries
from openproject_mcp.services.meetings import Timing
from openproject_mcp.tool_errors import tool_error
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
        raise tool_error(
            e,
            f"Failed to get meeting #{meeting_id}: {e}\n\nIt doesn't exist or was "
            "cancelled, its project's Meetings module is off, or the API key's "
            'user lacks the "View meetings" permission there; OpenProject '
            "doesn't say which.",
        ) from e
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
