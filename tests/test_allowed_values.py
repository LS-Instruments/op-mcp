"""Unit coverage for get_work_package_allowed_values and the unrequested-change
report in update_work_package (issue #19). Network-free."""

import pytest
from fastmcp.exceptions import ToolError
from fixtures import hal

from openproject_mcp.api.errors import AuthError, NotFound
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.services import links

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


async def test_preview_type_change_shows_status_reset_and_transitions(tool_text):
    fake = _FormClient()

    result = await tool_text(
        "get_work_package_allowed_values", fake, work_package_id=5253, type_id=1
    )

    assert fake.form_calls == [(5253, {"type_id": 1})]
    assert "dry run" in result
    assert "Bug (ID: 7) → **Task (ID: 1)** after the change" in result
    assert "In development (ID: 3) → **New (ID: 1)** after the change" in result
    assert "Allowed (2): New (ID: 1), In specification (ID: 2)" in result
    assert "Allowed (2): Task (ID: 1), Bug (ID: 7)" in result
    # Linked collection followed with a page size, and the total reported.
    assert fake.hrefs == ["/api/v3/projects/98/available_assignees?pageSize=50"]
    assert "Allowed (2 of 75): Ada (ID: 5), Grace (ID: 6)" in result
    assert "**Priority** (`priority`): Normal (ID: 8)\n  Allowed: any value" in result
    assert "**Version** (`version`): none\n  Allowed: none" in result
    assert "Validation errors" in result
    assert "status: Status is invalid because no valid transition exists." in result


async def test_custom_fields_and_unknown_field(tool_text):
    result = await tool_text(
        "get_work_package_allowed_values",
        _FormClient(),
        work_package_id=5253,
        fields="percentageDone, bogus",
    )

    assert "**% Complete** (`percentageDone`): 50 (read-only)" in result
    assert "Unknown field(s): bogus" in result
    assert "status" in result.split("Available:")[1]


async def test_move_preview_sends_project_change(tool_text):
    fake = _FormClient(form={"_embedded": {"payload": {}, "schema": {}}})

    result = await tool_text(
        "get_work_package_allowed_values",
        fake,
        work_package_id=5253,
        project_id=12,
        fields="status",
    )

    assert fake.form_calls == [(5253, {"project_id": 12})]
    assert "OpenProject would accept these changes" in result


def _move_form(*fields: str) -> dict:
    """An edit form proposing a move, as OpenProject sends it: the assignee
    and the responsible still link to the work package's own assignees."""
    linked = {
        "allowedValues": {"href": "/api/v3/work_packages/5253/available_assignees"}
    }
    return {
        "_embedded": {
            "payload": {},
            "schema": {
                field: {
                    "type": "User",
                    "name": field.title(),
                    "writable": True,
                    "_links": linked,
                }
                for field in fields
            },
        }
    }


async def test_a_move_lists_the_proposed_projects_assignees(tool_text):
    """The form's link answers for the work package's current project, so a
    move would list people the proposed project doesn't accept (#511)."""
    fake = _FormClient(form=_move_form("assignee", "responsible"))

    await tool_text(
        "get_work_package_allowed_values",
        fake,
        work_package_id=5253,
        project_id=12,
        fields=["assignee", "responsible"],
    )

    assert fake.hrefs == ["/api/v3/projects/12/available_assignees?pageSize=50"] * 2


async def test_a_move_on_17_lists_the_proposed_workspaces_assignees(tool_text):
    class _Client(_FormClient):
        async def get_api_spec(self):
            return {"paths": {"/api/v3/workspaces/{id}/work_packages": {}}}

    fake = _Client(form=_move_form("assignee"))

    await tool_text(
        "get_work_package_allowed_values",
        fake,
        work_package_id=5253,
        project_id=12,
        fields="assignee",
    )

    assert fake.hrefs == ["/api/v3/workspaces/12/available_assignees?pageSize=50"]


@pytest.mark.parametrize("project_id", [None, 98])  # no move, or to where it is
async def test_without_a_move_the_forms_link_is_followed(tool_text, project_id):
    fake = _FormClient(form=_move_form("assignee"))

    await tool_text(
        "get_work_package_allowed_values",
        fake,
        work_package_id=5253,
        project_id=project_id,
        fields="assignee",
    )

    assert fake.hrefs == ["/api/v3/work_packages/5253/available_assignees?pageSize=50"]


