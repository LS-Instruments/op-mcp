"""The client's error hierarchy (issue #44). Network-free (aioresponses).

Statuses map to classes in one place, every error carries OpenProject's error
objects (identifier, attribute), and network failures are TransportErrors.
"""

import asyncio
import json

import aiohttp
import pytest
from aioresponses import aioresponses

from openproject_mcp import compat
from openproject_mcp.api.errors import error_details
from openproject_mcp.client import (
    AuthError,
    Conflict,
    ErrorDetail,
    FeatureUnavailable,
    NotFound,
    OpenProjectAPIError,
    OpenProjectClient,
    OpenProjectError,
    ServerError,
    TransportError,
    ValidationError,
)

BASE = "https://op.test"
API = f"{BASE}/api/v3"
READ_ONLY = {
    "_type": "Error",
    "errorIdentifier": "urn:openproject-org:api:v3:errors:PropertyIsReadOnly",
    "message": "% Complete was attempted to be written but is not writable.",
    "_embedded": {"details": {"attribute": "percentageDone"}},
}
MULTIPLE = {
    "_type": "Error",
    "errorIdentifier": "urn:openproject-org:api:v3:errors:MultipleErrors",
    "message": "Multiple field constraints have been violated.",
    "_embedded": {
        "errors": [
            {
                "errorIdentifier": "urn:openproject-org:api:v3:errors:PropertyConstraintViolation",
                "message": "Subject can't be blank.",
                "_embedded": {"details": {"attribute": "subject"}},
            },
            READ_ONLY,
        ]
    },
}


@pytest.fixture
async def client():
    async with OpenProjectClient(BASE, "k") as c:
        yield c


@pytest.fixture
def http():
    with aioresponses() as mocked:
        yield mocked


@pytest.mark.parametrize(
    "status,cls",
    [
        (400, ValidationError),
        (401, AuthError),
        (403, AuthError),
        (404, NotFound),
        (407, AuthError),
        (409, Conflict),
        (422, ValidationError),
        (500, ServerError),
        (503, ServerError),
        (418, OpenProjectAPIError),
    ],
)
def test_status_picks_the_class(status, cls):
    error = OpenProjectAPIError(status, "message")
    assert type(error) is cls
    assert isinstance(error, OpenProjectAPIError) and isinstance(
        error, OpenProjectError
    )
    assert (error.status, str(error), error.details) == (status, "message", ())


def test_a_subclass_keeps_its_own_class():
    assert type(NotFound(500, "x")) is NotFound


def test_feature_unavailable_and_transport_errors_are_client_errors():
    assert issubclass(FeatureUnavailable, OpenProjectError)
    assert issubclass(TransportError, OpenProjectError)
    assert (
        compat.FeatureUnavailable is FeatureUnavailable
    )  # still importable from compat


def test_details_of_a_single_error():
    assert error_details(json.dumps(READ_ONLY)) == [
        ErrorDetail("PropertyIsReadOnly", "percentageDone", READ_ONLY["message"])
    ]


def test_details_of_multiple_errors():
    assert [(d.identifier, d.attribute) for d in error_details(MULTIPLE)] == [
        ("PropertyConstraintViolation", "subject"),
        ("PropertyIsReadOnly", "percentageDone"),
    ]


@pytest.mark.parametrize(
    "body", ["", "<html>Bad Gateway</html>", "[1, 2]", None, b"\xff"]
)
def test_non_openproject_bodies_have_no_details(body):
    assert error_details(body) == []


def test_has_matches_identifier_and_attribute():
    error = OpenProjectAPIError(422, "m", error_details(MULTIPLE))
    assert error.has("PropertyIsReadOnly")
    assert error.has("PropertyIsReadOnly", "percentageDone")
    assert error.has("PropertyConstraintViolation", "subject")
    assert not error.has("PropertyIsReadOnly", "subject")
    assert not error.has("NotFound")


async def test_client_raises_the_typed_error_with_details(client, http):
    http.patch(f"{API}/work_packages/1", status=422, body=json.dumps(MULTIPLE))
    with pytest.raises(ValidationError) as caught:
        await client._request("PATCH", "/work_packages/1", {"subject": ""})
    error = caught.value
    assert error.status == 422
    assert error.has("PropertyIsReadOnly", "percentageDone")
    assert str(error).startswith(
        "API Error 422: Multiple field constraints"
    )  # unchanged text


@pytest.mark.parametrize(
    "status,cls", [(401, AuthError), (404, NotFound), (502, ServerError)]
)
async def test_client_raises_by_status(client, http, status, cls):
    http.get(f"{API}/statuses", status=status, body="nope")
    with pytest.raises(cls):
        await client._request("GET", "/statuses")


@pytest.mark.parametrize(
    "exception",
    [aiohttp.ClientConnectionError("refused"), asyncio.TimeoutError()],
    ids=["connection refused", "timeout"],
)
async def test_network_failures_are_transport_errors(client, http, exception):
    http.get(f"{API}/statuses", exception=exception)
    with pytest.raises(TransportError) as caught:
        await client._request("GET", "/statuses")
    assert f"Network error accessing {API}/statuses" in str(caught.value)
    assert caught.value.__cause__ is exception


async def test_timeout_message_names_the_timeout(client, http):
    http.get(f"{API}/statuses", exception=asyncio.TimeoutError())
    with pytest.raises(TransportError, match="TimeoutError"):
        await client._request("GET", "/statuses")


async def test_attachment_download_errors_are_typed(client, http):
    http.get(
        f"{API}/attachments/9",
        payload={"fileName": "a.txt", "contentType": "text/plain"},
    )
    http.get(f"{API}/attachments/9/content", status=403, body="denied")
    with pytest.raises(AuthError):
        await client.download_attachment(9)
