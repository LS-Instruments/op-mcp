"""Realistic OpenProject API v3 (HAL) payloads for characterization tests.

Shapes follow what OpenProject 17 returns (embedded resources, `_links` with
`href` + `title`, ISO-8601 durations for hours); values are made up.
"""

import copy


def collection(elements, total=None):
    return {
        "_type": "Collection",
        "total": len(elements) if total is None else total,
        "count": len(elements),
        "_embedded": {"elements": elements},
    }


# A work package's type, status and priority links as OpenProject 15-18 send
# them, titled with their names (work_package_representer.rb; the recorded
# tests/contract/fixtures/<major>/work_package*.json).
WORK_PACKAGE_LINKS = {
    "type": {"href": "/api/v3/types/1", "title": "Task"},
    "status": {"href": "/api/v3/statuses/1", "title": "New"},
    "priority": {"href": "/api/v3/priorities/8", "title": "Normal"},
    "assignee": {"href": None},
    "parent": {"href": None},
}


def listed_work_package(wp_id, subject, **fields):
    """A work package as a list returns it on OpenProject 15-18: nothing
    embedded, its type, status and priority linked. ``fields`` replace its
    own; ``_links`` in them replace links of the same name."""
    links = fields.pop("_links", {})
    return {
        "_type": "WorkPackage",
        "id": wp_id,
        "subject": subject,
        "startDate": None,
        "dueDate": None,
        "percentageDone": None,
        **fields,
        "_links": {
            "self": {"href": f"/api/v3/work_packages/{wp_id}", "title": subject},
            **WORK_PACKAGE_LINKS,
            **links,
        },
    }


def work_package(wp_id, subject, **fields):
    """A work package as GET /work_packages/{id} returns it on OpenProject
    15-18: a listed one's links, with its type, status, priority and project
    also embedded, its scheduling mode, lock version and timestamps."""
    embedded = {
        "type": {"_type": "Type", "id": 1, "name": "Task"},
        "status": {"_type": "Status", "id": 1, "name": "New", "isClosed": False},
        "priority": {"_type": "Priority", "id": 8, "name": "Normal"},
        "project": {
            "_type": "Project",
            "id": 98,
            "name": "CS Tasks",
            "identifier": "tasks",
        },
    }
    single = {
        "lockVersion": 1,
        "scheduleManually": False,
        "createdAt": "2026-10-28T09:12:00.120Z",
        "updatedAt": "2026-11-18T13:06:23.457Z",
        "_embedded": embedded,
        **fields,
    }
    links = single.pop("_links", {})
    project = {"project": {"href": "/api/v3/projects/98", "title": "CS Tasks"}}
    return listed_work_package(wp_id, subject, **single, _links={**project, **links})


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
# The closed ones: a status a single work package embeds says so itself.
_CLOSED = {status["id"] for status in STATUSES if status["isClosed"]}


def statuses_collection():
    """GET /statuses as OpenProject 15-18 answer it, with ``STATUSES``: what
    a list of work packages reads whether each status is closed from
    (#569)."""
    return collection(copy.deepcopy(STATUSES))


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


def _time_entry_links(entry_id, user, activity):
    """A listed time entry's links, as OpenProject 17.5+ sends them: a collection
    embeds no resources (15-18), so its work package, user and activity are
    only links, titled with their names. ``entity`` (16+) is the work package
    again, and ``workPackage`` its deprecated twin."""
    work_package = {
        "href": "/api/v3/work_packages/101",
        "title": "Calibrate laser module",
    }
    return {
        "self": {"href": f"/api/v3/time_entries/{entry_id}"},
        "project": {"href": "/api/v3/projects/98", "title": "CS Tasks"},
        "entity": {**work_package, "displayId": "101"},
        "workPackage": work_package,
        "user": {"href": f"/api/v3/users/{user[0]}", "title": user[1]},
        "activity": {
            "href": f"/api/v3/time_entries/activities/{activity[0]}",
            "title": activity[1],
        },
    }


