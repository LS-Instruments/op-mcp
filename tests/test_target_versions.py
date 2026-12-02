"""OpenProject 17.9+ has targetVersions instead of a work package's version
link, and silently ignores _links.version (#161)."""

import pytest

from openproject_mcp.api.work_packages import _use_target_versions
from openproject_mcp.utils.formatting import format_work_package_detail

V = "/api/v3/versions/5"


@pytest.mark.parametrize(
    "version, fields, expected",
    [
        ({"href": V}, {"targetVersions": []}, {"targetVersions": [{"href": V}]}),
        ({"href": None}, {"targetVersions": [{"href": V}]}, {"targetVersions": []}),
        ({"href": V}, {"version": {}}, {"version": {"href": V}}),  # 14-17.8
        ({"href": V}, {}, {"version": {"href": V}}),  # unknown: as before
    ],
)
def test_the_version_link_follows_the_server(version, fields, expected):
    payload = {"_links": {"version": version, "status": {"href": "/s/1"}}}
    _use_target_versions(payload, fields)
    expected = dict(expected, status={"href": "/s/1"})
    assert payload["_links"] == expected


def test_no_version_in_the_payload_changes_nothing():
    payload = {"_links": {"status": {"href": "/s/1"}}}
    _use_target_versions(payload, {"targetVersions": []})
    assert payload == {"_links": {"status": {"href": "/s/1"}}}


def test_the_detail_view_shows_target_versions():
    wp = {
        "id": 1,
        "subject": "S",
        "_links": {"targetVersions": [{"href": V, "title": "Sprint 3"}]},
    }
    assert "**Version**: Sprint 3 (ID: 5)" in format_work_package_detail(wp)


async def test_update_sends_target_versions_when_the_work_package_has_them():
    from openproject_mcp.api.work_packages import WorkPackagesGateway

    sent = []

    class _Gateway(WorkPackagesGateway):
        def __init__(self):
            pass

        async def get_work_package(self, work_package_id):
            return {"lockVersion": 3, "_links": {"targetVersions": []}}

        async def _patch_with_lock(self, path, fetch, payload, current=None):
            sent.append((payload, current))
            return {}

    await _Gateway().update_work_package(7, {"version_id": 5})
    payload, current = sent[0]
    assert payload["_links"] == {"targetVersions": [{"href": V}]}
    assert current is not None  # fetched once and reused for the PATCH
