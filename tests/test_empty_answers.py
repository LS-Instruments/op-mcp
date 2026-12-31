"""Empty answers to form reads, creates (#424) and updates (#431).
Network-free.

The HTTP layer is faked with aioresponses, so the real client, gateways and
tools run, and only OpenProject's answer is made up. Both cases were decided
by the maintainers on #424:

- A: OpenProject's forms are reads that go over POST (a dry run that saves
  nothing). An empty answer to one is the same Internal error naming
  OPENPROJECT_URL as an empty answer to a GET, and never says that a change
  may have been made.
- B: OpenProject answers every create with the item it created. A create
  whose success answer holds no item is an Internal error that says the item
  may have been created and how to check, before retrying (as after_write
  does), never "Work package #None created successfully".

Updates were decided the same way on #431: OpenProject answers every update
with the item as it stored it, so an update whose success answer holds no
item is an Internal error that says the change may have been made and how to
check it, never "Work package #None updated successfully!". A delete's 204
No Content is still its success.
"""

import re

import pytest
from aioresponses import aioresponses
from fastmcp.exceptions import ToolError
from fixtures import hal

from openproject_mcp.client import OpenProjectClient, UnreadableAnswer
from openproject_mcp.tool_errors import (
    OpError,
    answer_id,
    missing_item,
    require_created,
    require_updated,
)

BASE = "https://op.test"
API = f"{BASE}/api/v3"

# A success answer with no body, as a 201 or a 200 can carry.
EMPTY = [(200, ""), (201, ""), (204, ""), (200, "  \n")]


@pytest.fixture
async def client():
    async with OpenProjectClient(f"{BASE}/", "secret-key") as c:
        yield c


@pytest.fixture
def http():
    with aioresponses() as mocked:
        yield mocked


def _posts(http):
    """The URLs POSTed to, in the order made."""
    return [
        str(url)
        for (method, url), calls in http.requests.items()
        for _ in calls
        if method == "POST"
    ]


# --- A: form reads ------------------------------------------------------------

# Every form op-mcp reads: (gateway call, the form's URL).
FORM_READS = [
    pytest.param(
        lambda c: c.get_work_package_form(5, current={"id": 5, "lockVersion": 2}),
        f"{API}/work_packages/5/form",
        id="work-package-form",
    ),
    pytest.param(
        lambda c: c.get_create_form("tasks"),
        f"{API}/projects/tasks/work_packages/form",
        id="create-form",
    ),
    pytest.param(
        lambda c: c.get_create_form("tasks", scope="workspaces"),
        f"{API}/workspaces/tasks/work_packages/form",
        id="create-form-workspaces",
    ),
    pytest.param(
        lambda c: c.get_time_entry_activities(work_package_id=5),
        f"{API}/time_entries/form",
        id="time-entry-form",
    ),
    pytest.param(
        lambda c: c.create_work_package({"project": 1, "type": 2, "subject": "S"}),
        f"{API}/work_packages/form",
        id="create-work-package-form",
    ),
]


@pytest.mark.parametrize("status,body", EMPTY)
@pytest.mark.parametrize("call,url", FORM_READS)
async def test_an_empty_answer_to_a_form_read_names_the_address(
    client, http, call, url, status, body
):
    """As for a GET (#203): an error naming the setting and the extension's
    field. A form saves nothing, so nothing is to be checked before a retry,
    and a create whose form came back empty is never sent."""
    http.post(url, status=status, body=body)
    with pytest.raises(UnreadableAnswer) as exc:
        await call(client)
    text = str(exc.value)
    assert text.startswith(f"The answer to POST {url} (HTTP {status}, ")
    assert "is empty" in text
    assert "OPENPROJECT_URL" in text
    assert '"OpenProject address"' in text
    assert "before retrying" not in text
    assert _posts(http) == [url]  # no create after an empty form


