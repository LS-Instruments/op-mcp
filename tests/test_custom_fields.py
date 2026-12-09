"""Work-package custom fields on create/update. Network-free.

The create/update tools take a ``custom_fields`` mapping ({"customFieldN": value})
and forward it to the client, which sends text/number/date values directly and
list/user/version values ({"href": ...}) under ``_links``. The full create
payload with custom fields is pinned in tests/test_client_http.py; this file
covers the tool side, the update payload and the no-custom-fields case.
"""

import inspect

import pytest
from fixtures import hal

from openproject_mcp.client import OpenProjectClient
from openproject_mcp.tools import work_packages as wp

TEXT_CF = "customField1"
LIST_CF = "customField2"
LIST_HREF = {"href": "/api/v3/custom_options/12"}


class _RecordingClient(OpenProjectClient):
    """Fake HTTP layer: records every request, answers the form and GETs."""

    def __init__(self):
        super().__init__("https://op.test", "key")
        self.calls = []

    async def _request(self, method, endpoint, data=None, *, read=None):
        self.calls.append((method, endpoint, data))
        if endpoint.endswith("/form"):
            return {"payload": {"_links": {}}, "lockVersion": 3}
        if method == "GET":
            return hal.answered({"id": 7, "lockVersion": 5})
        # A write is answered as OpenProject 15-18 answer it (hal.answered).
        return hal.answered({"id": 7})

    def sent(self, method):
        ((_, _, body),) = [
            c for c in self.calls if c[0] == method and not c[1].endswith("/form")
        ]
        return body


class _ToolClient:
    """Fake client capturing the data dict the tools hand over."""

    def __init__(self):
        self.created = None
        self.updated = None

    async def create_work_package(self, data):
        self.created = dict(data)
        return hal.answered({"id": 1, "subject": data["subject"], "_embedded": {}})

    async def get_work_package(self, wp_id):
        # update_work_package reads the work package first (to report changes
        # OpenProject made on its own, #19).
        return hal.answered({"id": wp_id, "lockVersion": 1, "_links": {}})

    async def update_work_package(self, wp_id, data, current=None):
        self.updated = dict(data)
        return hal.answered({"id": wp_id, "subject": "S", "_embedded": {}})


@pytest.mark.parametrize("tool", [wp.create_work_package, wp.update_work_package])
def test_tools_take_optional_custom_fields(tool):
    param = inspect.signature(tool).parameters["custom_fields"]
    assert param.default is None


async def test_create_tool_forwards_custom_fields(tool_text):
    fake = _ToolClient()
    result = await tool_text(
        "create_work_package",
        fake,
        project_id=1,
        subject="x",
        type_id=1,
        custom_fields={TEXT_CF: "ACME", LIST_CF: LIST_HREF},
    )
    assert "created successfully" in result
    assert fake.created == {
        "project": 1,
        "subject": "x",
        "type": 1,
        TEXT_CF: "ACME",
        LIST_CF: LIST_HREF,
    }


async def test_update_tool_forwards_custom_fields(tool_text):
    fake = _ToolClient()
    result = await tool_text(
        "update_work_package",
        fake,
        work_package_id=7,
        custom_fields={LIST_CF: LIST_HREF},
    )
    assert "updated successfully" in result
    assert fake.updated == {LIST_CF: LIST_HREF}


async def test_update_payload_maps_text_directly_and_href_under_links():
    client = _RecordingClient()
    await client.update_work_package(7, {TEXT_CF: "ACME", LIST_CF: LIST_HREF})
    assert client.sent("PATCH") == {
        TEXT_CF: "ACME",
        "_links": {LIST_CF: LIST_HREF},
        "lockVersion": 5,
    }


async def test_create_payload_without_custom_fields_has_none():
    client = _RecordingClient()
    await client.create_work_package({"project": 1, "subject": "x", "type": 1})
    payload = client.sent("POST")
    assert not any(k.startswith("customField") for k in payload)
    assert not any(k.startswith("customField") for k in payload.get("_links", {}))
