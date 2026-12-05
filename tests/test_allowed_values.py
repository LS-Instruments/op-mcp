"""Unit coverage for get_work_package_allowed_values and the unrequested-change
report in update_work_package (issue #19). Network-free."""

import pytest
from fastmcp.exceptions import ToolError

from openproject_mcp.client import OpenProjectClient
from openproject_mcp.tools import work_packages as wp

# Work package 5253 as in the issue: a Bug "In development".
CURRENT = {
    "id": 5253,
    "lockVersion": 4,
    "percentageDone": 50,
    "_links": {
        "type": {"href": "/api/v3/types/7", "title": "Bug"},
        "status": {"href": "/api/v3/statuses/3", "title": "In development"},
        "priority": {"href": "/api/v3/priorities/8", "title": "Normal"},
        "assignee": {"href": "/api/v3/users/5", "title": "Ada"},
        "version": {"href": None},
        "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
    },
}

# Edit form after proposing type -> Task: OpenProject resets the status to New.
FORM = {
    "_type": "Form",
    "_embedded": {
        "payload": {
            "lockVersion": 4,
            "_links": {
                "type": {"href": "/api/v3/types/1", "title": "Task"},
                "status": {"href": "/api/v3/statuses/1", "title": "New"},
                "priority": {"href": "/api/v3/priorities/8", "title": "Normal"},
                "assignee": {"href": "/api/v3/users/5", "title": "Ada"},
                "version": {"href": None},
            },
        },
        "schema": {
            "_type": "Schema",
            "status": {
                "type": "Status",
                "name": "Status",
                "writable": True,
                "_links": {
                    "allowedValues": [
                        {"href": "/api/v3/statuses/1", "title": "New"},
                        {"href": "/api/v3/statuses/2", "title": "In specification"},
                    ]
                },
            },
            "type": {
                "type": "Type",
                "name": "Type",
                "writable": True,
                "_embedded": {
                    "allowedValues": [
                        {"id": 1, "name": "Task"},
                        {"id": 7, "name": "Bug"},
                    ]
                },
            },
            "priority": {"type": "Priority", "name": "Priority", "writable": True},
            "assignee": {
                "type": "User",
                "name": "Assignee",
                "writable": True,
                "_links": {
                    "allowedValues": {"href": "/api/v3/projects/98/available_assignees"}
                },
            },
            "version": {
                "type": "Version",
                "name": "Version",
                "writable": True,
                "_links": {"allowedValues": []},
            },
            "percentageDone": {
                "type": "Integer",
                "name": "% Complete",
                "writable": False,
            },
        },
        "validationErrors": {
            "status": {
                "_type": "Error",
                "errorIdentifier": "urn:openproject-org:api:v3:errors:PropertyConstraintViolation",
                "message": "Status is invalid because no valid transition exists.",
                "_embedded": {"details": {"attribute": "status"}},
            }
        },
    },
}

ASSIGNEES = {
    "total": 75,
    "_embedded": {"elements": [{"id": 5, "name": "Ada"}, {"id": 6, "name": "Grace"}]},
}


class _FormClient:
    def __init__(self, form=FORM):
        self.form = form
        self.form_calls = []
        self.create_calls = []
        self.hrefs = []

    async def get_work_package(self, wp_id):
        return CURRENT

    async def get_work_package_form(self, wp_id, changes, current=None):
        assert current is CURRENT  # no second GET
        self.form_calls.append((wp_id, dict(changes)))
        return self.form

    async def get_create_form(self, project_id, changes, scope="projects"):
        assert scope == "projects"  # no spec: the path every version has
        self.create_calls.append((project_id, dict(changes)))
        return self.form

    async def get_by_href(self, href):
        self.hrefs.append(href)
        return ASSIGNEES


async def test_preview_type_change_shows_status_reset_and_transitions(monkeypatch):
    fake = _FormClient()
    monkeypatch.setattr(wp, "get_client", lambda: fake)

    result = await wp.get_work_package_allowed_values(work_package_id=5253, type_id=1)

    assert fake.form_calls == [(5253, {"type_id": 1})]
    assert "dry run" in result
    assert "Bug (ID: 7) → **Task (ID: 1)** after the change" in result
    assert "In development (ID: 3) → **New (ID: 1)** after the change" in result
    assert "Allowed (2): 1: New, 2: In specification" in result
    assert "Allowed (2): 1: Task, 7: Bug" in result
    # Linked collection followed with a page size, and the total reported.
    assert fake.hrefs == ["/api/v3/projects/98/available_assignees?pageSize=50"]
    assert "Allowed (2 of 75): 5: Ada, 6: Grace" in result
    assert "**Priority** (`priority`): Normal (ID: 8)\n  Allowed: any value" in result
    assert "**Version** (`version`): none\n  Allowed: none" in result
    assert "Validation errors" in result
    assert "status: Status is invalid because no valid transition exists." in result


async def test_custom_fields_and_unknown_field(monkeypatch):
    monkeypatch.setattr(wp, "get_client", lambda: _FormClient())

    result = await wp.get_work_package_allowed_values(
        work_package_id=5253, fields="percentageDone, bogus"
    )

    assert "**% Complete** (`percentageDone`): 50 (read-only)" in result
    assert "Unknown field(s): bogus" in result
    assert "status" in result.split("Available:")[1]


async def test_move_preview_sends_project_change(monkeypatch):
    fake = _FormClient(form={"_embedded": {"payload": {}, "schema": {}}})
    monkeypatch.setattr(wp, "get_client", lambda: fake)

    result = await wp.get_work_package_allowed_values(
        work_package_id=5253, project_id=12, fields="status"
    )

    assert fake.form_calls == [(5253, {"project_id": 12})]
    assert "OpenProject would accept these changes" in result


