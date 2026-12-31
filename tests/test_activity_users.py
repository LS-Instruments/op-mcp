"""Who made each activity of a work package (#355). Network-free.

OpenProject links an activity's user with its href alone, on every supported
version (the recorded work_package_activities and activity_comment_created
responses below). list_work_package_activities and add_work_package_comment
look each distinct user up once (services/users.py ``names``) and print the
name; a user the API key can't see, or whose lookup fails, keeps the "Unknown"
they printed before, and a lookup never fails the call. The activity list
gives each user's ID too ("Ada Lovelace (ID: 3)", "Unknown (ID: 5)"; #277
area 7).
"""

import asyncio
import json
from pathlib import Path

import pytest

from openproject_mcp.api.errors import OpenProjectAPIError, TransportError
from openproject_mcp.services import users as user_queries

CONTRACT = Path(__file__).resolve().parent / "contract" / "fixtures"
VERSIONS = sorted((d.name for d in CONTRACT.iterdir() if d.is_dir()), key=int)

ADA, ALAN, HIDDEN, GONE, SYSTEM = 3, 4, 5, 6, 1


def _recorded(version, name):
    return json.loads(
        (CONTRACT / version / f"{name}.json").read_text(encoding="utf-8")
    )["body"]


def _user(user_id, name):
    return {"_type": "User", "id": user_id, "name": name}


# What GET /users/{id} answers, per user: the System user's resource is the
# one an admin key reads (the recorded /users/me of the container's System
# user); a key that can't see a user gets 404 from 16.6.2 on.
USERS = {
    ADA: _user(ADA, "Ada Lovelace"),
    ALAN: _user(ALAN, "Alan Turing"),
    HIDDEN: OpenProjectAPIError(403, "You are not authorized to access this resource."),
    GONE: OpenProjectAPIError(404, "The requested resource could not be found."),
    SYSTEM: _recorded("18", "users_me_system"),
}


class _Client:
    """The activities of one work package, and the users by ID."""

    def __init__(self, activities=(), comment=None, users=None):
        self.activities = list(activities)
        self.comment = comment
        self.users = USERS if users is None else users
        self.user_reads = []
        self.in_flight = 0
        self.most_in_flight = 0

    async def get_work_package_activities(self, wp_id):
        return {"_embedded": {"elements": self.activities}}

    async def add_work_package_comment(self, **kwargs):
        return self.comment

    async def get_user(self, user_id):
        self.user_reads.append(user_id)
        self.in_flight += 1
        self.most_in_flight = max(self.most_in_flight, self.in_flight)
        try:
            await asyncio.sleep(0)  # let the other lookups start
            answer = self.users[user_id]
        finally:
            self.in_flight -= 1
        if isinstance(answer, Exception):
            raise answer
        return answer


def _activity(activity_id, user_id=None, **fields):
    links = {"self": {"href": f"/api/v3/activity/{activity_id}"}}
    if user_id is not None:
        links["user"] = {"href": f"/api/v3/users/{user_id}"}
    return {
        "_type": "Activity::Comment",
        "id": activity_id,
        "comment": {"format": "markdown", "raw": f"note {activity_id}", "html": ""},
        "details": [],
        "createdAt": "2026-12-05T21:08:11.501Z",
        "_links": links,
        **fields,
    }


async def _activities(tool_text, fake):
    return await tool_text("list_work_package_activities", fake, work_package_id=42)


def _by_lines(text):
    return [line for line in text.splitlines() if line.startswith("  By: ")]


# --- list_work_package_activities -----------------------------------------------------


async def test_one_lookup_per_user_however_many_activities(tool_text):
    fake = _Client([_activity(i, ADA) for i in range(1, 5)])
    text = await _activities(tool_text, fake)
    assert fake.user_reads == [ADA]
    assert _by_lines(text) == ["  By: Ada Lovelace (ID: 3)"] * 4


async def test_each_user_is_named(tool_text):
    fake = _Client([_activity(1, ADA), _activity(2, ALAN), _activity(3, ADA)])
    text = await _activities(tool_text, fake)
    assert sorted(fake.user_reads) == [ADA, ALAN]
    assert _by_lines(text) == [
        "  By: Ada Lovelace (ID: 3)",
        "  By: Alan Turing (ID: 4)",
        "  By: Ada Lovelace (ID: 3)",
    ]


async def test_the_full_line_format(tool_text):
    fake = _Client([_activity(7, ADA)])
    assert await _activities(tool_text, fake) == (
        "✅ Work Package #42 Activity (1):\n\n"
        "**Activity #7** - comment\n"
        "  By: Ada Lovelace (ID: 3)\n"
        "  Date: 2026-12-05T21:08:11.501Z\n"
        "  Comment: note 7\n"
        "\n"
        "\n📄 **Pagination**: Showing 1-1 of 1 activity total: the whole list\n"
    )


@pytest.mark.parametrize("hidden", [HIDDEN, GONE], ids=["403", "404"])
async def test_a_user_the_key_cant_see_stays_unknown(tool_text, hidden):
    fake = _Client([_activity(1, hidden), _activity(2, ADA), _activity(3, hidden)])
    text = await _activities(tool_text, fake)
    assert sorted(fake.user_reads) == sorted([hidden, ADA])
    assert _by_lines(text) == [
        f"  By: Unknown (ID: {hidden})",
        "  By: Ada Lovelace (ID: 3)",
        f"  By: Unknown (ID: {hidden})",
    ]


async def test_the_system_user_is_named_as_openproject_names_it(tool_text):
    # A key that can see every user reads the System user ("System"); a key
    # that can't gets 404 from 16.6.2 on, and "Unknown" (the 404 case above).
    fake = _Client([_activity(1, SYSTEM)])
    assert _by_lines(await _activities(tool_text, fake)) == ["  By: System (ID: 1)"]