@pytest.mark.parametrize("call,url", FORM_READS)
async def test_a_page_in_answer_to_a_form_read_changed_nothing(client, http, call, url):
    """A page in place of the form is an error naming the setting, as before
    #424, but no longer says the request may have changed something."""
    http.post(
        url,
        status=200,
        body="<html>Sign in</html>",
        headers={"Content-Type": "text/html"},
    )
    with pytest.raises(UnreadableAnswer) as exc:
        await call(client)
    text = str(exc.value)
    assert "OPENPROJECT_URL" in text
    assert "isn't OpenProject's JSON" in text
    assert "before retrying" not in text


async def test_a_form_is_still_read(client, http):
    """The form's answer as before: the activities it allows."""
    http.post(
        f"{API}/time_entries/form",
        payload={
            "_embedded": {
                "schema": {"activity": {"_embedded": {"allowedValues": [{"id": 3}]}}}
            }
        },
    )
    assert await client.get_time_entry_activities(project_id=4) == [{"id": 3}]


async def test_list_time_entry_activities_with_an_empty_form(client, http, tool_text):
    """The issue's example: "Unavailable" (no activities enabled) before;
    an Internal error naming OPENPROJECT_URL now."""
    http.post(f"{API}/time_entries/form", status=200, body="")
    with pytest.raises(ToolError) as exc:
        await tool_text("list_time_entry_activities", client, work_package_id=5)
    text = str(exc.value)
    assert text.startswith("Internal error: ")
    assert "is empty" in text
    assert "OPENPROJECT_URL" in text
    assert "before retrying" not in text


@pytest.mark.parametrize("arguments", [{"work_package_id": 5}, {"project_id": 4}])
async def test_allowed_values_with_an_empty_form(client, http, tool_text, arguments):
    """The edit form of a work package, and the create form of a project
    (OpenProject 15-16: no workspace endpoints in the spec)."""
    http.get(
        f"{API}/work_packages/5",
        payload={"id": 5, "lockVersion": 1, "_links": {}},
    )
    http.get(f"{API}/spec.json", payload={"paths": {}})
    http.post(re.compile(rf"{re.escape(API)}/.*form$"), status=200, body="")
    with pytest.raises(ToolError) as exc:
        await tool_text("get_work_package_allowed_values", client, **arguments)
    text = str(exc.value)
    assert text.startswith("Internal error: ")
    assert "is empty" in text
    assert "OPENPROJECT_URL" in text
    assert "before retrying" not in text


async def test_create_work_package_with_an_empty_form(client, http, tool_text):
    """Nothing was created: the error says so by not asking for a check."""
    http.post(f"{API}/work_packages/form", status=200, body="")
    with pytest.raises(ToolError) as exc:
        await tool_text(
            "create_work_package", client, project_id=1, subject="S", type_id=2
        )
    text = str(exc.value)
    assert text.startswith("Internal error: ")
    assert "OPENPROJECT_URL" in text
    assert "before retrying" not in text
    assert _posts(http) == [f"{API}/work_packages/form"]


# --- B: creates ---------------------------------------------------------------

