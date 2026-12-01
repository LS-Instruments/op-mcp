"""Optimistic locking on read-modify-write updates (issue #25). Network-free.

Before: a failed read was swallowed by a bare ``except:`` and the update was
sent with ``lockVersion: 0``. Now a failed read raises, the lock version is
sent only when the resource has one (on OpenProject 17 only work packages
do), and a 409 conflict is retried once after re-reading.
"""

import json

import pytest

from openproject_mcp.client import OpenProjectAPIError, OpenProjectClient


class _ScriptedClient(OpenProjectClient):
    """Fake HTTP layer: GETs return `resource` (lockVersion bumped per read);
    PATCHes answer from `patch_responses` (an int = error status)."""

    def __init__(self, resource=None, patch_responses=(), get_error=None):
        super().__init__("https://op.test", "key")
        self.resource = (
            resource if resource is not None else {"id": 1, "lockVersion": 7}
        )
        self.patch_responses = list(patch_responses)
        self.get_error = get_error
        self.calls = []

    async def _request(self, method, endpoint, data=None):
        self.calls.append((method, endpoint, data))
        if method == "GET":
            if self.get_error:
                raise OpenProjectAPIError(
                    self.get_error, f"API Error {self.get_error}: read failed"
                )
            current = dict(self.resource)
            if "lockVersion" in current:
                current["lockVersion"] += (
                    sum(1 for c in self.calls if c[0] == "GET") - 1
                )
            return current
        response = self.patch_responses.pop(0) if self.patch_responses else {"id": 1}
        if isinstance(response, int):
            raise OpenProjectAPIError(
                response, f"API Error {response}: {json.dumps({'message': 'x'})}"
            )
        return response

    def patches(self):
        return [c for c in self.calls if c[0] == "PATCH"]


async def test_failed_read_raises_and_sends_nothing():
    client = _ScriptedClient(get_error=404)
    with pytest.raises(OpenProjectAPIError) as exc:
        await client.set_work_package_parent(1, 2)
    assert exc.value.status == 404
    assert client.patches() == []


async def test_lock_version_sent_when_resource_has_one():
    client = _ScriptedClient()
    await client.update_work_package(1, {"subject": "S"})
    ((_, endpoint, body),) = client.patches()
    assert endpoint == "/work_packages/1"
    assert body == {"subject": "S", "lockVersion": 7}


async def test_no_lock_version_for_resources_without_one():
    client = _ScriptedClient(resource={"id": 354, "name": "CS Tasks"})
    await client.update_project(354, {"name": "Renamed"})
    ((_, _, body),) = client.patches()
    assert body == {"name": "Renamed"}


async def test_conflict_is_retried_once_with_fresh_lock_version():
    client = _ScriptedClient(patch_responses=[409, {"id": 1, "subject": "S"}])
    result = await client.update_work_package(1, {"subject": "S"})
    assert result["subject"] == "S"
    first, second = client.patches()
    assert first[2]["lockVersion"] == 7
    assert second[2]["lockVersion"] == 8  # re-read after the conflict
    assert second[2]["subject"] == "S"


async def test_repeated_conflict_raises_after_one_retry():
    client = _ScriptedClient(patch_responses=[409, 409, {"id": 1}])
    with pytest.raises(OpenProjectAPIError) as exc:
        await client.update_work_package(1, {"subject": "S"})
    assert exc.value.status == 409
    assert len(client.patches()) == 2


async def test_other_errors_are_not_retried():
    client = _ScriptedClient(patch_responses=[422])
    with pytest.raises(OpenProjectAPIError) as exc:
        await client.update_work_package(1, {"subject": "S"})
    assert exc.value.status == 422
    assert len(client.patches()) == 1


@pytest.mark.parametrize(
    "call,endpoint",
    [
        (lambda c: c.update_work_package(1, {"subject": "S"}), "/work_packages/1"),
        (lambda c: c.set_work_package_parent(1, 2), "/work_packages/1"),
        (lambda c: c.remove_work_package_parent(1), "/work_packages/1"),
        (lambda c: c.update_project(1, {"name": "N"}), "/projects/1"),
        (lambda c: c.update_membership(1, {"role_id": 3}), "/memberships/1"),
        (lambda c: c.update_work_package_relation(1, {"lag": 2}), "/relations/1"),
        (lambda c: c.update_time_entry(1, {"comment": "c"}), "/time_entries/1"),
        (lambda c: c.update_news(1, {"title": "T"}), "/news/1"),
    ],
)
async def test_every_update_reads_first_and_retries_conflicts(call, endpoint):
    client = _ScriptedClient(patch_responses=[409, {"id": 1}])
    await call(client)
    methods = [m for m, _, _ in client.calls]
    assert methods == ["GET", "PATCH", "GET", "PATCH"]
    assert all(e == endpoint for m, e, _ in client.calls if m == "PATCH")


def test_error_keeps_its_message():
    err = OpenProjectAPIError(409, "API Error 409: conflict")
    assert str(err) == "API Error 409: conflict"
    assert isinstance(err, Exception)