async def test_an_activity_without_a_user_link_costs_no_lookup(tool_text):
    fake = _Client([_activity(1), _activity(2, ADA)])
    text = await _activities(tool_text, fake)
    assert fake.user_reads == [ADA]
    assert _by_lines(text) == ["  By: Unknown", "  By: Ada Lovelace (ID: 3)"]


async def test_a_titled_link_is_used_without_a_lookup(tool_text):
    # OpenProject 15-18 send no title; if one ever does, it is the name.
    activity = _activity(1, ADA)
    activity["_links"]["user"]["title"] = "Ada L."
    fake = _Client([activity])
    assert _by_lines(await _activities(tool_text, fake)) == ["  By: Ada L. (ID: 3)"]
    assert fake.user_reads == []


FAILED_LOOKUPS = {
    ADA: OpenProjectAPIError(500, "Server error"),
    ALAN: TransportError("Request timed out"),
    HIDDEN: _user(HIDDEN, "Grace Hopper"),
}


async def test_a_failed_lookup_leaves_its_user_unknown_and_lists_the_rest(
    tool_text,
):
    # The names only label activities already read: a 5xx or a timeout on one
    # user costs that user's name, not the listing or the other names.
    fake = _Client(
        [_activity(1, ADA), _activity(2, HIDDEN), _activity(3, ALAN)],
        users=FAILED_LOOKUPS,
    )
    text = await _activities(tool_text, fake)
    assert text.startswith("✅ Work Package #42 Activities (3):")
    assert sorted(fake.user_reads) == sorted([ADA, ALAN, HIDDEN])
    assert _by_lines(text) == [
        "  By: Unknown (ID: 3)",
        "  By: Grace Hopper (ID: 5)",
        "  By: Unknown (ID: 4)",
    ]


@pytest.mark.parametrize("version", VERSIONS)
async def test_recorded_activities_name_their_user(tool_text, version):
    """The recorded activities (made by the container's System user, /users/1)
    link the user with no title; its recorded resource names it."""
    activities = _recorded(version, "work_package_activities")["_embedded"]["elements"]
    assert all("title" not in a["_links"]["user"] for a in activities)
    me = _recorded(version, "users_me")
    fake = _Client(activities, users={me["id"]: me})
    text = await _activities(tool_text, fake)
    assert fake.user_reads == [me["id"]]
    by = f"  By: {me['name']} (ID: {me['id']})"
    assert _by_lines(text) == [by] * len(activities)


# --- add_work_package_comment -----------------------------------------------------------


async def _comment(tool_text, fake):
    return await tool_text(
        "add_work_package_comment", fake, work_package_id=42, comment="note"
    )


@pytest.mark.parametrize("version", VERSIONS)
async def test_the_comment_answer_names_who_posted_it(tool_text, version):
    created = _recorded(version, "activity_comment_created")
    assert "title" not in created["_links"]["user"]
    me = _recorded(version, "users_me")
    fake = _Client(comment=created, users={me["id"]: me})
    text = await _comment(tool_text, fake)
    assert fake.user_reads == [me["id"]]
    assert f"**Posted by**: {me['name']} (ID: {me['id']})\n" in text


async def test_the_comment_answer_keeps_unknown_for_a_hidden_poster(tool_text):
    fake = _Client(comment=_activity(9, GONE))
    assert f"**Posted by**: Unknown (ID: {GONE})\n" in await _comment(tool_text, fake)
    assert fake.user_reads == [GONE]


async def test_a_failed_lookup_doesnt_report_a_posted_comment_as_failed(tool_text):
    # The comment is stored: an error would invite a retry that posts it twice.
    fake = _Client(
        comment=_activity(9, ADA), users={ADA: OpenProjectAPIError(500, "Server error")}
    )
    text = await _comment(tool_text, fake)
    assert text.startswith("✅ Comment added to work package #42")
    assert f"**Posted by**: Unknown (ID: {ADA})\n" in text
    assert fake.user_reads == [ADA]


# --- services.users.names ---------------------------------------------------------------


async def test_names_reads_a_few_users_at_a_time():
    users = {i: _user(i, f"User {i}") for i in range(1, 21)}
    fake = _Client(users=users)
    found = await user_queries.names(fake, [*users, *users])
    assert found == {i: f"User {i}" for i in users}
    assert sorted(fake.user_reads) == list(users)
    assert fake.most_in_flight == user_queries.NAME_LOOKUPS


async def test_names_of_nobody_reads_nothing():
    fake = _Client()
    assert await user_queries.names(fake, []) == {}
    assert fake.user_reads == []


async def test_names_skips_a_user_whose_lookup_fails():
    fake = _Client(users=FAILED_LOOKUPS)
    found = await user_queries.names(fake, [ADA, ALAN, HIDDEN])
    assert found == {HIDDEN: "Grace Hopper"}
    assert sorted(fake.user_reads) == sorted([ADA, ALAN, HIDDEN])


async def test_a_failed_lookup_leaves_no_lookup_running():
    # One user fails among many: names() returns only once every lookup is
    # done, so none goes on after it.
    users = {i: _user(i, f"User {i}") for i in range(1, 21)}
    users[1] = OpenProjectAPIError(500, "Server error")
    fake = _Client(users=users)
    found = await user_queries.names(fake, users)
    reads = len(fake.user_reads)
    for _ in range(10):
        await asyncio.sleep(0)
    assert len(fake.user_reads) == reads == len(users)
    assert found == {i: f"User {i}" for i in range(2, 21)}


async def test_names_skips_a_user_without_a_name():
    fake = _Client(users={ADA: {"_type": "User", "id": ADA}})
    assert await user_queries.names(fake, [ADA]) == {}