async def test_create_form_used_without_work_package(monkeypatch):
    fake = _FormClient()
    monkeypatch.setattr(wp, "get_client", lambda: fake)

    result = await wp.get_work_package_allowed_values(project_id=98, type_id=1)

    assert fake.create_calls == [(98, {"type_id": 1})]
    assert fake.form_calls == []
    assert "new work package in project 98" in result
    assert "**Status** (`status`): New (ID: 1)" in result


async def test_create_form_ignores_missing_subject(monkeypatch):
    form = {
        "_embedded": {
            "payload": {},
            "schema": {"status": {"type": "Status", "name": "Status"}},
            "validationErrors": {
                "subject": {"message": "Subject can't be blank."},
            },
        }
    }
    monkeypatch.setattr(wp, "get_client", lambda: _FormClient(form=form))

    result = await wp.get_work_package_allowed_values(project_id=98, type_id=1)

    assert "Subject can't be blank" not in result
    assert "OpenProject would accept these changes" in result


async def test_requires_work_package_or_project(monkeypatch):
    monkeypatch.setattr(wp, "get_client", lambda: _FormClient())
    with pytest.raises(ToolError, match=r"^Invalid input: "):
        await wp.get_work_package_allowed_values()


async def test_booleans_show_as_yes_no(monkeypatch):
    """Booleans read "Yes"/"No" like everywhere else, not Python's True/False (#194)."""

    class _BooleanForm(_FormClient):
        async def get_work_package(self, wp_id):
            return {**CURRENT, "scheduleManually": True, "customField3": False}

        async def get_work_package_form(self, wp_id, changes, current=None):
            return {
                "_embedded": {
                    "payload": {"scheduleManually": False, "customField3": False},
                    "schema": {
                        "scheduleManually": {
                            "type": "Boolean",
                            "name": "Manual scheduling",
                            "writable": True,
                        },
                        "customField3": {
                            "type": "Boolean",
                            "name": "Approved",
                            "writable": True,
                            "allowedValues": [True, False],
                        },
                    },
                }
            }

    monkeypatch.setattr(wp, "get_client", lambda: _BooleanForm())

    result = await wp.get_work_package_allowed_values(
        work_package_id=5253, fields=["scheduleManually", "customField3"]
    )

    assert (
        "**Manual scheduling** (`scheduleManually`): Yes → **No** after the change\n"
        in result
    )
    assert "**Approved** (`customField3`): No\n  Allowed (2): Yes, No\n" in result
    assert "True" not in result
    assert "False" not in result


# --- client form endpoints ---------------------------------------------------


class _RecordingClient(OpenProjectClient):
    def __init__(self):
        super().__init__("https://op.test", "key")
        self.requests = []

    async def _request(self, method, endpoint, data=None):
        self.requests.append((method, endpoint, data))
        return {"id": 5253, "lockVersion": 4}


async def test_client_form_payloads_match_update_payloads():
    client = _RecordingClient()

    await client.get_work_package_form(5253, {"type_id": 1, "project_id": 12})
    await client.get_create_form("tasks", {"type_id": 1})
    await client.get_by_href("/api/v3/projects/98/available_assignees?pageSize=50")
    await client.get_by_href("https://op.test/api/v3/versions/3")

    _, endpoint, body = client.requests[1]
    assert endpoint == "/work_packages/5253/form"
    assert body == {
        "lockVersion": 4,
        "_links": {
            "type": {"href": "/api/v3/types/1"},
            "project": {"href": "/api/v3/projects/12"},
        },
    }
    assert client.requests[2][:2] == ("POST", "/projects/tasks/work_packages/form")
    assert client.requests[2][2] == {"_links": {"type": {"href": "/api/v3/types/1"}}}
    assert client.requests[3][:2] == (
        "GET",
        "/projects/98/available_assignees?pageSize=50",
    )
    assert client.requests[4][:2] == ("GET", "/versions/3")


# --- update_work_package: unrequested changes --------------------------------


class _UpdateClient:
    def __init__(self, after):
        self.after = after
        self.currents = []

    async def get_work_package(self, wp_id):
        return CURRENT

    async def update_work_package(self, wp_id, data, current=None):
        self.currents.append(current)
        return self.after


AFTER_TYPE_CHANGE = {
    "id": 5253,
    "subject": "S",
    "percentageDone": 0,
    "_embedded": {},
    "_links": {
        **CURRENT["_links"],
        "type": {"href": "/api/v3/types/1", "title": "Task"},
        "status": {"href": "/api/v3/statuses/1", "title": "New"},
    },
}


async def test_type_change_reports_status_reset(monkeypatch):
    fake = _UpdateClient(AFTER_TYPE_CHANGE)
    monkeypatch.setattr(wp, "get_client", lambda: fake)

    result = await wp.update_work_package(work_package_id=5253, type_id=1)

    assert fake.currents == [CURRENT]  # fetched once, reused for the lock version
    assert "Also changed by OpenProject (not requested)" in result
    assert "status: In development (ID: 3) → New (ID: 1)" in result
    assert "percentageDone: 50 → 0" in result
    assert "type:" not in result  # requested, so not reported


async def test_requested_changes_are_not_reported(monkeypatch):
    after = {**AFTER_TYPE_CHANGE, "percentageDone": 50}
    fake = _UpdateClient(after)
    monkeypatch.setattr(wp, "get_client", lambda: fake)

    result = await wp.update_work_package(work_package_id=5253, type_id=1, status_id=1)

    assert "not requested" not in result
