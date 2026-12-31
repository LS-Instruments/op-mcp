"""Meetings, their agendas and outcomes. Part of OpenProjectClient (issue #35)."""

from collections.abc import Mapping
from typing import Any, cast
from urllib.parse import urlencode

from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.api.types import (
    Collection,
    Meeting,
    MeetingAgendaItem,
    MeetingOutcome,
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

    async def get_meeting_agenda_item(
        self, meeting_id: int, item_id: int
    ) -> MeetingAgendaItem:
        """One item of the meeting, or of its series' backlog: GET
        /meetings/{id}/agenda_items/{id} (17.4+)."""
        endpoint = f"/meetings/{meeting_id}/agenda_items/{item_id}"
        return cast(MeetingAgendaItem, await self._request("GET", endpoint))

    async def get_meeting_section(
        self, meeting_id: int, section_id: int
    ) -> MeetingSection:
        """One section of the meeting: GET /meetings/{id}/sections/{id}
        (17.4+), the backlog too from 17.6 on."""
        endpoint = f"/meetings/{meeting_id}/sections/{section_id}"
        return cast(MeetingSection, await self._request("GET", endpoint))

    async def get_meeting_series(self, series_id: int) -> dict[str, Any]:
        """GET /recurring_meetings/{id} (17.4+). Its ``notify`` holds for each
        of its dates; before 17.6 a date gives its own instead, which
        OpenProject doesn't go by (meeting.rb and meeting_representer.rb in
        v17.4.0, v17.6.0 and v18.0.2)."""
        return await self._request("GET", f"/recurring_meetings/{series_id}")

    async def create_meeting(self, payload: Mapping[str, Any]) -> Meeting:
        """POST /meetings (17.4+). OpenProject makes every new meeting a draft
        with notifications off, whatever ``state`` and ``notify`` say."""
        return cast(Meeting, await self._request("POST", "/meetings", dict(payload)))

    async def update_meeting(
        self, current: Meeting, payload: Mapping[str, Any]
    ) -> Meeting:
        """PATCH /meetings/{id} (17.4+), with the lock version of ``current``:
        if someone changed the meeting since it was read, it is a Conflict,
        not a retry, since a list of participants made from the old state
        would undo their change."""
        return cast(
            Meeting,
            await self._patch_read(f"/meetings/{current['id']}", current, payload),
        )

    async def delete_meeting(self, meeting_id: int) -> bool:
        """DELETE /meetings/{id} (17.4+): deletes a single meeting; a date of
        a series stays in the series as cancelled, but isn't found any more."""
        await self._request("DELETE", f"/meetings/{meeting_id}")
        return True

    # The agenda's parts are written under the meeting on 17.4 and 17.5
    # (``meeting_id`` given), and under paths of their own from 17.6 on:
    # compat picks.

    async def create_meeting_section(
        self, payload: Mapping[str, Any], meeting_id: int | None = None
    ) -> MeetingSection:
        """POST /meeting_sections, or /meetings/{id}/sections."""
        endpoint = f"/meetings/{meeting_id}/sections"
        if meeting_id is None:
            endpoint = "/meeting_sections"
        return cast(
            MeetingSection, await self._request("POST", endpoint, dict(payload))
        )

    async def delete_meeting_section(
        self, section_id: int, meeting_id: int | None = None
    ) -> bool:
        """DELETE /meeting_sections/{id}, or /meetings/{id}/sections/{id}. The
        section's items go with it."""
        endpoint = f"/meetings/{meeting_id}/sections/{section_id}"
        if meeting_id is None:
            endpoint = f"/meeting_sections/{section_id}"
        await self._request("DELETE", endpoint)
        return True

    async def create_meeting_agenda_item(
        self, payload: Mapping[str, Any], meeting_id: int | None = None
    ) -> MeetingAgendaItem:
        """POST /meeting_agenda_items, or /meetings/{id}/agenda_items."""
        endpoint = f"/meetings/{meeting_id}/agenda_items"
        if meeting_id is None:
            endpoint = "/meeting_agenda_items"
        return cast(
            MeetingAgendaItem, await self._request("POST", endpoint, dict(payload))
        )

    async def update_meeting_agenda_item(
        self,
        current: MeetingAgendaItem,
        payload: Mapping[str, Any],
        meeting_id: int | None = None,
    ) -> MeetingAgendaItem:
        """PATCH /meeting_agenda_items/{id}, or
        /meetings/{id}/agenda_items/{id}, with the lock version of ``current``
        (``update_meeting``)."""
        item_id = current["id"]
        endpoint = f"/meetings/{meeting_id}/agenda_items/{item_id}"
        if meeting_id is None:
            endpoint = f"/meeting_agenda_items/{item_id}"
        return cast(
            MeetingAgendaItem, await self._patch_read(endpoint, current, payload)
        )

    async def delete_meeting_agenda_item(
        self, item_id: int, meeting_id: int | None = None
    ) -> bool:
        """DELETE /meeting_agenda_items/{id}, or
        /meetings/{id}/agenda_items/{id}. Its outcomes go with it."""
        endpoint = f"/meetings/{meeting_id}/agenda_items/{item_id}"
        if meeting_id is None:
            endpoint = f"/meeting_agenda_items/{item_id}"
        await self._request("DELETE", endpoint)
        return True

    async def create_meeting_outcome(
        self, payload: Mapping[str, Any]
    ) -> MeetingOutcome:
        """POST /meeting_outcomes (17.6+), refused unless the meeting is in
        progress."""
        return cast(
            MeetingOutcome,
            await self._request("POST", "/meeting_outcomes", dict(payload)),
        )

    async def _patch_read(
        self, endpoint: str, current: Mapping[str, Any], payload: Mapping[str, Any]
    ) -> dict[str, Any]:
        """PATCH with the lock version of ``current``, never retried."""

        async def as_read() -> Mapping[str, Any]:
            return current

        return await self._patch_with_lock(
            endpoint, as_read, payload, current=current, retries=0
        )