# Every create tool: (tool, arguments, the create's URL, the other answers
# it needs, the start of the error after "Internal error: ", the check).
CREATES = [
    pytest.param(
        "create_work_package",
        {"project_id": 1, "subject": 'Fix "it"', "type_id": 2},
        f"{API}/work_packages",
        {f"{API}/work_packages/form": {"payload": {"_links": {}}}},
        "OpenProject may have created a work package in project #1",
        'Look for it with search_work_packages (query="Fix \\"it\\"", project_id=1)',
        id="create_work_package",
    ),
    pytest.param(
        "add_work_package_comment",
        {"work_package_id": 5, "comment": "Done"},
        f"{API}/work_packages/5/activities",
        {},
        "OpenProject may have posted the comment on work package #5",
        "Look for it with list_work_package_activities (work_package_id=5)",
        id="add_work_package_comment",
    ),
    pytest.param(
        "create_time_entry",
        {
            "work_package_id": 5,
            "hours": 1.5,
            "spent_on": "2026-12-01",
            "activity_id": 3,
        },
        f"{API}/time_entries",
        {},
        "OpenProject may have logged the time on work package #5",
        "Look for it with list_time_entries (work_package_id=5)",
        id="create_time_entry",
    ),
    pytest.param(
        "create_version",
        {"project_id": 4, "name": "1.0"},
        f"{API}/versions",
        {},
        'OpenProject may have created version "1.0" in project #4',
        "Look for it with list_versions (project_id=4)",
        id="create_version",
    ),
    pytest.param(
        "create_work_package_relation",
        {"from_id": 5, "to_id": 6, "type": "relates"},
        f"{API}/work_packages/5/relations",
        {},
        "OpenProject may have created the relation between work packages #5 and #6",
        "Look for it with list_work_package_relations (work_package_id=5)",
        id="create_work_package_relation",
    ),
    pytest.param(
        "upload_attachment",
        {"work_package_id": 7},
        f"{API}/work_packages/7/attachments",
        {},
        'OpenProject may have attached "notes.txt" to work package #7',
        "Look for it with list_attachments (work_package_id=7)",
        id="upload_attachment",
    ),
    pytest.param(
        "create_news",
        {"project_id": 4, "title": "T", "summary": "S", "description": "D"},
        f"{API}/news",
        {},
        "OpenProject may have created a news entry in project #4",
        "Look for it with list_news (project_id=4)",
        id="create_news",
    ),
    pytest.param(
        "add_work_package_watcher",
        {"work_package_id": 5, "user_id": 9},
        f"{API}/work_packages/5/watchers",
        {},
        "OpenProject may have added user #9 as a watcher of work package #5",
        "Check it with list_work_package_watchers (work_package_id=5)",
        id="add_work_package_watcher",
    ),
    pytest.param(
        "create_membership",
        {"project_id": 4, "user_id": 9, "role_ids": [3]},
        f"{API}/memberships",
        {},
        "OpenProject may have added user #9 to project #4",
        "Look for it with list_memberships (project_id=4)",
        id="create_membership",
    ),
    pytest.param(
        "create_membership",
        {"project_id": 4, "group_id": 8, "role_ids": [3]},
        f"{API}/memberships",
        {},
        "OpenProject may have added group #8 to project #4",
        "Look for it with list_memberships (project_id=4)",
        id="create_membership-group",
    ),
    pytest.param(
        "create_project",
        {"name": "Optics", "identifier": "optics"},
        f"{API}/projects",
        {},
        'OpenProject may have created the project "optics"',
        'Check it with get_project (project_id="optics")',
        id="create_project",
    ),
]


async def _create(tool_text, client, http, tmp_path, tool, arguments, url, others):
    """Call ``tool`` with its other requests answered; the error's text."""
    for other, payload in others.items():
        http.post(other, payload=payload)
    if tool == "upload_attachment":
        local = tmp_path / "notes.txt"
        local.write_text("notes", encoding="utf-8")
        arguments = {**arguments, "file_path": str(local)}
    with pytest.raises(ToolError) as exc:
        await tool_text(tool, client, **arguments)
    return str(exc.value)


@pytest.mark.parametrize("status,body", EMPTY)
@pytest.mark.parametrize("tool,arguments,url,others,done,check", CREATES)
async def test_a_create_answered_with_nothing_may_have_created_it(
    client,
    http,
    tool_text,
    tmp_path,
    tool,
    arguments,
    url,
    others,
    done,
    check,
    status,
    body,
):
    """Not "#None created successfully": an Internal error that says the item
    may exist and how to see it, so that a retry doesn't create it twice."""
    http.post(url, status=status, body=body)
    text = await _create(
        tool_text, client, http, tmp_path, tool, arguments, url, others
    )
    assert text == (
        f"Internal error: {done}, but its answer was empty. {check} before retrying."
    )
    assert _posts(http)[-1] == url  # nothing more after the create


