"""Realistic OpenProject API v3 (HAL) payloads for characterization tests.

Shapes follow what OpenProject 17 returns (embedded resources, `_links` with
`href` + `title`, ISO-8601 durations for hours); values are made up.
"""


def collection(elements, total=None):
    return {
        "_type": "Collection",
        "total": len(elements) if total is None else total,
        "count": len(elements),
        "_embedded": {"elements": elements},
    }


WORK_PACKAGES = [
    {
        "id": 101,
        "subject": "Calibrate laser module",
        "startDate": "2026-11-02",
        "dueDate": "2026-11-20",
        "percentageDone": 40,
        "createdAt": "2026-10-28T09:12:00Z",
        "updatedAt": "2026-11-18T13:06:23Z",
        "_embedded": {
            "type": {"id": 1, "name": "Task"},
            "status": {"id": 7, "name": "In progress", "isClosed": False},
            "priority": {"id": 9, "name": "High"},
            "project": {"id": 98, "name": "CS Tasks", "identifier": "tasks"},
            "assignee": {"id": 3, "name": "Ada Lovelace"},
        },
        "_links": {
            "status": {"href": "/api/v3/statuses/7", "title": "In progress"},
            "assignee": {"href": "/api/v3/users/3", "title": "Ada Lovelace"},
            "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
        },
    },
    {
        "id": 102,
        "subject": "Write release notes",
        "dueDate": None,
        "percentageDone": 0,
        "_embedded": {
            "type": {"id": 4, "name": "Feature"},
            "status": {"id": 1, "name": "New", "isClosed": False},
            "priority": {"id": 8, "name": "Normal"},
            "project": {"id": 98, "name": "CS Tasks", "identifier": "tasks"},
        },
        "_links": {
            "status": {"href": "/api/v3/statuses/1", "title": "New"},
            "assignee": {"href": None},
            "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
        },
    },
]

PROJECTS = [
    {
        "id": 98,
        "name": "CS Tasks",
        "identifier": "tasks",
        "active": True,
        "description": {"format": "markdown", "raw": "Customer service tasks"},
        "_links": {"parent": {"href": None}},
    },
    {
        "id": 465,
        "name": "Tasks",
        "identifier": "tasks-2",
        "active": True,
        "_links": {"parent": {"href": "/api/v3/projects/98"}},
    },
]

STATUSES = [
    {"id": 1, "name": "New", "position": 1, "isClosed": False, "isDefault": True},
    {
        "id": 7,
        "name": "In progress",
        "position": 7,
        "isClosed": False,
        "isDefault": False,
    },
    {"id": 13, "name": "Closed", "position": 13, "isClosed": True, "isDefault": False},
]

TYPES = [
    {"id": 1, "name": "Task", "isMilestone": False, "isDefault": True},
    {"id": 2, "name": "Milestone", "isMilestone": True, "isDefault": False},
]

PRIORITIES = [
    {"id": 7, "name": "Low", "position": 1, "isDefault": False, "isActive": True},
    {"id": 8, "name": "Normal", "position": 2, "isDefault": True, "isActive": True},
]

USERS = [
    {
        "id": 3,
        "name": "Ada Lovelace",
        "login": "ada",
        "email": "ada@example.test",
        "status": "active",
        "admin": True,
    },
    {
        "id": 4,
        "name": "Alan Turing",
        "login": "alan",
        "email": "alan@example.test",
        "status": "locked",
        "admin": False,
    },
]

TIME_ENTRIES = [
    {
        "id": 501,
        "hours": "PT1H30M",
        "spentOn": "2026-11-03",
        "comment": {"format": "plain", "raw": "Alignment"},
        "_embedded": {
            "workPackage": {"subject": "Calibrate laser module"},
            "user": {"name": "Ada Lovelace"},
            "activity": {"name": "Development"},
        },
    },
    {
        "id": 502,
        "hours": "PT2H",
        "spentOn": "2026-11-04",
        "comment": {"raw": ""},
        "_embedded": {
            "workPackage": {"subject": "Calibrate laser module"},
            "user": {"name": "Alan Turing"},
            "activity": {"name": "Testing"},
        },
    },
]

VERSIONS = [
    {
        "id": 181,
        "name": "Version 1",
        "status": "open",
        "startDate": "2026-01-01",
        "endDate": "2026-12-31",
        "description": {"raw": "First release"},
        "_links": {
            "definingProject": {"href": "/api/v3/projects/98", "title": "CS Tasks"}
        },
    },
]
