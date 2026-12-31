"""Meetings, their agendas and outcomes. Part of OpenProjectClient (issue #35)."""

from typing import cast
from urllib.parse import urlencode

from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.api.types import (
    Collection,
    Meeting,
    MeetingAgendaItem,
    MeetingSection,
)


class MeetingsGateway(Transport):
    """Meetings (#661)."""

    async def get_meetings(
        self,
        filters: str | None = None,
        sort_by: str | None = None,
        offset: int | None = None,
        page_size: int | None = None,
    ) -> Collection[Meeting]:
        """One page of the meetings the API key can see: GET /meetings (15-18;
        the spec of 15 and 16 leaves it out). Cancelled meetings and templates
        are never listed. ``offset`` is OpenProject's 1-based page number."""
        params: dict[str, str | int] = {}
        if filters:
            params["filters"] = filters
        if sort_by:
            params["sortBy"] = sort_by
        if offset is not None:
            params["offset"] = offset
        if page_size is not None:
            params["pageSize"] = page_size
        endpoint = "/meetings"
        if params:
            endpoint += "?" + urlencode(params)
        result = await self._request("GET", endpoint)
        return cast(Collection[Meeting], normalize_collection(result))

    async def get_meeting(self, meeting_id: int) -> Meeting:
        """A meeting with its attachments, without its agenda: GET
        /meetings/{id} (15-18)."""
        return cast(Meeting, await self._request("GET", f"/meetings/{meeting_id}"))

    async def get_meeting_agenda_items(
        self, meeting_id: int
    ) -> Collection[MeetingAgendaItem]:
        """A meeting's agenda items, whole, without paging: GET
        /meetings/{id}/agenda_items (17.4+). They come by position, which counts
        from 1 in each section: group them by section for the agenda's order.
        From 17.6 on their outcomes are embedded and the backlog's items come
        last."""
        result = await self._request("GET", f"/meetings/{meeting_id}/agenda_items")
        return cast(Collection[MeetingAgendaItem], normalize_collection(result))

    async def get_meeting_sections(self, meeting_id: int) -> Collection[MeetingSection]:
        """A meeting's agenda sections in order, whole, without paging: GET
        /meetings/{id}/sections (17.4+), from 17.6 on with the backlog last."""
        result = await self._request("GET", f"/meetings/{meeting_id}/sections")
        return cast(Collection[MeetingSection], normalize_collection(result))