@pytest.mark.parametrize("tool,arguments,url,others,done,check", CREATES)
async def test_a_create_answered_without_an_id_may_have_created_it(
    client, http, tool_text, tmp_path, tool, arguments, url, others, done, check
):
    """A JSON object without the item's ID holds no item either."""
    http.post(url, status=201, payload={"_type": "Unknown", "name": "x"})
    text = await _create(
        tool_text, client, http, tmp_path, tool, arguments, url, others
    )
    assert text == (
        f"Internal error: {done}, but its answer has no ID. {check} before retrying."
    )


async def test_no_status_is_set_on_a_work_package_that_came_back_empty(
    client, http, tool_text
):
    """create_work_package sets status_id with an update of the new work
    package; without its ID there is nothing to update."""
    http.post(f"{API}/work_packages/form", payload={"payload": {"_links": {}}})
    http.post(f"{API}/work_packages", status=201, body="")
    with pytest.raises(ToolError, match="may have created a work package"):
        await tool_text(
            "create_work_package",
            client,
            project_id=1,
            subject="S",
            type_id=2,
            status_id=7,
        )
    assert not [key for key in http.requests if key[0] == "PATCH"]


async def test_an_empty_answer_to_the_status_update_keeps_the_created_one(
    client, http, tool_text
):
    """The work package was created; an empty answer to setting its status
    must not turn the report into "Work package #None created"."""
    http.post(f"{API}/work_packages/form", payload={"payload": {"_links": {}}})
    http.post(
        f"{API}/work_packages",
        status=201,
        # As OpenProject 15-18 answer a create (hal.answered).
        payload=hal.answered(
            {
                "id": 77,
                "subject": "S",
                "lockVersion": 0,
                "_links": {"status": {"href": "/api/v3/statuses/1"}},
            }
        ),
    )
    http.patch(f"{API}/work_packages/77", status=200, body="")
    text = await tool_text(
        "create_work_package",
        client,
        project_id=1,
        subject="S",
        type_id=2,
        status_id=7,
    )
    assert text.startswith("✅ Work package #77 created successfully!")
    assert "#None" not in text
    assert "setting the status to #7 was empty" in text
    assert "get_work_package (work_package_id=77)" in text


@pytest.mark.parametrize(
    "answer", [{"_type": "Unknown"}, {"id": "77", "subject": "X"}, {"id": True}]
)
async def test_a_status_update_answered_without_an_id_keeps_the_created_one(
    client, http, tool_text, answer
):
    """The status update's answer holds the work package by the rule
    require_updated uses (an int ID, never a bool); without one, the report
    keeps the created work package and says what was wrong."""
    http.post(f"{API}/work_packages/form", payload={"payload": {"_links": {}}})
    http.post(
        f"{API}/work_packages",
        status=201,
        # As OpenProject 15-18 answer a create (hal.answered).
        payload=hal.answered(
            {
                "id": 77,
                "subject": "S",
                "lockVersion": 0,
                "_links": {"status": {"href": "/api/v3/statuses/1"}},
            }
        ),
    )
    http.patch(f"{API}/work_packages/77", status=200, payload=answer)
    text = await tool_text(
        "create_work_package",
        client,
        project_id=1,
        subject="S",
        type_id=2,
        status_id=7,
    )
    assert text.startswith("✅ Work package #77 created successfully!")
    assert "**Subject**: S" in text
    assert "#True" not in text and "#None" not in text
    assert "setting the status to #7 has no ID" in text
    assert "get_work_package (work_package_id=77)" in text


async def test_a_created_item_is_reported_as_before(client, http, tool_text):
    http.post(
        f"{API}/versions",
        status=201,
        payload={"id": 31, "name": "1.0", "status": "open", "sharing": "none"},
    )
    text = await tool_text("create_version", client, project_id=4, name="1.0")
    assert "**ID**: #31" in text


# --- require_created ----------------------------------------------------------


@pytest.mark.parametrize("answer", [{"id": 12}, {"id": 12, "name": "x"}])
def test_require_created_gives_the_id(answer):
    assert require_created(answer, "created x", "Check it") == 12


