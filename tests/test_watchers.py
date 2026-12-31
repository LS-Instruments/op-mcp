"""The watcher tools (#53): who watches a work package, who could, adding and
removing one. Network-free.

OpenProject 15-18 answer alike, except for a user the API key can't see: 404
from 17 on, as for a missing work package, so the tools say which.
Adding a watcher twice (200) and removing someone who isn't one (204) succeed.
"""

import copy
import json

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal
from pydantic import ValidationError
from result_cases import FIXTURES, VERSIONS, load
from tool_args import validate_args

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.mapping import watchers as watchers_mapping
from openproject_mcp.tools import watchers

ADA = {"_type": "User", "id": 9, "name": "Ada Lovelace"}
BO = {"_type": "User", "id": 11, "name": "Bo\n**Berg**"}

NOT_FOUND = OpenProjectAPIError(404, "The requested resource could not be found.")
FORBIDDEN = OpenProjectAPIError(403, "Access denied.")
SERVER_DOWN = OpenProjectAPIError(503, "Service unavailable.")


def _collection(elements, total=None):
    return {
        "total": len(elements) if total is None else total,
        "count": len(elements),
        "_embedded": {"elements": copy.deepcopy(elements)},
    }


class _Watchers:
    """Answers each watcher call with ``answer``, or raises it; the work
    package is there unless ``work_package`` is an error."""

    def __init__(self, answer, work_package=None):
        self.answer, self.work_package = answer, work_package
        self.calls = []

    def _answer(self, *call):
        self.calls.append(call)
        if isinstance(self.answer, Exception):
            raise self.answer
        return copy.deepcopy(self.answer)

    async def list_work_package_watchers(self, work_package_id):
        return self._answer("list", work_package_id)

    async def list_available_watchers(
        self, work_package_id, offset=None, page_size=None
    ):
        return self._answer("available", work_package_id, offset, page_size)

    async def add_work_package_watcher(self, work_package_id, user_id):
        return self._answer("add", work_package_id, user_id)

    async def remove_work_package_watcher(self, work_package_id, user_id):
        return self._answer("remove", work_package_id, user_id)

    async def get_work_package(self, work_package_id):
        self.calls.append(("get", work_package_id))
        if self.work_package is not None:
            raise self.work_package
        return hal.work_package(work_package_id, "Bench")


# The tools, each with a call's arguments and what a failure says it did.
LIST = ("list_work_package_watchers", {"work_package_id": 5})
AVAILABLE = ("list_available_watchers", {"work_package_id": 5})
ADD = ("add_work_package_watcher", {"work_package_id": 5, "user_id": 9})
REMOVE = ("remove_work_package_watcher", {"work_package_id": 5, "user_id": 9})
DOING = {
    LIST[0]: "list watchers of work package #5",
    AVAILABLE[0]: "list available watchers of work package #5",
    ADD[0]: "add user #9 as a watcher of work package #5",
    REMOVE[0]: "remove watcher #9 from work package #5",
}


async def _error(tool_text, client, call) -> str:
    with pytest.raises(ToolError) as caught:
        await tool_text(call[0], client, **call[1])
    return str(caught.value)


# --- reading ------------------------------------------------------------------


async def test_the_watchers_are_listed(call_tool):
    client = _Watchers(_collection([ADA, BO]))
    result = await call_tool(*LIST, client)
    assert result.content[0].text == (
        "✅ **Watchers of work package #5:**\n\n"
        "- **Ada Lovelace** (ID: 9)\n"
        '- **"Bo **Berg**"** (ID: 11)\n'
        "\n📄 **Pagination**: Showing 1-2 of 2 watchers total: the whole list\n"
    )
    data = result.structured_content
    assert data["work_package_id"] == 5
    assert data["items"] == [
        {"id": 9, "name": "Ada Lovelace"},
        {"id": 11, "name": "Bo\n**Berg**"},
    ]
    assert data["page"]["total"] == 2 and data["page"]["next_offset"] is None
    assert client.calls == [("list", 5)]


async def test_nobody_watches(tool_text):
    text = await tool_text(LIST[0], _Watchers(_collection([])), **LIST[1])
    assert text == "Nobody watches work package #5."


