"""Unit coverage for moving a work package between projects (issue #18) and for
the readable OpenProject error messages it relies on. Network-free."""

import json

from fixtures import hal

from openproject_mcp.client import OpenProjectClient


class _RecordingClient(OpenProjectClient):
    """Real payload-building, fake HTTP: records PATCH bodies."""

    def __init__(self):
        super().__init__("https://op.test", "key")
        self.requests = []

    async def _request(self, method, endpoint, data=None):
        self.requests.append((method, endpoint, data))
        # Read and written as OpenProject 15-18 answer (hal.answered).
        if method == "GET":
            return hal.answered({"id": 7, "lockVersion": 3})
        return hal.answered(
            {
                "id": 7,
                "subject": "Moved",
                "_embedded": {"project": {"id": 98, "name": "CS Tasks"}},
            }
        )


async def test_project_id_is_sent_as_project_link(tool_text):
    client = _RecordingClient()

    result = await tool_text(
        "update_work_package", client, work_package_id=7, project_id=98
    )

    method, endpoint, body = client.requests[-1]
    assert (method, endpoint) == ("PATCH", "/work_packages/7")
    assert body["lockVersion"] == 3
    assert body["_links"]["project"] == {"href": "/api/v3/projects/98"}
    assert "updated successfully" in result
    assert "**Project**: CS Tasks (ID: 98)" in result


# --- error formatting --------------------------------------------------------

CLIENT = OpenProjectClient("https://op.test", "key")

MULTIPLE_ERRORS = {
    "_type": "Error",
    "errorIdentifier": "urn:openproject-org:api:v3:errors:MultipleErrors",
    "message": "Multiple field constraints have been violated.",
    "_embedded": {
        "errors": [
            {
                "_type": "Error",
                "errorIdentifier": "urn:openproject-org:api:v3:errors:PropertyConstraintViolation",
                "message": "Type is not set to one of the allowed values.",
                "_embedded": {"details": {"attribute": "type"}},
            },
            {
                "_type": "Error",
                "errorIdentifier": "urn:openproject-org:api:v3:errors:PropertyConstraintViolation",
                "message": "Status is invalid because no valid transition exists.",
                "_embedded": {"details": {"attribute": "status"}},
            },
        ]
    },
}

READ_ONLY = {
    "_type": "Error",
    "errorIdentifier": "urn:openproject-org:api:v3:errors:PropertyIsReadOnly",
    "message": "% Complete was attempted to be written but is not writable.",
    "_embedded": {"details": {"attribute": "percentageDone"}},
}


def test_multiple_errors_become_readable_lines():
    msg = CLIENT._format_error_message(422, json.dumps(MULTIPLE_ERRORS))

    assert msg.startswith(
        "API Error 422: Multiple field constraints have been violated."
    )
    assert (
        "\n  - Type is not set to one of the allowed values. "
        "[PropertyConstraintViolation, attribute: type]"
    ) in msg
    assert "attribute: status" in msg
    assert "Validation failed" in msg
    assert "_embedded" not in msg  # no raw JSON dump


def test_read_only_error_keeps_identifier_and_attribute():
    """The percentage_done retry in update_work_package matches on these."""
    msg = CLIENT._format_error_message(422, json.dumps(READ_ONLY))

    assert "% Complete was attempted to be written but is not writable." in msg
    assert "PropertyIsReadOnly" in msg
    assert "percentageDone" in msg


def test_conflict_has_retry_hint():
    body = {
        "_type": "Error",
        "errorIdentifier": "urn:openproject-org:api:v3:errors:UpdateConflict",
        "message": "Your changes could not be saved, because the resource was changed.",
    }
    msg = CLIENT._format_error_message(409, json.dumps(body))
    assert "UpdateConflict" in msg
    assert "Re-read it and retry" in msg


def test_a_non_json_page_is_named_not_quoted():
    """A proxy's page is never quoted (#422); the status's hint follows."""
    msg = CLIENT._format_error_message(502, "<html>Bad Gateway</html>")
    assert msg.startswith(
        "API Error 502: a web page (no content type), not OpenProject's JSON error"
    )
    assert "<html>" not in msg
    assert "Bad gateway" in msg


async def test_read_only_retry_still_works_with_real_error_text(tool_text):
    """End to end: the real formatted 422 still triggers the percentage_done retry."""
    calls = []

    class _Client:
        async def get_work_package(self, wp_id):
            return hal.answered({"id": wp_id, "lockVersion": 1})

        async def update_work_package(self, wp_id, data, current=None):
            calls.append(dict(data))
            if "percentage_done" in data:
                raise CLIENT._api_error(422, json.dumps(READ_ONLY))
            return hal.answered({"id": wp_id, "subject": "S", "_embedded": {}})

    result = await tool_text(
        "update_work_package",
        _Client(),
        work_package_id=1,
        status_id=2,
        percentage_done=50,
    )

    assert "updated successfully" in result
    assert len(calls) == 2 and "percentage_done" not in calls[1]