# Answers that hold no item, and what is wrong with each.
NO_ITEM = [
    ({}, "was empty"),
    (None, "was empty"),
    ([], "was empty"),
    ({"name": "x"}, "has no ID"),
    ({"id": None}, "has no ID"),
    ({"id": "12"}, "has no ID"),
    ({"id": True}, "has no ID"),  # bool is an int in Python
    ([{"id": 12}], "has no ID"),
]


@pytest.mark.parametrize("answer,what", NO_ITEM)
def test_answer_id_finds_no_item(answer, what):
    """answer_id and missing_item read an answer as require_created does."""
    assert answer_id(answer) is None
    assert missing_item(answer) == what


@pytest.mark.parametrize("answer", [{"id": 12}, {"id": 12, "name": "x"}])
def test_answer_id_gives_the_id(answer):
    assert answer_id(answer) == 12


@pytest.mark.parametrize("answer,what", NO_ITEM)
def test_require_created_refuses_an_answer_without_an_item(answer, what):
    with pytest.raises(OpError) as exc:
        require_created(answer, "created x in project #1", "Check it with y")
    assert exc.value.category == "Internal error"
    assert str(exc.value) == (
        f"Internal error: OpenProject may have created x in project #1, but its "
        f"answer {what}. Check it with y before retrying."
    )


# --- C: updates (#431) --------------------------------------------------------


def _patches(http):
    """The URLs PATCHed, in the order made."""
    return [
        str(url)
        for (method, url), calls in http.requests.items()
        for _ in calls
        if method == "PATCH"
    ]


# Every update tool: (tool, arguments, the URL it PATCHes, the reads before
# it, what OpenProject may have done, the check).
UPDATES = [
    pytest.param(
        "update_work_package_comment",
        {"work_package_id": 5, "activity_id": 7, "comment": "New"},
        f"{API}/activities/7",
        {
            f"{API}/activities/7": hal.comment_answer(
                {
                    "id": 7,
                    "comment": {"raw": "Old"},
                    "_links": {"workPackage": {"href": "/api/v3/work_packages/5"}},
                }
            )
        },
        "OpenProject may have updated comment #7 on work package #5 (its text "
        'before: "Old")',
        "Check it with list_work_package_activities (work_package_id=5)",
        id="update_work_package_comment",
    ),
    pytest.param(
        "update_work_package",
        {"work_package_id": 5, "subject": "New"},
        f"{API}/work_packages/5",
        {f"{API}/work_packages/5": {"id": 5, "lockVersion": 1, "_links": {}}},
        "OpenProject may have updated work package #5",
        "Check it with get_work_package (work_package_id=5)",
        id="update_work_package",
    ),
    pytest.param(
        "update_work_package",
        {"work_package_id": 5, "parent_id": 6},
        f"{API}/work_packages/5",
        {
            f"{API}/work_packages/5": {"id": 5, "lockVersion": 1, "_links": {}},
            f"{API}/work_packages/6": {"id": 6, "lockVersion": 1, "_links": {}},
        },
        "OpenProject may have updated work package #5",
        "Check it with get_work_package (work_package_id=5)",
        id="update_work_package-set-parent",
    ),
    pytest.param(
        "update_work_package",
        {"work_package_id": 5, "clear": ["parent"]},
        f"{API}/work_packages/5",
        {
            f"{API}/work_packages/5": {
                "id": 5,
                "lockVersion": 1,
                "_links": {"parent": {"href": "/api/v3/work_packages/6"}},
            },
            f"{API}/work_packages/6": {"id": 6, "lockVersion": 1, "_links": {}},
        },
        "OpenProject may have updated work package #5",
        "Check it with get_work_package (work_package_id=5)",
        id="update_work_package-remove-parent",
    ),
    pytest.param(
        "update_project",
        {"project_id": 4, "name": "Optics"},
        f"{API}/projects/4",
        {f"{API}/projects/4": {"id": 4, "name": "Old", "_links": {}}},
        "OpenProject may have updated project #4",
        "Check it with get_project (project_id=4)",
        id="update_project",
    ),
    pytest.param(
        "archive_project",
        {"project_id": 4},
        f"{API}/projects/4",
        {},
        "OpenProject may have archived project #4",
        "Check it with list_projects (active_only=false), as an administrator: "
        "nobody else sees an archived project",
        id="archive_project",
    ),
    pytest.param(
        "unarchive_project",
        {"project_id": 4},
        f"{API}/projects/4",
        {},
        "OpenProject may have restored project #4",
        "Check it with get_project (project_id=4)",
        id="unarchive_project",
    ),
    pytest.param(
        "update_time_entry",
        {"time_entry_id": 7, "hours": 2.0},
        f"{API}/time_entries/7",
        {f"{API}/time_entries/7": {"id": 7, "lockVersion": 0, "_links": {}}},
        "OpenProject may have updated time entry #7",
        "Look for time entry #7 with list_time_entries, filtered by its "
        "work_package_id, user_id or from_date/to_date",
        id="update_time_entry",
    ),
    pytest.param(
        "update_membership",
        {"membership_id": 40, "role_ids": [3]},
        f"{API}/memberships/40",
        {f"{API}/memberships/40": {"id": 40, "_links": {}}},
        "OpenProject may have updated membership #40",
        "Check it with get_membership (membership_id=40)",
        id="update_membership",
    ),
    pytest.param(
        "update_work_package_relation",
        {"relation_id": 31, "description": "Blocked by the order"},
        f"{API}/relations/31",
        {f"{API}/relations/31": {"id": 31, "type": "relates", "_links": {}}},
        "OpenProject may have updated relation #31",
        "Check it with get_work_package_relation (relation_id=31)",
        id="update_work_package_relation",
    ),
    pytest.param(
        "update_news",
        {"news_id": 12, "title": "T"},
        f"{API}/news/12",
        {f"{API}/news/12": {"id": 12, "title": "Old", "_links": {}}},
        "OpenProject may have updated news entry #12",
        "Check it with get_news (news_id=12)",
        id="update_news",
    ),
]