async def test_a_page_of_candidates_gives_the_next_offset(call_tool):
    client = _Watchers(_collection([ADA, BO], total=5))
    result = await call_tool(
        AVAILABLE[0], {"work_package_id": 5, "offset": 2, "page_size": 2}, client
    )
    text = result.content[0].text
    assert text.startswith("✅ **Users who could watch work package #5:**\n\n- **Ada")
    assert "Showing 3-4 of 5 candidates total" in text and "offset=4" in text
    assert result.structured_content["page"]["next_offset"] == 4
    assert client.calls == [("available", 5, 2, 2)]  # OpenProject's page 2


async def test_no_candidates(tool_text):
    text = await tool_text(AVAILABLE[0], _Watchers(_collection([])), **AVAILABLE[1])
    assert text == "OpenProject proposes no more watchers for work package #5."


async def test_a_page_past_the_end_gives_the_total(tool_text):
    client = _Watchers(_collection([], total=5))
    text = await tool_text(AVAILABLE[0], client, work_package_id=5, offset=40)
    assert text.startswith("✅ No candidates for work package #5 on this page.\n")
    assert "5 candidates total" in text


# --- writing ------------------------------------------------------------------


async def test_a_watcher_is_added(call_tool):
    client = _Watchers(ADA)
    result = await call_tool(*ADD, client)
    assert result.content[0].text == "✅ Ada Lovelace (ID: 9) watches work package #5\n"
    assert result.structured_content == {
        "work_package_id": 5,
        "user": {"id": 9, "name": "Ada Lovelace"},
    }
    assert client.calls == [("add", 5, 9)]


async def test_a_watcher_is_removed(call_tool):
    client = _Watchers(True)
    result = await call_tool(*REMOVE, client)
    assert (
        result.content[0].text == "✅ User #9 doesn't watch work package #5 any more\n"
    )
    assert result.structured_content == {"work_package_id": 5, "user_id": 9}
    assert client.calls == [("remove", 5, 9)]


async def test_an_unconfirmed_removal_is_an_error(tool_text):
    assert await _error(tool_text, _Watchers(False), REMOVE) == (
        "OpenProject error: Failed to remove watcher #9 from work package #5"
    )


async def test_an_unreadable_answer_says_the_watcher_was_added(tool_text):
    text = await _error(tool_text, _Watchers({"id": 9}), ADD)
    assert text.startswith(
        "Internal error: OpenProject added user #9 as a watcher of work package #5"
    )
    assert "list_work_package_watchers (work_package_id=5) before retrying" in text


# --- refusals -----------------------------------------------------------------


NEXT_STEP = {
    ADD[0]: "list_available_watchers (work_package_id=5) lists the users who can "
    "be added; someone missing there may not be in the project.",
    REMOVE[0]: "list_work_package_watchers (work_package_id=5) lists who watches it.",
}


@pytest.mark.parametrize("call", [ADD, REMOVE], ids=lambda call: call[0])
@pytest.mark.parametrize(
    "work_package, why",
    [
        (
            None,
            "user #9 doesn't exist, or this API key can't see them (work package "
            "#5 is there). {next_step}",
        ),
        (NOT_FOUND, "work package #5 doesn't exist, or this API key can't see it."),
        (
            SERVER_DOWN,
            "work package #5 or user #9 doesn't exist, or this API key can't see "
            "it; OpenProject doesn't say which.",
        ),
    ],
    ids=["user", "work package", "unknown"],
)
async def test_a_404_says_which_is_missing(tool_text, call, work_package, why):
    client = _Watchers(NOT_FOUND, work_package)
    text = await _error(tool_text, client, call)
    why = why.format(next_step=NEXT_STEP[call[0]])
    assert text == f"Not found: Failed to {DOING[call[0]]}: {why}"
    assert client.calls[-1] == ("get", 5)


@pytest.mark.parametrize(
    "why", ["User is not allowed to view this resource.", "User is locked."]
)
async def test_a_user_who_cannot_watch(tool_text, why):
    """OpenProject's reason, then who can: 422 for a user who can't see the
    work package and for a locked account."""
    client = _Watchers(OpenProjectAPIError(422, why))
    assert await _error(tool_text, client, ADD) == (
        f"Invalid input: Failed to {DOING[ADD[0]]}: {why}\n\nlist_available_watchers (work_package_id=5) lists the "
        "users who can be added."
    )