def time_entry(
    entry_id=501,
    hours="PT1H30M",
    spent_on="2026-11-03",
    comment="",
    *,
    user=(3, "Ada Lovelace"),
    activity=(2, "Development"),
    embedded=False,
):
    """A time entry as OpenProject 17.5+ sends it: in a collection, its work
    package, user and activity only as links (``_time_entry_links``); in a
    write's answer (``embedded``) also embedded, under the links' titles
    (tests/contract/fixtures/*/time_entry_created.json)."""
    entry = {
        "_type": "TimeEntry",
        "id": entry_id,
        "ongoing": False,
        "hours": hours,
        "spentOn": spent_on,
        "comment": {
            "format": "plain",
            "raw": comment,
            "html": f"<p>{comment}</p>" if comment else "",
        },
        "_links": _time_entry_links(entry_id, user, activity),
    }
    if embedded:
        entry["_embedded"] = {
            "workPackage": {"id": 101, "subject": "Calibrate laser module"},
            "user": {"id": user[0], "name": user[1]},
            "activity": {"id": activity[0], "name": activity[1]},
        }
    return entry


TIME_ENTRIES = [
    {
        "_type": "TimeEntry",
        "id": 501,
        "ongoing": False,
        "hours": "PT1H30M",
        "spentOn": "2026-11-03",
        "comment": {"format": "plain", "raw": "Alignment", "html": "<p>Alignment</p>"},
        "_links": _time_entry_links(501, (3, "Ada Lovelace"), (2, "Development")),
    },
    {
        "_type": "TimeEntry",
        "id": 502,
        "ongoing": False,
        "hours": "PT2H",
        "spentOn": "2026-11-04",
        "comment": {"format": "plain", "raw": "", "html": ""},
        "_links": _time_entry_links(502, (4, "Alan Turing"), (3, "Testing")),
    },
]

VERSIONS = [
    {
        "id": 181,
        "name": "Version 1",
        "status": "open",
        "sharing": "none",
        "startDate": "2026-01-01",
        "endDate": "2026-12-31",
        "description": {"raw": "First release"},
        "_links": {
            "definingProject": {"href": "/api/v3/projects/98", "title": "CS Tasks"}
        },
    },
]


SPRINT_STATUS_URN = "urn:openproject-org:api:v3:sprints:status:"
SPRINT_STATUS_TITLES = {
    "in_planning": "In planning",
    "active": "Active",
    "completed": "Completed",
}


def sprint(sprint_id, name, status="active", **fields):
    """A sprint as OpenProject 17.3-18 return it (sprint_representer.rb; the
    recorded tests/contract/fixtures/<major>/sprint*.json): its status linked
    as a URN, titled in the API user's language, its defining project
    linked, both dates (null when unset) and its timestamps. ``fields``
    replace its own; ``_links`` in them replace links of the same name."""
    links = fields.pop("_links", {})
    return {
        "_type": "Sprint",
        "id": sprint_id,
        "name": name,
        "startDate": "2026-09-01",
        "finishDate": "2026-09-14",
        "createdAt": "2026-08-01T09:00:00.000Z",
        "updatedAt": "2026-08-02T09:00:00.000Z",
        **fields,
        "_links": {
            "self": {"href": f"/api/v3/sprints/{sprint_id}", "title": name},
            "status": {
                "href": SPRINT_STATUS_URN + status,
                "title": SPRINT_STATUS_TITLES.get(status, status),
            },
            "definingWorkspace": {
                "href": "/api/v3/projects/3",
                "title": "Demo Project",
            },
            **links,
        },
    }


# What OpenProject 15-18 answer a create or an update of a work package with
# (POST /work_packages, PATCH /work_packages/{id}): the work package in full,
# as GET returns it, its type, status, priority and project linked and
# embedded (the recorded tests/contract/fixtures/<major>/work_package_created
# .json and percentage_done_update_work_based.json).
_WRITTEN_DEFAULTS = {
    "type": ("types", {"_type": "Type", "id": 1, "name": "Task"}),
    "status": (
        "statuses",
        {"_type": "Status", "id": 1, "name": "New", "isClosed": False},
    ),
    "priority": ("priorities", {"_type": "Priority", "id": 8, "name": "Normal"}),
    "project": (
        "projects",
        {"_type": "Project", "id": 98, "name": "CS Tasks", "identifier": "tasks"},
    ),
}


def _id_of(href):
    tail = str(href or "").rstrip("/").rsplit("/", 1)[-1]
    return int(tail) if tail.isascii() and tail.isdigit() else None


