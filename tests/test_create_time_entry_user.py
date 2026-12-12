"""Unit coverage for create_time_entry user attribution (log time for another user).

``user_id`` maps to the OpenProject time-entry ``_links.user``, so an entry can be
attributed to a project member other than the authenticated API user. When omitted,
OpenProject defaults it to the authenticated user. These mock the client / request
layer, so they are network-free.
"""

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal

from openproject_mcp.api.errors import AuthError, ErrorDetail
from openproject_mcp.api.transport import MISSING_PERMISSION_HINT
from openproject_mcp.client import OpenProjectClient


class _CaptureClient:
    def __init__(self):
        self.calls = []

    async def create_time_entry(self, data):
        self.calls.append(dict(data))
        # OpenProject's answer: the entry it created.
        return hal.time_entry(1, "PT2H", "2026-09-01", embedded=True)


async def test_tool_passes_user_id(tool_text):
    fake = _CaptureClient()

    await tool_text(
        "create_time_entry",
        fake,
        work_package_id=1,
        hours=2,
        spent_on="2026-09-01",
        activity_id=3,
        user_id=58,
    )

    assert fake.calls[0]["user_id"] == 58


async def test_tool_omits_user_id_when_not_set(tool_text):
    fake = _CaptureClient()

    await tool_text(
        "create_time_entry",
        fake,
        work_package_id=1,
        hours=2,
        spent_on="2026-09-01",
        activity_id=3,
    )

    assert "user_id" not in fake.calls[0]


async def test_client_sets_user_link(monkeypatch):
    client = OpenProjectClient.__new__(OpenProjectClient)
    captured = {}

    async def fake_request(method, path, payload=None):
        captured.update(method=method, path=path, payload=payload)
        return {"id": 1, "_embedded": {}}

    monkeypatch.setattr(client, "_request", fake_request)

    await client.create_time_entry(
        {
            "work_package_id": 1,
            "hours": 2,
            "spent_on": "2026-09-01",
            "activity_id": 3,
            "user_id": 58,
        }
    )

    assert captured["payload"]["_links"]["user"] == {"href": "/api/v3/users/58"}


async def test_client_omits_user_link(monkeypatch):
    client = OpenProjectClient.__new__(OpenProjectClient)
    captured = {}

    async def fake_request(method, path, payload=None):
        captured.update(payload=payload)
        return {"id": 1, "_embedded": {}}

    monkeypatch.setattr(client, "_request", fake_request)

    await client.create_time_entry(
        {"work_package_id": 1, "hours": 2, "spent_on": "2026-09-01", "activity_id": 3}
    )

    assert "user" not in captured["payload"].get("_links", {})


# --- a 403 for another user's time names its likely causes (#512)

FORBIDDEN = (
    "API Error 403: You are not authorized to access this resource. "
    f"[MissingPermission]\n\n{MISSING_PERMISSION_HINT}"
)


def _refusing(error):
    class _Refusing:
        async def create_time_entry(self, data):
            raise error

    return _Refusing()


ENTRY = {"work_package_id": 1, "hours": 2, "spent_on": "2026-09-01", "activity_id": 3}


async def test_a_refused_entry_for_another_user_names_both_causes(tool_text):
    error = AuthError(403, FORBIDDEN, [ErrorDetail(identifier="MissingPermission")])

    with pytest.raises(ToolError) as caught:
        await tool_text("create_time_entry", _refusing(error), **ENTRY, user_id=58)

    text = str(caught.value)
    assert text.startswith(
        "Access denied: Failed to create time entry: API Error 403: You are not "
        "authorized to access this resource. [MissingPermission]\n\n"
    ), text
    assert MISSING_PERMISSION_HINT not in text
    assert "user #58 isn't a member of the work package's project" in text
    assert "lacks 'Log time' or 'Log time for other users'" in text
    assert "check_permissions" not in text  # it shows no project permissions


@pytest.mark.parametrize(
    "user_id, identifier",
    [
        (None, "MissingPermission"),  # the caller's own time: the caller's rights
        (58, "Unauthenticated"),  # a token scope: its own hint
    ],
)
async def test_other_refusals_keep_their_hint(tool_text, user_id, identifier):
    error = AuthError(403, FORBIDDEN, [ErrorDetail(identifier=identifier)])
    arguments = ENTRY if user_id is None else {**ENTRY, "user_id": user_id}

    with pytest.raises(ToolError) as caught:
        await tool_text("create_time_entry", _refusing(error), **arguments)

    assert (
        str(caught.value) == f"Access denied: Failed to create time entry: {FORBIDDEN}"
    )


async def test_the_answers_sub_errors_are_kept(tool_text):
    answer = (
        "API Error 403: Multiple field constraints have been violated.\n"
        "  - You are not authorized to access this resource. [MissingPermission]"
    )
    error = AuthError(
        403,
        f"{answer}\n\n{MISSING_PERMISSION_HINT}",
        [ErrorDetail(identifier="MissingPermission")],
    )

    with pytest.raises(ToolError) as caught:
        await tool_text("create_time_entry", _refusing(error), **ENTRY, user_id=58)

    assert str(caught.value).startswith(
        f"Access denied: Failed to create time entry: {answer}\n\nAccess denied. "
    )
