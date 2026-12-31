"""update_work_package_comment (#59): replacing the text of a comment, which
OpenProject keeps no copy of. Network-free.

OpenProject 15-18 answer alike. They take the edit by the activity's ID alone,
and also add a text to an activity that only records changes, for whoever made
them: the tool reads the activity first, and refuses that and another work
package's comment.
"""

import copy
import json
import re

import aiohttp
import pytest
from aioresponses import aioresponses
from fastmcp.exceptions import ToolError
from fixtures import hal
from pydantic import ValidationError
from result_cases import FIXTURES, VERSIONS, load
from tool_args import validate_args

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.mapping import id_of_href
from openproject_mcp.tools import work_packages

TOOL = "update_work_package_comment"
LEAD = "Failed to update comment #7 on work package #5: "
LOOK = "list_work_package_activities (work_package_id=5)"


def _activity(raw="Old *text*", *, wp_id=5, internal=False, **fields):
    return hal.comment_answer(
        {
            "id": 7,
            "comment": {"format": "markdown", "raw": raw},
            "internal": internal,
            "_links": {
                "user": {"href": "/api/v3/users/3"},
                "workPackage": {"href": f"/api/v3/work_packages/{wp_id}"},
            },
            **fields,
        }
    )


class _Comments:
    """GET answers ``before`` and PATCH ``after`` (by default ``before`` with
    the new text), or raises it."""

    def __init__(self, before=None, after=None):
        self.before = _activity() if before is None else before
        self.after = after
        self.calls = []

    async def get_activity(self, activity_id):
        self.calls.append(("get", activity_id))
        if isinstance(self.before, Exception):
            raise self.before
        return copy.deepcopy(self.before)

    async def update_work_package_comment(self, activity_id, comment):
        self.calls.append(("patch", activity_id, comment))
        if isinstance(self.after, Exception):
            raise self.after
        if self.after is not None:
            return copy.deepcopy(self.after)
        return {**copy.deepcopy(self.before), "comment": {"raw": comment}}

    async def get_user(self, user_id):
        return {"id": user_id, "name": "Ada Lovelace"}


def _edits(client):
    return [call for call in client.calls if call[0] == "patch"]


async def _error(tool_text, client, comment="New", **arguments) -> str:
    arguments = {"work_package_id": 5, "activity_id": 7, **arguments}
    with pytest.raises(ToolError) as caught:
        await tool_text(TOOL, client, comment=comment, **arguments)
    return str(caught.value)


async def test_the_answer_gives_the_new_text_and_the_old_one(call_tool):
    client = _Comments()
    new = "New **text**\n\n- one"
    result = await call_tool(
        TOOL, {"work_package_id": 5, "activity_id": 7, "comment": new}, client
    )
    assert client.calls == [("get", 7), ("patch", 7, new)]
    assert result.structured_content == {
        "id": 7,
        "kind": "comment",
        "user": {"id": 3, "name": "Ada Lovelace"},
        "created_at": "2026-11-30T08:00:00Z",
        "comment": new,
        "internal": False,
        "details": [],
        "work_package_id": 5,
        "previous_comment": "Old *text*",
    }
    assert result.content[0].text == (
        "✅ Comment on work package #5 updated successfully!\n\n"
        "**Activity ID**: 7\n"
        "**Kind**: comment\n"
        "**Internal**: No\n"
        "**Posted by**: Ada Lovelace (ID: 3)\n"
        "**Created**: 2026-11-30T08:00:00.000Z\n"
        f"**Comment**:\n{new}\n"
        "\n**Text before the edit** (OpenProject keeps no copy): Old *text*\n"
    )


async def test_the_changes_of_the_same_activity_are_not_the_edits(tool_text):
    client = _Comments(_activity(details=[{"raw": "Status set to New"}]))
    text = await tool_text(
        TOOL, client, work_package_id=5, activity_id=7, comment="New"
    )
    assert text.endswith("(the edit didn't make them):\n  - Status set to New\n"), text


@pytest.mark.parametrize("comment", ["", "  \n\t"])
async def test_an_empty_text_is_refused_before_any_request(tool_text, comment):
    """OpenProject would show the comment as retracted, its text gone."""
    client = _Comments()
    assert await _error(tool_text, client, comment) == (
        f"Invalid input: {LEAD}the new text is empty. A comment can't be deleted, "
        "and OpenProject would show an emptied one as retracted. Give the text it "
        "should have."
    )
    assert client.calls == []


