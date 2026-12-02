"""Unit coverage for update_work_package's read-only percentage_done handling.

On some OpenProject instances percentage_done is read-only and the API rejects it
with HTTP 422 PropertyIsReadOnly. The tool should drop that field and retry so the
rest of the update still applies, without swallowing unrelated errors. These tests
mock the client, so they are network-free.
"""

import json

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.client import OpenProjectClient, ValidationError
from openproject_mcp.tools import work_packages as wp

CLIENT = OpenProjectClient("https://op.test", "k")


def _read_only_error(attribute="percentageDone", message="% Complete is not writable."):
    """A 422 PropertyIsReadOnly, built the way the client builds it from the body."""
    body = {
        "_type": "Error",
        "errorIdentifier": "urn:openproject-org:api:v3:errors:PropertyIsReadOnly",
        "message": message,
        "_embedded": {"details": {"attribute": attribute}},
    }
    return CLIENT._api_error(422, json.dumps(body))


class _FakeClient:
    def __init__(self):
        self.calls = []

    async def get_work_package(self, wp_id):
        return {"id": wp_id, "lockVersion": 1}

    async def update_work_package(self, wp_id, data, current=None):
        self.calls.append(dict(data))
        if "percentage_done" in data:
            raise _read_only_error()
        return {"id": wp_id, "subject": "S", "_embedded": {}}


def test_the_client_builds_a_typed_read_only_error():
    error = _read_only_error()
    assert isinstance(error, ValidationError)
    assert error.has("PropertyIsReadOnly", "percentageDone")


async def test_percentage_readonly_retries_without_field(monkeypatch):
    fake = _FakeClient()
    monkeypatch.setattr(wp, "get_client", lambda: fake)

    result = await wp.update_work_package.fn(
        work_package_id=1, status_id=2, percentage_done=50
    )

    assert "updated successfully" in result.lower()
    assert "percentage_done is read-only" in result
    # First attempt included the field; retry dropped it but kept status_id.
    assert len(fake.calls) == 2
    assert "percentage_done" in fake.calls[0]
    assert "percentage_done" not in fake.calls[1]
    assert fake.calls[1]["status_id"] == 2


async def test_percentage_readonly_only_field_returns_clear_message(monkeypatch):
    fake = _FakeClient()
    monkeypatch.setattr(wp, "get_client", lambda: fake)

    with pytest.raises(ToolError, match=r"^Invalid input: ") as caught:
        await wp.update_work_package.fn(work_package_id=1, percentage_done=50)

    message = str(caught.value).lower()
    assert "read-only" in message
    assert "no other fields" in message
    assert len(fake.calls) == 1  # no pointless retry with an empty payload


async def test_non_readonly_error_is_not_swallowed(monkeypatch):
    class _BoomClient:
        async def get_work_package(self, wp_id):
            return {"id": wp_id, "lockVersion": 1}

        async def update_work_package(self, wp_id, data, current=None):
            raise OpenProjectAPIError(404, "API Error 404: not found")

    monkeypatch.setattr(wp, "get_client", lambda: _BoomClient())

    with pytest.raises(ToolError, match=r"^Not found: ") as caught:
        await wp.update_work_package.fn(
            work_package_id=1, status_id=2, percentage_done=50
        )

    assert "failed to update" in str(caught.value).lower()


async def test_percentage_readonly_detected_via_identifier_when_localized(monkeypatch):
    # Even with a translated/reworded human message, detection must still fire off
    # the stable v3 errorIdentifier + attribute name in the 422 body.
    class _LocalizedClient:
        def __init__(self):
            self.calls = []

        async def get_work_package(self, wp_id):
            return {"id": wp_id, "lockVersion": 1}

        async def update_work_package(self, wp_id, data, current=None):
            self.calls.append(dict(data))
            if "percentage_done" in data:
                raise _read_only_error(
                    message="Fertigstellungsgrad ist schreibgeschuetzt."
                )
            return {"id": wp_id, "subject": "S", "_embedded": {}}

    fake = _LocalizedClient()
    monkeypatch.setattr(wp, "get_client", lambda: fake)

    result = await wp.update_work_package.fn(
        work_package_id=1, status_id=2, percentage_done=50
    )

    assert "updated successfully" in result.lower()
    assert len(fake.calls) == 2
    assert "percentage_done" not in fake.calls[1]


class _RejectingClient:
    """Rejects every update with ``error`` (no retry may succeed)."""

    def __init__(self, error):
        self.error = error
        self.calls = []

    async def get_work_package(self, wp_id):
        return {"id": wp_id, "lockVersion": 1}

    async def update_work_package(self, wp_id, data, current=None):
        self.calls.append(dict(data))
        raise self.error


async def test_read_only_on_another_field_is_not_retried(monkeypatch):
    fake = _RejectingClient(_read_only_error(attribute="subject"))
    monkeypatch.setattr(wp, "get_client", lambda: fake)
    with pytest.raises(ToolError, match=r"^Invalid input: "):
        await wp.update_work_package.fn(
            work_package_id=1, subject="x", percentage_done=50
        )
    assert len(fake.calls) == 1


async def test_message_text_alone_does_not_trigger_the_retry(monkeypatch):
    # The old check matched words in the message; only the identifier counts now.
    body = {
        "_type": "Error",
        "errorIdentifier": "urn:openproject-org:api:v3:errors:PropertyConstraintViolation",
        "message": "Percentage done is read-only for closed work packages.",
    }
    fake = _RejectingClient(CLIENT._api_error(422, json.dumps(body)))
    monkeypatch.setattr(wp, "get_client", lambda: fake)
    with pytest.raises(ToolError, match=r"^Invalid input: "):
        await wp.update_work_package.fn(
            work_package_id=1, status_id=2, percentage_done=50
        )
    assert len(fake.calls) == 1
