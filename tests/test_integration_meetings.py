"""The meeting tools against a real OpenProject (#661).

OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_meetings.py -m integration -v

The meetings are made in the container, with notifications off: 15 and 16
can't create one through the API. The recorded versions of 17 and 18 give the
agenda and the outcomes; 17.4 and 17.5 are covered offline
(tests/test_meetings.py, tests/test_meeting_writes.py). No test turns a
meeting's notifications on.
"""

import asyncio
import json
import secrets

import openproject_container as oc
import pytest

from openproject_mcp.client import OpenProjectClient

pytestmark = pytest.mark.integration

MISSING = 99_999_999
PERMISSIONS = "%i[view_meetings view_work_packages]"


async def test_meetings(openproject_instance, call_tool):
    if openproject_instance is None or not openproject_instance.container:
        pytest.skip("needs the container: 15 and 16 can't create meetings by API")
    major = int(openproject_instance.core_version.split(".")[0])
    project = await asyncio.to_thread(
        openproject_instance.create_scratch_project, "mcp-meetings"
    )
    pid = project["id"]
    reader, outsider = [
        await asyncio.to_thread(openproject_instance.create_user_with_token)
        for _ in range(2)
    ]
    ruby = f"""
project = Project.find({int(pid)}); admin = User.find_by(login: 'admin'); User.current = admin
project.enabled_module_names = (project.enabled_module_names + ['meetings']).uniq
project.save!
reader = User.find({int(reader["id"])})
{{reader.id => {PERMISSIONS}, {int(outsider["id"])} => %i[view_work_packages]}}.each do |user, permissions|
  role = ProjectRole.create!(name: "MCP {secrets.token_hex(4)} #{{user}}", permissions: permissions)
  Member.create!(project: project, principal: User.find(user), roles: [role])
end
now = Time.current.beginning_of_minute
ids = {{past: now - 2.days, running: now - 10.minutes, next: now + 1.day, later: now + 2.days}}.to_h do |key, start|
  meeting = Meeting.new(project: project, author: admin, title: "MCP #{{key}}", start_time: start, duration: 1.5,
                        state: :in_progress, location: 'Room 4')
  meeting.notify = false if meeting.respond_to?(:notify=)
  meeting.participants.build(user: reader, invited: true)
  meeting.save!(validate: false)
  [key, meeting.id]
end
puts 'JSON=' + ids.to_json
"""
    made = await asyncio.to_thread(
        oc.rails_runner, openproject_instance.container, ruby
    )
    line = next((x for x in made.stdout.splitlines() if x.startswith("JSON=")), None)
    assert line, made.stderr[-500:]
    ids = json.loads(line.removeprefix("JSON="))
    coming = {"meeting_id": ids["next"]}
    if major >= 17:
        await asyncio.to_thread(_fill_agenda, openproject_instance, ids["next"])

    async with (
        OpenProjectClient(openproject_instance.url, reader["api_key"]) as key,
        OpenProjectClient(openproject_instance.url, outsider["api_key"]) as outside,
    ):

        async def call(tool, client=key, **arguments):
            answer = await call_tool(tool, arguments, client)
            assert not answer.is_error, answer.content[0].text
            return answer.content[0].text, answer.structured_content

        async def listed(**arguments):
            _, data = await call("list_meetings", project_id=pid, **arguments)
            return [item["id"] for item in data["items"]]

        assert await listed() == [ids["running"], ids["next"], ids["later"]]
        assert await listed(timing="past") == [ids["running"], ids["past"]]
        assert await listed(timing="all", page_size=2, offset=2) == [
            ids["running"],
            ids["past"],
        ]
        text, data = await call("list_meetings", outside, project_id=pid)
        assert data["items"] == [] and '"View meetings"' in text

        text, meeting = await call("get_meeting", **coming)
        assert meeting["title"] == "MCP next" and meeting["location"] == "Room 4"
        assert meeting["duration_hours"] == 1.5
        assert meeting["project"]["id"] == pid
        if major < 17:
            assert meeting["agenda"] is None and meeting["participants"] is None
            assert "Agenda and outcomes**: not given by this OpenProject" in text
        else:
            assert meeting["state"] == "in_progress" and meeting["notices"] == []
            assert [p["id"] for p in meeting["participants"]] == [reader["id"]]
            section = meeting["agenda"]["sections"][0]
            assert [item["title"] for item in section["items"]] == ["One", "Two"]
            (outcome,) = section["items"][0]["outcomes"]
            assert outcome["kind"] == "decision"
            assert outcome["notes"].splitlines() == ["Buy two:", "one in May"]
            assert "    | Buy two:\n    | one in May\n" in text
            _, page = await call("get_meeting", **coming, offset=1, page_size=1)
            shown = page["agenda"]["sections"][0]["items"]
            assert [item["title"] for item in shown] == ["Two"]

        for client, number in ((outside, ids["next"]), (key, MISSING)):
            answer = await call_tool("get_meeting", {"meeting_id": number}, client)
            text = answer.content[0].text
            assert answer.is_error and text.startswith("Not found: "), text
        answer = await call_tool("list_meetings", {"project_id": MISSING}, key)
        assert answer.is_error and "Not found: " in answer.content[0].text