@pytest.mark.parametrize(
    "href,where",
    [
        ("/api/v3/work_packages/8", "work package #8"),
        (None, "another work package"),
    ],
)
async def test_another_work_packages_comment_is_refused(tool_text, href, where):
    before = _activity()
    before["_links"]["workPackage"] = {"href": href}
    client = _Comments(before)
    assert await _error(tool_text, client) == (
        f"Invalid input: {LEAD}activity #7 belongs to {where}, not #5. Nothing "
        f"was changed. {LOOK} lists the comments with their IDs."
    )
    assert not _edits(client)


@pytest.mark.parametrize("raw", ["", " \n"])
async def test_an_entry_that_only_records_changes_is_refused(tool_text, raw):
    """Also a comment emptied on OpenProject 18, which it sends as one."""
    before = _activity(raw, _type="Activity", details=[{"raw": "Comment retracted"}])
    client = _Comments(before)
    text = await _error(tool_text, client)
    assert text.startswith(f"Invalid input: {LEAD}activity #7 is not a comment: ")
    assert "add_work_package_comment" in text
    assert not _edits(client)


async def test_a_missing_activity(tool_text):
    client = _Comments(OpenProjectAPIError(404, "Not there."))
    assert await _error(tool_text, client) == (
        f"Not found: {LEAD}activity #7 doesn't exist, or this API key can't see "
        f"it. {LOOK} lists the comments with their IDs."
    )


async def test_an_activity_of_something_else_than_a_work_package(tool_text):
    """OpenProject fails on it (error_500_project_activity.json)."""
    client = _Comments(OpenProjectAPIError(500, "An internal error has occurred."))
    text = await _error(tool_text, client)
    assert text.startswith(f"OpenProject server error: {LEAD}")
    assert "isn't a work package's: check the ID with " + LOOK in text


async def test_an_outage_says_nothing_about_the_id(tool_text):
    client = _Comments(OpenProjectAPIError(503, "Service unavailable."))
    text = await _error(tool_text, client)
    assert text.startswith(f"OpenProject server error: {LEAD}")
    assert "isn't a work package's" not in text


@pytest.mark.parametrize(
    "internal,own,others",
    [
        (False, "'Edit own comments'", "'Moderate comments'"),
        (True, "'Edit own internal comments'", "'Moderate internal comments'"),
    ],
)
async def test_a_refusal_names_the_permission(tool_text, internal, own, others):
    client = _Comments(
        _activity(internal=internal), OpenProjectAPIError(403, "Not authorized.")
    )
    text = await _error(tool_text, client)
    assert text.startswith(f"Access denied: {LEAD}")
    assert own in text and others in text


async def test_a_rejected_key_names_no_permission(tool_text):
    client = _Comments(after=OpenProjectAPIError(401, "Unauthenticated."))
    text = await _error(tool_text, client)
    assert text.startswith(f"Access denied: {LEAD}")
    assert "permission" not in text


async def test_an_unreadable_answer_still_gives_the_old_text(tool_text):
    """The write went through, and the old text is nowhere else."""
    client = _Comments(_activity('Old "é"\nline'), {"id": 7, "comment": {"raw": "x"}})
    text = await _error(tool_text, client)
    assert text.startswith(
        "Internal error: OpenProject updated comment #7 on work package #5 (its "
        'text before: "Old \\"é\\"\\nline"), but op-mcp couldn\'t read its answer ('
    ), text
    assert text.endswith(f"Check it with {LOOK} before retrying.")


API = "https://op.example.test/api/v3"