# Answers the rescheduling watch of a parent change reads (#176): no
# relations, no children. Nor any subproject, for the archiving (#541).
EMPTY_COLLECTION = {"_type": "Collection", "total": 0, "count": 0, "_embedded": {}}


async def _update(tool_text, client, http, tool, arguments, reads):
    """Call ``tool`` with its reads answered; the error's text."""
    for url, payload in reads.items():
        http.get(url, payload=payload, repeat=True)
    http.get(
        re.compile(rf"{re.escape(API)}/(projects|relations|work_packages)\?.*"),
        payload={**EMPTY_COLLECTION, "_embedded": {"elements": []}},
        repeat=True,
    )
    with pytest.raises(ToolError) as exc:
        await tool_text(tool, client, **arguments)
    return str(exc.value)


@pytest.mark.parametrize("status,body", EMPTY)
@pytest.mark.parametrize("tool,arguments,url,reads,done,check", UPDATES)
async def test_an_update_answered_with_nothing_may_have_changed_it(
    client, http, tool_text, tool, arguments, url, reads, done, check, status, body
):
    """Not "#None updated successfully" or "Name: N/A": an Internal error
    that says the change may be made and how to see it, before retrying."""
    http.patch(url, status=status, body=body)
    text = await _update(tool_text, client, http, tool, arguments, reads)
    assert text == (
        f"Internal error: {done}, but its answer was empty. {check} before retrying."
    )
    assert _patches(http) == [url]  # one PATCH, no retry