async def test_meeting_writes(openproject_instance, call_tool):
    """A meeting from its creation to its cancellation, by the tools alone."""
    if openproject_instance is None or not openproject_instance.container:
        pytest.skip("needs the container: it adds other people to a meeting")
    major = int(openproject_instance.core_version.split(".")[0])
    pid = (
        await asyncio.to_thread(
            openproject_instance.create_scratch_project, "mcp-meeting-writes"
        )
    )["id"]
    guest = await asyncio.to_thread(openproject_instance.create_user_with_token)
    ruby = f"""
project = Project.find({int(pid)}); admin = User.find_by(login: 'admin'); User.current = admin
project.enabled_module_names = (project.enabled_module_names + ['meetings']).uniq
project.save!
role = ProjectRole.create!(name: "MCP {secrets.token_hex(4)}", permissions: {PERMISSIONS})
Member.create!(project: project, principal: User.find({int(guest["id"])}), roles: [role])
puts 'JSON=' + {{admin: admin.id}}.to_json
"""
    made = await asyncio.to_thread(
        oc.rails_runner, openproject_instance.container, ruby
    )
    line = next((x for x in made.stdout.splitlines() if x.startswith("JSON=")), None)
    assert line, made.stderr[-500:]
    admin = json.loads(line.removeprefix("JSON="))["admin"]
    new = {
        "project_id": pid,
        "title": "MCP steering",
        "starts_at": "2031-03-04T14:00:00+01:00",
        "duration_hours": 1.5,
    }

    async with OpenProjectClient(
        openproject_instance.url, openproject_instance.api_key
    ) as client:

        async def call(tool, **arguments):
            answer = await call_tool(tool, arguments, client)
            assert not answer.is_error, answer.content[0].text
            return answer.structured_content

        async def refused(tool, **arguments):
            answer = await call_tool(tool, arguments, client)
            assert answer.is_error, answer.content[0].text
            return answer.content[0].text

        if major < 17:
            text = await refused("create_meeting", **new)
            assert text.startswith("Unavailable: ") and "17.4" in text, text
            return

        meeting = await call("create_meeting", **new, participant_ids=[admin])
        here = {"meeting_id": meeting["id"]}
        assert (meeting["state"], meeting["notify"]) == ("draft", False)
        assert meeting["starts_at"].startswith("2031-03-04T13:00:00")
        changed = await call(
            "update_meeting", **here, location="Room 4", participant_ids=[guest["id"]]
        )
        assert [p["id"] for p in changed["participants"]] == [guest["id"]]
        assert [p["id"] for p in changed["removed_participants"]] == [admin]
        assert changed["notices"] == [] and changed["notify"] is False

        first = await call("add_meeting_agenda_item", **here, title="One", notes="Old")
        section = await call("add_meeting_section", **here, title="Topics")
        second = await call(
            "add_meeting_agenda_item",
            **here,
            title="Two",
            section_id=section["id"],
            presenter_id=guest["id"],
            duration_hours=0.25,
        )
        assert second["presenter"]["id"] == guest["id"]
        on_first = {**here, "agenda_item_id": first["id"]}
        moved = await call(
            "update_meeting_agenda_item",
            **on_first,
            notes="New",
            section_id=section["id"],
        )
        assert moved["previous_notes"] == "Old"
        assert moved["section"]["id"] == section["id"]
        bare = await call(
            "update_meeting_agenda_item",
            **here,
            agenda_item_id=second["id"],
            clear=["duration", "presenter"],
        )
        assert bare["presenter"] is None and bare["duration_hours"] is None

        decision = {**on_first, "kind": "decision", "notes": "Buy two"}
        text = await refused("add_meeting_outcome", **decision)
        assert 'state="in_progress"' in text
        await call("update_meeting", **here, state="in_progress")
        outcome = await call("add_meeting_outcome", **decision)
        assert outcome["agenda_item"]["id"] == first["id"]

        await call("delete_meeting_agenda_item", **here, agenda_item_id=second["id"])
        await call("update_meeting", **here, state="closed")
        text = await refused("update_meeting", **here, title="No")
        assert "is closed" in text
        await call("update_meeting", **here, state="open")
        gone = await call("delete_meeting_section", **here, section_id=section["id"])
        (item,) = gone["items"]
        assert (item["notes"], item["outcomes"][0]["notes"]) == ("New", "Buy two")
        deleted = await call("delete_meeting", **here)
        assert deleted["notified"] is False and deleted["agenda_items"] == []
        assert (await refused("get_meeting", **here)).startswith("Not found: ")


def _fill_agenda(instance, meeting_id):
    """A section with two items, the first with a decision (17.6+)."""
    meeting = {"meeting": {"href": f"/api/v3/meetings/{meeting_id}"}}

    def made(path, body, **links):
        links = {name: {"href": f"/api/v3{href}"} for name, href in links.items()}
        if path != "/meeting_outcomes":
            links |= meeting
        return instance.request("POST", path, {**body, "_links": links})["id"]

    section = f"/meeting_sections/{made('/meeting_sections', {'title': 'Topics'})}"
    first, _ = [
        made("/meeting_agenda_items", {"title": title}, section=section)
        for title in ("One", "Two")
    ]
    decision = {"kind": "decision", "notes": {"raw": "Buy two:\none in May"}}
    item = f"/meeting_agenda_items/{first}"
    made("/meeting_outcomes", decision, agendaItem=item)