@pytest.mark.parametrize(
    "answer,category",
    [
        ({"exception": TimeoutError()}, "Connection failed"),
        ({"exception": aiohttp.ServerDisconnectedError()}, "Connection failed"),
        ({"status": 500, "body": "boom"}, "OpenProject server error"),
        ({"status": 504, "body": "<html>timeout</html>"}, "OpenProject server error"),
        ({"status": 200, "body": "<html>Sign in</html>"}, "Internal error"),
    ],
    ids=["timeout", "disconnect", "500", "proxy 504", "html"],
)
async def test_an_edit_that_may_have_been_applied_gives_the_old_text(
    tool_text, answer, category
):
    """No clear refusal: OpenProject may have replaced the text, which then
    is nowhere else."""
    with aioresponses() as http:
        http.get(f"{API}/activities/7", payload=_activity("Old\n- one"))
        http.patch(f"{API}/activities/7", repeat=True, **answer)
        async with OpenProjectClient("https://op.example.test", "key") as client:
            text = await _error(tool_text, client)
    assert text.startswith(f"{category}: {LEAD}"), text
    assert text.endswith(
        f"Check it with {LOOK} before retrying. The text before the edit, which "
        'OpenProject doesn\'t keep: "Old\\n- one"'
    ), text
    assert text.count("OpenProject may have applied") == 1, text


async def test_a_text_read_from_the_history_keeps_its_line_breaks(tool_text):
    """Claude Desktop's agent reads only the text: what it reads there and
    sends back with a typo fixed must keep the lists and code blocks (#59)."""
    raw = "Teh plan:  \n\n- one\n  - two\n\n```\nif x:\n    y\n```\n**Activity #9** - x"

    class History(_Comments):
        async def get_work_package_activities(self, work_package_id):
            return hal.collection([copy.deepcopy(self.before)])

    client = History(_activity(raw))
    text = await tool_text("list_work_package_activities", client, work_package_id=5)
    read = "\n".join(re.findall(r"(?m)^    \| ?(.*)$", text))
    assert read == raw
    fixed = read.replace("Teh", "The")
    await tool_text(TOOL, client, work_package_id=5, activity_id=7, comment=fixed)
    assert _edits(client) == [("patch", 7, raw.replace("Teh", "The"))]


def test_the_activity_id_is_positive():
    tool = work_packages.update_work_package_comment
    good = {"work_package_id": 5, "activity_id": 7, "comment": "x"}
    validate_args(tool, **good)
    for bad in ({"activity_id": 0}, {"comment": None}):
        with pytest.raises(ValidationError):
            validate_args(tool, **{**good, **bad})


# --- the recorded answers ------------------------------------------------------


@pytest.mark.parametrize("major", VERSIONS)
@pytest.mark.parametrize(
    "fixture", ["activity_comment_updated", "activity_comment_updated_by_admin"]
)
async def test_a_recorded_edit_keeps_the_author(call_tool, major, fixture):
    before, after = load(major, "activity_comment"), load(major, fixture)
    author = id_of_href(before["_links"]["user"]["href"])
    wp_id = id_of_href(before["_links"]["workPackage"]["href"])
    result = await call_tool(
        TOOL,
        {
            "work_package_id": wp_id,
            "activity_id": before["id"],
            "comment": after["comment"]["raw"],
        },
        _Comments(before, after),
    )
    data = result.structured_content
    assert data["user"]["id"] == author
    assert data["comment"] == after["comment"]["raw"]
    assert data["previous_comment"] == "Contract *first* text"


@pytest.mark.parametrize("major", VERSIONS)
async def test_recorded_changes_are_no_comment(tool_text, major):
    before = load(major, "activity_changes")
    client = _Comments(before)
    text = await _error(
        tool_text,
        client,
        activity_id=before["id"],
        work_package_id=id_of_href(before["_links"]["workPackage"]["href"]),
    )
    assert f"activity #{before['id']} is not a comment: " in text
    assert not _edits(client)


@pytest.mark.parametrize("major", VERSIONS)
def test_what_openproject_itself_does(major):
    """Why the tool checks first. OpenProject takes a text on an activity that
    only records changes from whoever made them, and an empty text; and it
    fails on an activity that isn't a work package's."""

    def recorded(name):
        return json.loads((FIXTURES / major / f"{name}.json").read_text("utf-8"))

    assert recorded("activity_changes_updated")["status"] == 200
    emptied = recorded("activity_comment_emptied")
    assert emptied["status"] == 200
    shown = emptied["body"]
    assert "retracted" in (shown["details"] or [shown["comment"]])[0]["raw"]
    for name, status in (
        ("error_403_comment_update", 403),
        ("error_403_changes_update", 403),
        ("error_404_activity", 404),
        ("error_500_project_activity", 500),
    ):
        assert recorded(name)["status"] == status, name