@pytest.mark.parametrize("error", [NotFound(404, "gone"), AuthError(403, "hidden")])
async def test_a_move_to_a_project_out_of_reach_lists_no_one(tool_text, error):
    """The form reports the bad project as a validation error; the proposed
    project's assignees answer 404 or 403, which mustn't fail the preview."""
    form = _move_form("assignee")
    form["_embedded"]["validationErrors"] = {
        "project": {
            "_type": "Error",
            "message": "Project can't be blank.",
            "_embedded": {"details": {"attribute": "project"}},
        }
    }

    class _Client(_FormClient):
        async def get_by_href(self, href):
            self.hrefs.append(href)
            raise error

    fake = _Client(form=form)

    result = await tool_text(
        "get_work_package_allowed_values",
        fake,
        work_package_id=5253,
        project_id=999999,
        fields="assignee",
    )

    assert fake.hrefs == ["/api/v3/projects/999999/available_assignees?pageSize=50"]
    assert "Allowed: none" in result
    assert "Project can't be blank." in result


async def test_a_work_package_without_a_project_link_counts_as_moving(tool_text):
    current = {**CURRENT, "_links": {**CURRENT["_links"], "project": {"href": None}}}

    class _NoProject(_FormClient):
        async def get_work_package(self, wp_id):
            return current

        async def get_work_package_form(self, wp_id, changes, current=None):
            self.form_calls.append((wp_id, dict(changes)))
            return self.form

    fake = _NoProject(form=_move_form("assignee"))

    await tool_text(
        "get_work_package_allowed_values",
        fake,
        work_package_id=5253,
        project_id=98,
        fields="assignee",
    )

    assert fake.hrefs == ["/api/v3/projects/98/available_assignees?pageSize=50"]


@pytest.mark.parametrize(
    "href, scope, project_id, expected",
    [
        (
            "/api/v3/work_packages/5/available_assignees",
            "workspaces",
            12,
            "/api/v3/workspaces/12/available_assignees",
        ),
        (  # a server under a sub-path, and the query, are kept
            "/openproject/api/v3/work_packages/5/available_assignees?pageSize=50",
            "projects",
            12,
            "/openproject/api/v3/projects/12/available_assignees?pageSize=50",
        ),
        ("/api/v3/projects/3/available_assignees", "projects", 12, None),
        ("/api/v3/work_packages/5/available_watchers", "projects", 12, None),
        ("/api/v3/work_packages/5/available_assignees_x", "projects", 12, None),
    ],
)
def test_project_assignees(href, scope, project_id, expected):
    assert links.project_assignees(href, scope, project_id) == expected


async def test_create_form_used_without_work_package(tool_text):
    fake = _FormClient()

    result = await tool_text(
        "get_work_package_allowed_values", fake, project_id=98, type_id=1
    )

    assert fake.create_calls == [(98, {"type_id": 1})]
    assert fake.form_calls == []
    assert "new work package in project #98" in result
    assert "**Status** (`status`): New (ID: 1)" in result


async def test_create_form_ignores_missing_subject(tool_text):
    form = {
        "_embedded": {
            "payload": {},
            "schema": {
                "status": {"type": "Status", "name": "Status", "writable": True}
            },
            "validationErrors": {
                "subject": {"message": "Subject can't be blank."},
            },
        }
    }

    result = await tool_text(
        "get_work_package_allowed_values",
        _FormClient(form=form),
        project_id=98,
        type_id=1,
    )

    assert "Subject can't be blank" not in result
    assert "OpenProject would accept these changes" in result


async def test_requires_work_package_or_project(tool_text):
    with pytest.raises(ToolError, match=r"^Invalid input: "):
        await tool_text("get_work_package_allowed_values", _FormClient())


async def test_booleans_show_as_yes_no(tool_text):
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

    result = await tool_text(
        "get_work_package_allowed_values",
        _BooleanForm(),
        work_package_id=5253,
        fields=["scheduleManually", "customField3"],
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

    async def _request(self, method, endpoint, data=None, *, read=None):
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
    """Reads CURRENT and answers ``after``, as OpenProject 15-18 read and
    answer a work package (hal.answered)."""

    def __init__(self, after):
        self.after = after
        self.current = hal.answered(CURRENT)
        self.currents = []

    async def get_work_package(self, wp_id):
        return self.current

    async def update_work_package(self, wp_id, data, current=None):
        self.currents.append(current)
        return hal.answered(self.after)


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


async def test_type_change_reports_status_reset(tool_text):
    fake = _UpdateClient(AFTER_TYPE_CHANGE)

    result = await tool_text(
        "update_work_package", fake, work_package_id=5253, type_id=1
    )

    # Fetched once, reused for the lock version.
    assert fake.currents == [fake.current]
    assert "Also changed by OpenProject (not requested)" in result
    assert "status: In development (ID: 3) → New (ID: 1)" in result
    assert "percentage_done: 50% → 0%" in result
    assert "type:" not in result  # requested, so not reported


async def test_requested_changes_are_not_reported(tool_text):
    after = {**AFTER_TYPE_CHANGE, "percentageDone": 50}
    fake = _UpdateClient(after)

    result = await tool_text(
        "update_work_package", fake, work_package_id=5253, type_id=1, status_id=1
    )

    assert "not requested" not in result