def answered(wp):
    """``wp`` as OpenProject 15-18 answer a write with it, or a read of a
    single work package: what a test gives, with what such an answer always
    holds filled in where the test leaves it out, so that it reads as the
    test meant it:

    - its type, status, priority and project embedded: the one the test
      links (a link's title is the embedded name; a status is closed when
      ``STATUSES`` says so), else Task, New, Normal and project 98;
    - an assignee and a parent linked (``{"href": null}`` for none), the
      assignee from the embedded one where the test embeds it;
    - its subject, scheduling mode (automatic), lock version and times.

    Only what the test leaves out is added, so a test that compares a
    work package before and after a write sees only the differences it
    made.
    """
    wp = copy.deepcopy(dict(wp))
    links = dict(wp.get("_links") or {})
    embedded = dict(wp.get("_embedded") or {})
    for name, (_, default) in _WRITTEN_DEFAULTS.items():
        if isinstance(embedded.get(name), dict):
            continue
        link = links.get(name)
        if isinstance(link, dict) and link.get("href"):
            embedded[name] = {
                **default,
                "id": _id_of(link["href"]),
                "name": link.get("title") or default["name"],
            }
            if name == "status":
                embedded[name]["isClosed"] = embedded[name]["id"] in _CLOSED
        else:
            embedded[name] = dict(default)
    assignee = embedded.get("assignee")
    if "assignee" not in links:
        links["assignee"] = (
            {"href": f"/api/v3/users/{assignee['id']}", "title": assignee.get("name")}
            if isinstance(assignee, dict)
            else {"href": None}
        )
    links.setdefault("parent", {"href": None})
    wp["_links"] = links
    wp["_embedded"] = embedded
    wp.setdefault("_type", "WorkPackage")
    wp.setdefault("subject", "Untitled")
    wp.setdefault("scheduleManually", False)
    wp.setdefault("lockVersion", 1)
    wp.setdefault("createdAt", "2026-11-02T08:15:00.000Z")
    wp.setdefault("updatedAt", "2026-11-02T08:15:00.000Z")
    return wp


def comment_answer(activity):
    """``activity`` as OpenProject 15-18 answer a comment with it (POST
    /work_packages/{id}/activities): an Activity::Comment with its ID, the
    comment, the time and the user who posted it linked by href alone (the
    recorded activity_comment_created.json), filled in where the test leaves
    them out."""
    activity = copy.deepcopy(dict(activity))
    activity.setdefault("_type", "Activity::Comment")
    activity.setdefault("createdAt", "2026-11-30T08:00:00.000Z")
    activity.setdefault("details", [])
    return activity


# The types OpenProject 15-18 schedule by: only these carry a lag
# (relation_representer.rb sends ``lag`` for them alone, null when unset).
_SCHEDULING_TYPES = ("follows", "precedes")


def relation(
    relation_id,
    from_wp=(2, "Write release notes"),
    to_wp=(1, "Calibrate laser module"),
    kind="relates",
    *,
    lag=None,
    description=None,
    embedded=False,
):
    """A relation as OpenProject 15-18 send it (relation_representer.rb; the
    recorded tests/contract/fixtures/<major>/relation*.json): its two work
    packages linked, each titled with its subject, the lag only for follows
    and precedes (null when unset), and the description (null for none). In
    a collection nothing is embedded; a single relation and a write's
    answer (``embedded``) also embed both work packages. ``from_wp`` and
    ``to_wp`` are (ID, subject)."""
    rel = {
        "_type": "Relation",
        "id": relation_id,
        "name": kind,
        "type": kind,
        "reverseType": kind,
        "description": description,
        "_links": {
            "self": {"href": f"/api/v3/relations/{relation_id}"},
            "from": {
                "href": f"/api/v3/work_packages/{from_wp[0]}",
                "title": from_wp[1],
            },
            "to": {"href": f"/api/v3/work_packages/{to_wp[0]}", "title": to_wp[1]},
        },
    }
    if kind in _SCHEDULING_TYPES:
        rel["lag"] = lag
    if embedded:
        rel["_embedded"] = {
            "from": {"id": from_wp[0], "subject": from_wp[1]},
            "to": {"id": to_wp[0], "subject": to_wp[1]},
        }
    return rel