@pytest.mark.parametrize("tool,arguments,url,reads,done,check", UPDATES)
async def test_an_update_answered_without_an_id_may_have_changed_it(
    client, http, tool_text, tool, arguments, url, reads, done, check
):
    """A JSON object without the item's ID holds no item either."""
    http.patch(url, status=200, payload={"_type": "Unknown", "name": "x"})
    text = await _update(tool_text, client, http, tool, arguments, reads)
    assert text == (
        f"Internal error: {done}, but its answer has no ID. {check} before retrying."
    )


async def test_an_empty_answer_after_dropping_a_read_only_progress(
    client, http, tool_text
):
    """update_work_package retries without percentage_done when OpenProject
    refuses it as read-only; an empty answer to the retry is the same
    error, not "the other fields were updated"."""
    http.get(
        f"{API}/work_packages/5",
        payload={"id": 5, "lockVersion": 1, "_links": {}},
        repeat=True,
    )
    http.patch(
        f"{API}/work_packages/5",
        status=422,
        payload={
            "_type": "Error",
            "errorIdentifier": "urn:openproject-org:api:v3:errors:PropertyIsReadOnly",
            "message": "% Complete is not writable.",
            "_embedded": {"details": {"attribute": "percentageDone"}},
        },
    )
    http.patch(f"{API}/work_packages/5", status=200, body="")
    with pytest.raises(ToolError) as exc:
        await tool_text(
            "update_work_package",
            client,
            work_package_id=5,
            subject="New",
            percentage_done=50,
        )
    assert str(exc.value) == (
        "Internal error: OpenProject may have updated work package #5, but its "
        "answer was empty. Check it with get_work_package (work_package_id=5) "
        "before retrying."
    )
    assert len(_patches(http)) == 2


async def test_an_updated_item_is_reported_as_before(client, http, tool_text):
    http.get(f"{API}/projects/4", payload={"id": 4, "name": "Old", "_links": {}})
    http.patch(
        f"{API}/projects/4",
        payload={
            "_type": "Project",
            "id": 4,
            "name": "Optics",
            "identifier": "optics",
            "active": True,
            "public": False,
            "description": {"format": "markdown", "raw": "", "html": ""},
            "createdAt": "2026-10-01T08:00:00.431Z",
            "updatedAt": "2026-11-02T09:30:00.120Z",
            "_links": {
                "self": {"href": "/api/v3/projects/4", "title": "Optics"},
                "parent": {"href": None},
            },
        },
    )
    text = await tool_text("update_project", client, project_id=4, name="Optics")
    assert text.startswith("✅ Project #4 updated successfully!")
    assert "**Name**: Optics" in text


@pytest.mark.parametrize("status,body", [(204, ""), (200, ""), (200, "{}")])
async def test_a_delete_answered_with_nothing_still_succeeds(
    client, http, tool_text, status, body
):
    """The transport is unchanged (#431): a delete's 204 No Content, or any
    empty success answer to a DELETE, is its success."""
    http.delete(f"{API}/news/12", status=status, body=body)
    text = await tool_text("delete_news", client, news_id=12)
    assert "12" in text


# --- require_updated ----------------------------------------------------------


@pytest.mark.parametrize("answer", [{"id": 12}, {"id": 12, "name": "x"}])
def test_require_updated_gives_the_id(answer):
    assert require_updated(answer, "updated x #12", "Check it") == 12


@pytest.mark.parametrize(
    "answer,what",
    [
        ({}, "was empty"),
        (None, "was empty"),
        ([], "was empty"),
        ({"name": "x"}, "has no ID"),
        ({"id": None}, "has no ID"),
        ({"id": "12"}, "has no ID"),
        ({"id": True}, "has no ID"),  # bool is an int in Python
        ([{"id": 12}], "has no ID"),
    ],
)
def test_require_updated_refuses_an_answer_without_an_item(answer, what):
    with pytest.raises(OpError) as exc:
        require_updated(answer, "updated x #12", "Check it with get_x (x_id=12)")
    assert exc.value.category == "Internal error"
    assert str(exc.value) == (
        f"Internal error: OpenProject may have updated x #12, but its answer "
        f"{what}. Check it with get_x (x_id=12) before retrying."
    )