@pytest.mark.parametrize(
    "call, permission",
    [
        (LIST, "View watchers list"),
        (AVAILABLE, "Add watchers"),
        (ADD, "Add watchers"),
        (REMOVE, "Delete watchers"),
    ],
    ids=lambda value: value[0] if isinstance(value, tuple) else "",
)
async def test_a_403_names_the_permission(tool_text, call, permission):
    assert await _error(tool_text, _Watchers(FORBIDDEN), call) == (
        f"Access denied: Failed to {DOING[call[0]]}: Access denied.\n\nThis needs "
        f"the role permission '{permission}' in the work package's project."
    )


@pytest.mark.parametrize("call", [LIST, AVAILABLE, ADD, REMOVE], ids=lambda c: c[0])
async def test_a_rejected_key_is_not_blamed_on_a_permission(tool_text, call):
    client = _Watchers(OpenProjectAPIError(401, "Wrong key."))
    assert await _error(tool_text, client, call) == (
        f"Access denied: Failed to {DOING[call[0]]}: Wrong key."
    )


@pytest.mark.parametrize("call", [LIST, AVAILABLE], ids=lambda call: call[0])
async def test_a_missing_work_package(tool_text, call):
    text = await _error(tool_text, _Watchers(NOT_FOUND), call)
    assert text.startswith(f"Not found: Failed to {DOING[call[0]]}: ")


@pytest.mark.parametrize(
    "arguments", [{"offset": -1}, {"page_size": 0}, {"page_size": 101}]
)
def test_the_schema_refuses_a_page(arguments):
    with pytest.raises(ValidationError):
        validate_args(
            watchers.list_available_watchers, **{"work_package_id": 5, **arguments}
        )


@pytest.mark.parametrize(
    "tool", [watchers.add_work_package_watcher, watchers.remove_work_package_watcher]
)
def test_the_schema_refuses_no_user(tool):
    for arguments in ({}, {"user_id": 0}):
        with pytest.raises(ValidationError):
            validate_args(tool, **{"work_package_id": 5, **arguments})


# --- the recorded answers -------------------------------------------------------


def _recorded(version, name):
    return json.loads((FIXTURES / version / f"{name}.json").read_text())


@pytest.mark.parametrize("version", VERSIONS)
def test_the_recorded_answers_map_on_every_major(version):
    watching = watchers_mapping.watcher_list(load(version, "watchers_collection"), 5)
    added = watchers_mapping.added_watcher(load(version, "watcher_added"), 5)
    assert [(w.id, w.name) for w in watching.items] == [
        (added.user.id, added.user.name)
    ]
    nobody = load(version, "watchers_collection_empty")
    assert watchers_mapping.watcher_list(nobody, 5).items == []
    candidates = watchers_mapping.available_watcher_list(
        load(version, "available_watchers_collection"), 0, work_package_id=5
    )
    assert added.user.id in [user.id for user in candidates.items]
    assert candidates.page.total == len(candidates.items)


@pytest.mark.parametrize("version", VERSIONS)
def test_repeating_a_change_succeeded_on_every_major(version):
    """Why a confirmation says how things stand, not that something changed."""
    assert _recorded(version, "watcher_added")["status"] == 201
    assert _recorded(version, "watcher_added_again")["status"] == 200
    assert _recorded(version, "watcher_removed")["status"] == 204
    assert _recorded(version, "watcher_removed_again")["status"] == 204


@pytest.mark.parametrize("version", VERSIONS)
def test_the_recorded_refusals(version):
    """A 404 for a missing user and a missing work package, told apart only by
    its (localizable) text; a 422 for a user the API key can see (an
    administrator's here) but who can't see the work package; and a 403 for a
    role that may read the work package but not its watchers."""
    assert _recorded(version, "error_watcher_outsider")["status"] == 422
    user = _recorded(version, "error_watcher_unknown_user")
    work_package = _recorded(version, "error_watcher_unknown_work_package")
    assert user["status"] == work_package["status"] == 404
    assert _recorded(version, "error_watcher_removed_unknown_user")["status"] == 404
    assert _recorded(version, "error_403_watchers")["status"] == 403
    assert _recorded(version, "error_403_available_watchers")["status"] == 403


@pytest.mark.parametrize("version", VERSIONS)
def test_who_cannot_be_added(version):
    """A locked account is a 422 that says so. Someone outside the project,
    for a key that can't see them: a 422 before OpenProject 17, then a 404."""
    locked = _recorded(version, "error_watcher_locked")
    assert locked["status"] == 422
    assert "locked" in locked["body"]["message"]
    outsider = _recorded(version, "error_watcher_outsider_as_member")
    assert outsider["status"] == (404 if int(version) >= 17 else 422)
