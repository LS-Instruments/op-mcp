"""Record real OpenProject API responses for the contract tests (issue #47).

Starts a disposable OpenProject (tests/openproject_container.py), performs a
fixed set of calls (reads, the writes the tools make, and deliberately failing
calls), and writes each response to tests/contract/fixtures/<major>/<name>.json.
A failing area (Areas) doesn't stop the others; the run fails at the end. Run
once per supported major (the "Record contract fixtures" workflow does this on
CI; it changes the instance's settings, so never against a shared one):

    uv run python tests/contract/record_fixtures.py openproject/openproject:17.9.8
"""

import base64
import dataclasses
import json
import re
import secrets
import sys
import time
import traceback
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # tests/ (openproject_container)

import openproject_container as oc  # noqa: E402
from fake_storage import FakeStorage  # noqa: E402

from openproject_mcp import compat  # noqa: E402
from openproject_mcp.services import meetings as meeting_queries  # noqa: E402
from openproject_mcp.services import news as news_queries  # noqa: E402
from openproject_mcp.services import notifications as notification_queries  # noqa: E402
from openproject_mcp.services import projects as project_queries  # noqa: E402
from openproject_mcp.services import queries as query_services  # noqa: E402
from openproject_mcp.services import relations as relation_queries  # noqa: E402
from openproject_mcp.services import rescheduling  # noqa: E402
from openproject_mcp.services import sprints as sprint_queries  # noqa: E402
from openproject_mcp.services import users as user_queries  # noqa: E402
from openproject_mcp.services import work_packages as wp_queries  # noqa: E402
from openproject_mcp.services.filters import encode  # noqa: E402
from openproject_mcp.tools.work_packages import ALLOWED_VALUES_LIMIT  # noqa: E402

FIXTURES = HERE / "fixtures"

# The roles collection, filtered the way list_roles and get_role ask for it (#196).
ROLE_QUERIES = {
    "roles_project": user_queries.project_role_filters(),
    "roles_global": user_queries.global_role_filters(),
    "roles_builtin": user_queries.builtin_role_filters(),
}


ATTACHMENT_TEXT = b"contract fixture attachment\n"
ATTACHMENT_DESCRIPTION = "Contract attachment description"


def _send(instance, method: str, url: str, body=None, content_type=None):
    """(status, final URL, content type, body bytes); follows redirects."""
    req = urllib.request.Request(url, data=body, method=method)
    token = base64.b64encode(f"apikey:{instance.api_key}".encode()).decode()
    req.add_header("Authorization", f"Basic {token}")
    if content_type:
        req.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return (
                resp.status,
                resp.geturl(),
                resp.headers.get_content_type(),
                resp.read(),
            )
    except urllib.error.HTTPError as exc:
        return exc.code, url, exc.headers.get_content_type(), exc.read()


def upload_attachment(
    instance,
    wp_id: int,
    name: str,
    data: bytes,
    description: str | None = None,
    content_type: str = "text/plain",
    container: str = "work_packages",
):
    """Upload like the client does: multipart with a metadata and a file part,
    to a work package or, with ``container="wiki_pages"``, a wiki page."""
    metadata: dict[str, Any] = {"fileName": name}
    if description:
        metadata["description"] = {"raw": description}
    boundary = "openproject-mcp-" + secrets.token_hex(8)
    body = (
        (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="metadata"\r\n'
            "Content-Type: application/json\r\n\r\n"
            + json.dumps(metadata)
            + f"\r\n--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode()
        + data
        + f"\r\n--{boundary}--\r\n".encode()
    )
    status, _, _, raw = _send(
        instance,
        "POST",
        f"{instance.url}/api/v3/{container}/{wp_id}/attachments",
        body,
        f"multipart/form-data; boundary={boundary}",
    )
    return status, json.loads(raw) if raw else {}


def set_status_based_progress(container: str) -> bool:
    """Switch the instance to status-based progress calculation (best effort)."""
    result = oc._docker(
        "exec",
        "-u",
        "app",
        "-w",
        "/app",
        container,
        "bundle",
        "exec",
        "rails",
        "runner",
        "Setting.work_package_done_ratio = 'status'; puts \"MODE=#{Setting.work_package_done_ratio}\"",
        check=False,
        timeout=600,
    )
    ok = "MODE=status" in result.stdout
    print(
        f"  status-based progress mode: {'on' if ok else 'not available: ' + result.stderr[-200:]}",
        flush=True,
    )
    return ok


def saver(instance):
    """(directory, save(name, status, body)) for the instance's major version."""
    version = instance.core_version or "unknown"
    out = FIXTURES / version.split(".")[0]
    out.mkdir(parents=True, exist_ok=True)

    def save(name, status, body):
        (out / f"{name}.json").write_text(
            json.dumps(
                {"coreVersion": version, "status": status, "body": body},
                indent=1,
                sort_keys=True,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"  {name}: HTTP {status}", flush=True)
        return body

    return out, save


def record_roles(instance, save) -> None:
    """The seeded roles, unfiltered and through each filter list_roles uses."""
    save("roles_collection", *instance.call("GET", "/roles"))
    for name, filters in ROLE_QUERIES.items():
        save(
            name,
            *instance.call("GET", "/roles?filters=" + quote(json.dumps(filters))),
        )


def record_news(instance, save, project_id: int) -> None:
    """A news entry as create_news, get_news, update_news and list_news
    receive it (#319)."""
    status, news = instance.call(
        "POST",
        "/news",
        {
            "title": "Contract fixture",
            "summary": "Contract summary",
            "description": {"raw": "Contract **body**"},
            "_links": {"project": {"href": f"/api/v3/projects/{project_id}"}},
        },
    )
    save("news_created", status, news)
    save("news", *instance.call("GET", f"/news/{news['id']}"))
    save(
        "news_updated",
        *instance.call(
            "PATCH", f"/news/{news['id']}", {"title": "Contract fixture (edited)"}
        ),
    )
    filters = encode(news_queries.list_filters(project_id)) or ""
    save(
        "news_collection",
        *instance.call(
            "GET",
            f"/news?pageSize=5&filters={quote(filters)}"
            f"&sortBy={quote(news_queries.NEWEST_FIRST)}",
        ),
    )


def record(image: str) -> Path:
    instance = oc.start(image=image, keep=False)
    try:
        out, save = saver(instance)

        project = instance.create_scratch_project(prefix="contract")
        pid, type_id = project["id"], instance.type_id(project["id"])
        links = {
            "project": {"href": f"/api/v3/projects/{pid}"},
            "type": {"href": f"/api/v3/types/{type_id}"},
        }

        save("root", *instance.call("GET", ""))
        status, wp = instance.call(
            "POST", "/work_packages", {"subject": "Contract fixture", "_links": links}
        )
        save("work_package_created", status, wp)
        wp_id = wp["id"]
        save("work_package", *instance.call("GET", f"/work_packages/{wp_id}"))
        save(
            "work_packages_collection",
            *instance.call("GET", f"/projects/{pid}/work_packages?pageSize=5"),
        )
        save("project", *instance.call("GET", f"/projects/{pid}"))
        save("projects_collection", *instance.call("GET", "/projects?pageSize=5"))
        save("statuses_collection", *instance.call("GET", "/statuses"))
        save("types_collection", *instance.call("GET", "/types"))
        save("priorities_collection", *instance.call("GET", "/priorities"))
        record_roles(instance, save)
        record_news(instance, save, pid)
        # The harness's key is the seeded admin's (#249); test_connection and
        # check_permissions warn about a System-user key (#236), so record that
        # user's too.
        save("users_me", *instance.call("GET", "/users/me"))
        system = dataclasses.replace(
            instance, api_key=oc.mint_system_token(instance.container)[0]
        )
        save("users_me_system", *system.call("GET", "/users/me"))

        # Every area's results (#277), in work-based progress mode.
        areas = Areas()
        scope = project_scope(instance)
        version = areas.run("versions", record_versions, instance, save, pid, scope)
        member = areas.run("member", record_member, instance, save, pid, scope)
        areas.run("people", record_people, instance, save, pid)
        reads = areas.run(
            "work package reads",
            record_work_package_reads,
            instance,
            save,
            pid,
            scope,
            version,
            member,
        )
        areas.run("project types", record_project_types, instance, save, pid, scope)
        areas.run(
            "work package writes",
            record_work_package_writes,
            instance,
            save,
            pid,
            scope,
            version,
            member,
            reads,
        )
        areas.run("sprints", record_sprints, instance, save, pid, links, scope)
        areas.run("relations", record_relations, instance, save, links)
        areas.run("projects", record_projects, instance, save, pid, member)
        record_2_1_areas(areas, instance, save, pid, links, scope)
        record_2_2_areas(areas, instance, save)
        areas.run("watchers", record_watchers, instance, save)
        areas.run("custom fields", record_custom_fields, instance, save, scope)
        areas.run("saved queries", record_queries, instance, save)
        areas.run("notifications", record_notifications, instance, save)
        areas.run("comment edits", record_comment_edits, instance, save)
        areas.run("file links", record_file_links, instance, save)
        areas.run("meetings", record_meetings, instance, save)

        current = instance.call("GET", f"/work_packages/{wp_id}")[1]
        save(
            "work_package_form",
            *instance.call(
                "POST",
                f"/work_packages/{wp_id}/form",
                {"lockVersion": current["lockVersion"]},
            ),
        )

        # Deliberate errors: the bodies our error handling must understand.
        save("error_404_not_found", *instance.call("GET", "/work_packages/99999999"))
        save(
            "error_422_validation",
            *instance.call("POST", "/work_packages", {"subject": "", "_links": links}),
        )
        save(
            "error_400_invalid_filter",
            *instance.call(
                "GET",
                "/projects?filters="
                + quote(
                    json.dumps([{"no_such_filter": {"operator": "=", "values": ["1"]}}])
                ),
            ),
        )
        bumped = instance.call(
            "PATCH",
            f"/work_packages/{wp_id}",
            {
                "lockVersion": current["lockVersion"],
                "subject": "Contract fixture (edited)",
            },
        )[1]
        save(
            "error_409_conflict",
            *instance.call(
                "PATCH",
                f"/work_packages/{wp_id}",
                {"lockVersion": current["lockVersion"], "subject": "stale"},
            ),
        )
        # % Complete is writable in work-based progress mode (the default of a fresh
        # instance) and read-only in status-based mode (422 PropertyIsReadOnly),
        # which our update_work_package special-cases. Record both.
        status, updated = instance.call(
            "PATCH",
            f"/work_packages/{wp_id}",
            {"lockVersion": bumped["lockVersion"], "percentageDone": 50},
        )
        save("percentage_done_update_work_based", status, updated)
        if set_status_based_progress(instance.container):
            lock = instance.call("GET", f"/work_packages/{wp_id}")[1]["lockVersion"]
            save(
                "percentage_done_update_status_based",
                *instance.call(
                    "PATCH",
                    f"/work_packages/{wp_id}",
                    {"lockVersion": lock, "percentageDone": 70},
                ),
            )
            # The form's schema in this mode: does it mark % Complete read-only,
            # so a client could tell before writing (#6)?
            save(
                "work_package_form_status_based",
                *instance.call(
                    "POST", f"/work_packages/{wp_id}/form", {"lockVersion": lock}
                ),
            )

        # Attachments: the content endpoint isn't in the API spec, so record
        # that it works (#68): upload a file, then fetch its downloadLocation.
        upload_status, attachment = upload_attachment(
            instance, wp_id, "contract.txt", ATTACHMENT_TEXT
        )
        save("attachment_uploaded", upload_status, attachment)
        download = ((attachment.get("_links") or {}).get("downloadLocation") or {}).get(
            "href", ""
        )
        if download:
            status, final_url, content_type, content = _send(
                instance, "GET", instance.url + download
            )
            save(
                "attachment_content",
                status,
                {
                    "downloadLocation": download,
                    "redirected": final_url != instance.url + download,
                    "contentType": content_type,
                    "bytes": len(content),
                    "matchesUpload": content == ATTACHMENT_TEXT,
                },
            )

        # wp_id's history now holds edits and an attachment.
        if upload_status == 201:
            areas.run(
                "attachments",
                record_attachments,
                instance,
                save,
                wp_id,
                attachment["id"],
            )
        else:
            areas.skip("attachments", f"the first upload got HTTP {upload_status}")
        areas.run("activities", record_activities, instance, save, wp_id)
        areas.run("time entries", record_time_entries, instance, save, pid, wp_id)

        status, spec = instance.call("GET", "/spec.json")
        save(
            "api_spec_paths",
            status,
            {"paths": sorted((spec.get("paths") or {}).keys())},
        )
        areas.check()
        return out
    finally:
        instance.cleanup()
        oc.stop(instance, keep=False)


# --- #277: the responses every area's result models map -------------------
#
# Each area's recorder below runs in record() through Areas.run: a failing
# one is reported, the others still record, and record() fails at the end.
# They create data in the disposable container only (projects, users, a
# group, memberships, versions, sprints, a project module); no instance-wide
# setting changes besides set_status_based_progress, which runs after the
# areas through projects: attachments, activities and time entries record
# after it, in status-based progress mode.


class Areas:
    """Runs each area's recorder (#277). A failure is printed and kept, so the
    other areas of the major still record; check() raises it once everything
    else was saved, so the run fails but its fixtures can still be uploaded."""

    def __init__(self) -> None:
        self.failed: list[str] = []

    def run(self, name: str, recorder: Callable[..., Any], *args: Any) -> Any:
        """recorder(*args), or None if it fails or an argument is None (what
        a failed area would have returned)."""
        if any(arg is None for arg in args):
            self.skip(name, "it needs what a failed area returns")
            return None
        print(f"  [{name}]", flush=True)
        try:
            return recorder(*args)
        except Exception:
            print(f"  [{name}] FAILED\n{traceback.format_exc()}", flush=True)
            self.failed.append(name)
            return None

    def skip(self, name: str, why: str) -> None:
        print(f"  [{name}] NOT RECORDED: {why}", flush=True)
        self.failed.append(f"{name} ({why})")

    def check(self) -> None:
        if self.failed:
            raise RuntimeError("areas not recorded: " + "; ".join(self.failed))


def project_scope(instance) -> str:
    """The path prefix the project-scoped tools use, as compat.project_scope
    decides it: "workspaces" when the spec lists the workspace endpoints
    (17+), else "projects"."""
    _, spec = instance.call("GET", "/spec.json")
    paths = spec.get("paths") or {}
    return "workspaces" if compat.WORKSPACES_ENDPOINT in paths else "projects"


def as_user(instance, user: dict[str, Any]) -> oc.OpenProjectInstance:
    """The instance, called with another user's API key (create_user_with_token)."""
    return dataclasses.replace(instance, api_key=user["api_key"])


def major(instance) -> int:
    return int((instance.core_version or "0").split(".")[0])


def api_path(href: str) -> str:
    """An API href as instance.call takes it: the part after /api/v3."""
    return href.split("/api/v3", 1)[1]


def seeded_role(instance, filters, name: str, *, or_first: bool = False) -> int:
    """The ID of a seeded role, found by name among the roles the filters
    select (list_roles' filters). A loud error if there is none by that name,
    unless ``or_first`` allows the first one (said in the log)."""
    roles = instance.request("GET", "/roles?filters=" + quote(json.dumps(filters)))[
        "_embedded"
    ]["elements"]
    for role in roles:
        if role.get("name") == name:
            return int(role["id"])
    names = [role.get("name") for role in roles]
    if or_first and roles:
        print(f"  no seeded role {name!r}, using {names[0]!r}", flush=True)
        return int(roles[0]["id"])
    raise RuntimeError(f"no seeded role named {name!r} (the instance has {names})")


def milestone_type_id(instance, project_id: int) -> int:
    """The project's milestone type (isMilestone), or a loud failure.
    instance.type_id(pid, "Milestone") silently falls back to the first type."""
    types = instance.request("GET", f"/projects/{project_id}/types")["_embedded"][
        "elements"
    ]
    for work_type in types:
        if work_type.get("isMilestone"):
            return int(work_type["id"])
    raise RuntimeError(
        f"project {project_id} has no milestone type "
        f"(it has {[t.get('name') for t in types]})"
    )


def version_links(work_package: dict[str, Any], version: dict[str, Any]) -> dict:
    """A version link as the client sends it: ``version`` on 15-17.8,
    ``targetVersions`` (a list) on 17.9+ (#161)."""
    href = {"href": f"/api/v3/versions/{version['id']}"}
    if "targetVersions" in (work_package.get("_links") or {}):
        return {"targetVersions": [href]}
    return {"version": href}


def membership(instance, user: dict[str, Any], project_id: int, role_id: int):
    """Make the user a member of the project with one role; fails loudly."""
    status, body = instance.call(
        "POST",
        "/memberships",
        {
            "_links": {
                "principal": {"href": f"/api/v3/users/{user['id']}"},
                "project": {"href": f"/api/v3/projects/{project_id}"},
                "roles": [{"href": f"/api/v3/roles/{role_id}"}],
            }
        },
    )
    assert status == 201, body
    return body


def record_versions(instance, save, project_id: int, scope: str) -> dict:
    """Versions as create_version and list_versions receive them (#277): one
    with every field set, one with none, and the project's list through the
    endpoint the tool asks. Returns the minimal one: it is open, and
    OpenProject assigns work packages to open versions only."""
    defining = {"definingProject": {"href": f"/api/v3/projects/{project_id}"}}
    save(
        "version_created",
        *instance.call(
            "POST",
            "/versions",
            {
                "name": "Contract version",
                "description": {"raw": "Contract description"},
                "startDate": "2026-01-01",
                "endDate": "2026-12-31",
                "status": "locked",
                "_links": defining,
            },
        ),
    )
    status, minimal = instance.call(
        "POST", "/versions", {"name": "Contract minimal", "_links": defining}
    )
    save("version_created_minimal", status, minimal)
    assert status == 201, minimal
    save(
        "versions_collection",
        *instance.call("GET", f"/{scope}/{project_id}/versions"),
    )
    return minimal


def record_member(instance, save, project_id: int, scope: str) -> dict:
    """What an ordinary (non-admin) API key receives (#277): the API root
    without coreVersion, its /users/me, and the project's versions with one
    shared from a project it can't see. Returns the user, with its api_key: a
    Member of the scratch project, reused as an assignee and a caller."""
    hidden = instance.create_scratch_project(prefix="contract-hidden")
    status, shared = instance.call(
        "POST",
        "/versions",
        {
            "name": "Contract shared",
            "sharing": "system",
            "_links": {"definingProject": {"href": f"/api/v3/projects/{hidden['id']}"}},
        },
    )
    assert status == 201, shared
    user = instance.create_user_with_token()
    role = seeded_role(
        instance, user_queries.project_role_filters(), "Member", or_first=True
    )
    membership(instance, user, project_id, role)
    caller = as_user(instance, user)
    save("root_member", *caller.call("GET", ""))
    save("users_me_member", *caller.call("GET", "/users/me"))
    save(
        "versions_collection_member",
        *caller.call("GET", f"/{scope}/{project_id}/versions"),
    )
    return user


def record_people(instance, save, project_id: int) -> None:
    """Users, a role and memberships as the users and memberships tools
    receive them (#277): a user and a group, their memberships in the
    scratch project, a global membership, and the lists that show them.
    Placeholder users need an Enterprise token, so none is recorded."""
    login = f"contract-{secrets.token_hex(4)}"
    user = instance.request(
        "POST",
        "/users",
        {
            "login": login,
            "email": f"{login}@example.test",
            "firstName": "Contract",
            "lastName": "Fixture",
            "status": "active",
            "password": secrets.token_urlsafe(24) + "aA1!",
        },
    )
    save("user", *instance.call("GET", f"/users/{user['id']}"))
    # As get_users asks for it: every page, 100 at a time.
    save("users_collection", *instance.call("GET", "/users?offset=1&pageSize=100"))

    project_roles = user_queries.project_role_filters()
    member = seeded_role(instance, project_roles, "Member")
    reader = seeded_role(instance, project_roles, "Reader")
    # Not "Standard global role": OpenProject seeds it as a built-in role,
    # gives it to every user and refuses to grant it (422 roles: ungrantable).
    global_role = seeded_role(
        instance, user_queries.global_role_filters(), "Staff and projects manager"
    )
    save("role", *instance.call("GET", f"/roles/{member}"))

    group = instance.request(
        "POST", "/groups", {"name": f"Contract group {secrets.token_hex(4)}"}
    )

    def create(principal: str, roles: list[int], *, in_project: bool = True):
        # The payload create_membership's client method sends.
        links: dict[str, Any] = {
            "principal": {"href": principal},
            "roles": [{"href": f"/api/v3/roles/{r}"} for r in roles],
        }
        if in_project:
            links["project"] = {"href": f"/api/v3/projects/{project_id}"}
        return instance.call("POST", "/memberships", {"_links": links})

    status, created = create(f"/api/v3/users/{user['id']}", [member])
    save("membership_created", status, created)
    assert status == 201, created
    save("membership", *instance.call("GET", f"/memberships/{created['id']}"))
    save(
        "membership_updated",
        *instance.call(
            "PATCH",
            f"/memberships/{created['id']}",
            {
                "_links": {
                    "roles": [
                        {"href": f"/api/v3/roles/{member}"},
                        {"href": f"/api/v3/roles/{reader}"},
                    ]
                }
            },
        ),
    )
    status, by_group = create(f"/api/v3/groups/{group['id']}", [reader])
    save("membership_group_created", status, by_group)
    assert status == 201, by_group
    # A global membership: no project, a global role (admin only).
    status, global_membership = create(
        f"/api/v3/users/{user['id']}", [global_role], in_project=False
    )
    save("membership_global_created", status, global_membership)
    assert status == 201, global_membership

    def memberships(filters) -> str:
        return (
            f"/memberships?filters={quote(json.dumps(filters))}&offset=1&pageSize=100"
        )

    # As get_memberships asks for them: by principal (the user's project and
    # global memberships) and by project (the user's and the group's).
    save(
        "memberships_collection",
        *instance.call(
            "GET",
            memberships(
                [{"principal": {"operator": "=", "values": [str(user["id"])]}}]
            ),
        ),
    )
    save(
        "memberships_collection_project",
        *instance.call(
            "GET",
            memberships([{"project": {"operator": "=", "values": [str(project_id)]}}]),
        ),
    )
    save(
        "membership_deleted",
        *instance.call("DELETE", f"/memberships/{by_group['id']}"),
    )


def record_work_package_reads(
    instance, save, project_id: int, scope: str, version: dict, member: dict
) -> dict[str, int]:
    """The work packages list_work_packages, search_work_packages,
    get_work_package and list_work_package_children receive (#277): a parent
    with past dates, progress, a description, an assignee and a version; its
    child; a milestone; and the four tools' collections. Returns their IDs.
    The dates are relative to today, so each recording changes them."""
    project = {"href": f"/api/v3/projects/{project_id}"}
    links = {
        "project": project,
        "type": {"href": f"/api/v3/types/{instance.type_id(project_id)}"},
    }
    past = date.today() - timedelta(days=30)  # due before today: overdue

    status, parent = instance.call(
        "POST",
        "/work_packages",
        {
            "subject": "Contract parent",
            "description": {"raw": "Contract **description**"},
            "startDate": (past - timedelta(days=10)).isoformat(),
            "dueDate": past.isoformat(),
            "percentageDone": 40,
            "_links": {
                **links,
                "assignee": {"href": f"/api/v3/users/{member['id']}"},
            },
        },
    )
    assert status == 201, parent
    status, body = instance.call(
        "PATCH",
        f"/work_packages/{parent['id']}",
        {
            "lockVersion": parent["lockVersion"],
            "_links": version_links(parent, version),
        },
    )
    assert status == 200, body

    status, child = instance.call(
        "POST",
        "/work_packages",
        {
            "subject": "Contract child",
            "_links": {
                **links,
                "parent": {"href": f"/api/v3/work_packages/{parent['id']}"},
            },
        },
    )
    assert status == 201, child
    milestone_type = milestone_type_id(instance, project_id)
    status, milestone = instance.call(
        "POST",
        "/work_packages",
        {
            "subject": "Contract milestone",
            "date": past.isoformat(),
            "_links": {
                "project": project,
                "type": {"href": f"/api/v3/types/{milestone_type}"},
            },
        },
    )
    assert status == 201, milestone

    # get_work_package
    save("work_package_full", *instance.call("GET", f"/work_packages/{parent['id']}"))
    save("work_package_child", *instance.call("GET", f"/work_packages/{child['id']}"))
    save(
        "work_package_milestone",
        *instance.call("GET", f"/work_packages/{milestone['id']}"),
    )

    # list_work_package_children: the client's own call.
    children = json.dumps(
        [{"parent": {"operator": "=", "values": [str(parent["id"])]}}]
    )
    save(
        "work_package_children_collection",
        *instance.call(
            "GET", f"/work_packages?filters={quote(children)}&offset=1&pageSize=5"
        ),
    )

    # search_work_packages(query="Contract", project_id=...)
    search = encode(wp_queries.search_filters("Contract", True)) or ""
    save(
        "work_packages_search_collection",
        *instance.call(
            "GET",
            f"/{scope}/{project_id}/work_packages"
            f"?filters={quote(search)}&offset=1&pageSize=5",
        ),
    )

    # list_work_packages(project_id=..., overdue_only=True), by due date.
    overdue = (
        encode(wp_queries.list_filters(overdue_only=True, today=date.today())) or ""
    )
    order = wp_queries.sort_order("due_date") or ""
    save(
        "work_packages_overdue_collection",
        *instance.call(
            "GET",
            f"/{scope}/{project_id}/work_packages?filters={quote(overdue)}"
            f"&offset=1&pageSize=5&sortBy={quote(order)}",
        ),
    )
    return {"parent": parent["id"], "child": child["id"], "milestone": milestone["id"]}


def record_project_types(instance, save, project_id: int, scope: str) -> None:
    """The types of one project, as list_types(project_id) reads them (#277):
    under /projects on every major, under /workspaces on 17+."""
    save(
        "types_project_collection",
        *instance.call("GET", f"/projects/{project_id}/types"),
    )
    if scope == "workspaces":
        save(
            "types_workspace_collection",
            *instance.call("GET", f"/workspaces/{project_id}/types"),
        )


def record_work_package_writes(
    instance,
    save,
    project_id: int,
    scope: str,
    version: dict,
    member: dict,
    reads: dict[str, int],
) -> None:
    """What the work-package write tools, their reports and
    get_work_package_allowed_values receive (#277): a milestone, a child that
    takes its parent's dates, an update that sets links and one that moves a
    predecessor, the edit and create forms (a proposed change, an invalid
    one, the collections a form links), and what rescheduling and deletion
    read before and after a write. Work-based progress mode."""
    project = {"href": f"/api/v3/projects/{project_id}"}
    task = instance.type_id(project_id)
    milestone_type = milestone_type_id(instance, project_id)

    def links(type_id: int, **more: Any) -> dict[str, Any]:
        return {
            "project": project,
            "type": {"href": f"/api/v3/types/{type_id}"},
            **more,
        }

    def wp(wp_id: int) -> dict[str, str]:
        return {"href": f"/api/v3/work_packages/{wp_id}"}

    def by_ids(ids: list[int]) -> str:
        # As rescheduling.fetch and deletion read them (get_work_packages).
        filters = encode(rescheduling.by_ids(ids)) or ""
        return (
            f"/work_packages?filters={quote(filters)}&pageSize={rescheduling.PAGE_SIZE}"
        )

    def lock(wp_id: int) -> int:
        return int(instance.call("GET", f"/work_packages/{wp_id}")[1]["lockVersion"])

    def create(body: dict[str, Any], name: str | None = None) -> dict[str, Any]:
        status, created = instance.call("POST", "/work_packages", body)
        if name:
            save(name, status, created)
        assert status == 201, created
        return created

    def patch(wp_id: int, body: dict[str, Any], name: str) -> dict[str, Any]:
        status, updated = instance.call("PATCH", f"/work_packages/{wp_id}", body)
        save(name, status, updated)
        assert status == 200, updated
        return updated

    # create_work_package: a milestone given two dates keeps one (#174) ...
    milestone = create(
        {
            "subject": "Contract milestone",
            "startDate": "2027-03-01",
            "dueDate": "2027-03-05",
            "_links": links(milestone_type),
        },
        "work_package_milestone_created",
    )
    parent = create(
        {
            "subject": "Contract parent",
            "startDate": "2027-01-11",
            "dueDate": "2027-01-22",
            "_links": links(task),
        }
    )
    # ... and a child created without dates gets its parent's.
    child = create(
        {"subject": "Contract child", "_links": links(task, parent=wp(parent["id"]))},
        "work_package_child_created",
    )
    successor = create(
        {
            "subject": "Contract successor",
            "startDate": "2027-01-25",
            "dueDate": "2027-01-29",
            "_links": links(task),
        }
    )
    status, relation = instance.call(
        "POST",
        f"/work_packages/{successor['id']}/relations",
        {"type": "follows", "_links": {"to": wp(child["id"])}},
    )
    assert status == 201, relation

    ids = [parent["id"], child["id"], successor["id"], milestone["id"]]
    save("work_packages_by_id", *instance.call("GET", by_ids(ids)))

    # update_work_package: assignee and version links.
    current = instance.call("GET", f"/work_packages/{child['id']}")[1]
    patch(
        child["id"],
        {
            "lockVersion": current["lockVersion"],
            "_links": {
                "assignee": {"href": f"/api/v3/users/{member['id']}"},
                **version_links(current, version),
            },
        },
        "work_package_updated_links",
    )
    # Moving the predecessor: the successor (and an automatic parent) move
    # by the time the answer arrives.
    patch(
        child["id"],
        {
            "lockVersion": lock(child["id"]),
            "startDate": "2027-02-01",
            "dueDate": "2027-02-12",
        },
        "work_package_updated_dates",
    )
    save("work_packages_by_id_after_update", *instance.call("GET", by_ids(ids)))
    # schedule_manually=false on a work package with no predecessor or
    # child: OpenProject answers 200 and keeps it manual.
    patch(
        milestone["id"],
        {"lockVersion": lock(milestone["id"]), "scheduleManually": False},
        "work_package_schedule_mode_kept",
    )

    # get_work_package_allowed_values: the edit form with a status change,
    # a type change and an invalid change, and the create form. The status
    # change goes to one the workflow allows from the child's status, read
    # from its own form: another open status may not be (status_transition_invalid).
    plain = instance.request(
        "POST", f"/work_packages/{child['id']}/form", {"lockVersion": lock(child["id"])}
    )["_embedded"]
    current_status = plain["payload"]["_links"]["status"]["href"]
    allowed_statuses = plain["schema"]["status"]["_links"]["allowedValues"]
    target = next(
        (s["href"] for s in allowed_statuses if s["href"] != current_status), None
    )
    if target is None:
        raise RuntimeError(f"the child can't leave status {current_status}")
    status, form = instance.call(
        "POST",
        f"/work_packages/{child['id']}/form",
        {
            "lockVersion": lock(child["id"]),
            "_links": {"status": {"href": target}},
        },
    )
    save("work_package_form_status_change", status, form)
    assert status == 200, form
    assert not (form.get("_embedded") or {}).get("validationErrors"), form
    save(
        "work_package_form_type_change",
        *instance.call(
            "POST",
            f"/work_packages/{child['id']}/form",
            {
                "lockVersion": lock(child["id"]),
                "_links": {"type": {"href": f"/api/v3/types/{milestone_type}"}},
            },
        ),
    )
    # A blank subject, for validationErrors.
    save(
        "work_package_form_invalid",
        *instance.call(
            "POST",
            f"/work_packages/{child['id']}/form",
            {"lockVersion": lock(child["id"]), "subject": ""},
        ),
    )
    new = {"_links": {"type": {"href": f"/api/v3/types/{task}"}}}
    save(
        "work_package_create_form",
        *instance.call("POST", f"/projects/{project_id}/work_packages/form", new),
    )
    if scope == "workspaces":
        save(
            "work_package_create_form_workspace",
            *instance.call("POST", f"/workspaces/{project_id}/work_packages/form", new),
        )
    # The collections the edit form links instead of embedding, fetched as
    # the tool fetches them.
    schema = form["_embedded"]["schema"]
    for field, name in (
        ("assignee", "allowed_assignees"),
        ("project", "allowed_projects"),
        ("parent", "allowed_parents"),
    ):
        href = schema[field]["_links"]["allowedValues"]["href"]
        separator = "&" if "?" in href else "?"
        save(
            name,
            *instance.call(
                "GET", f"{api_path(href)}{separator}pageSize={ALLOWED_VALUES_LIMIT}"
            ),
        )
    # The form of a work package with a version (the reads' parent): on
    # 17.9+ a list of links (targetVersions).
    save(
        "work_package_form_with_version",
        *instance.call(
            "POST",
            f"/work_packages/{reads['parent']}/form",
            {"lockVersion": lock(reads["parent"])},
        ),
    )

    # delete_work_package: the parent goes, with its child; the successor
    # loses its predecessor.
    save(
        "work_package_deleted",
        *instance.call("DELETE", f"/work_packages/{parent['id']}"),
    )
    # rescheduling.fetch reads deleted IDs (400 on 17.9: "Id filter has
    # invalid values", which fetch falls back from).
    save(
        "work_packages_by_deleted_id",
        *instance.call("GET", by_ids([parent["id"], child["id"]])),
    )
    save(
        "work_package_lost_predecessor",
        *instance.call("GET", f"/work_packages/{successor['id']}"),
    )


def record_sprints(instance, save, project_id: int, links: dict, scope: str) -> None:
    """Sprints as list_sprints and get_sprint receive them, and the work
    packages of a sprint and of the backlog as list_sprint_work_packages and
    list_backlog_work_packages ask for them (#277). OpenProject 17.3+. The API
    can't create sprints or put work in one, so that is done in the container
    (one rails runner), which also enables the backlogs module of the project."""
    version = compat.parse_version(instance.core_version)
    if version is None or version < compat.FEATURES["sprints"][0]:
        print("  sprints: none before OpenProject 17.3", flush=True)
        return
    status, in_sprint = instance.call(
        "POST", "/work_packages", {"subject": "Contract sprint item", "_links": links}
    )
    assert status == 201, in_sprint
    status, in_backlog = instance.call(
        "POST", "/work_packages", {"subject": "Contract backlog item", "_links": links}
    )
    assert status == 201, in_backlog
    ruby = (
        f"p = Project.find({int(project_id)}); "
        'p.enabled_module_names = p.enabled_module_names | ["backlogs"]; '
        'planned = Sprint.create!(project: p, name: "Contract sprint (planned)"); '
        'active = Sprint.create!(project: p, name: "Contract sprint", '
        'status: "active", '
        "start_date: Date.new(2026, 2, 2), finish_date: Date.new(2026, 2, 13)); "
        f"WorkPackage.where(id: {int(in_sprint['id'])})"
        ".update_all(sprint_id: active.id); "
        'puts "SPRINTS=#{planned.id},#{active.id}"'
    )
    result = oc.rails_runner(instance.container, ruby)
    found = re.search(r"SPRINTS=(\d+),(\d+)", result.stdout)
    if not found:
        raise RuntimeError(
            f"sprints not created: {result.stdout[-300:]} {result.stderr[-300:]}"
        )
    planned_id, active_id = int(found[1]), int(found[2])

    save("sprint", *instance.call("GET", f"/sprints/{active_id}"))
    save("sprint_planned", *instance.call("GET", f"/sprints/{planned_id}"))
    # list_sprints with project_id: OpenProject's offset is a page number.
    save(
        "sprints_collection",
        *instance.call("GET", f"/projects/{project_id}/sprints?offset=1&pageSize=25"),
    )
    # list_sprints without project_id, as it reads all sprints for a filter.
    save(
        "sprints_all_collection",
        *instance.call("GET", "/sprints?offset=1&pageSize=100"),
    )
    for name, filters in (
        (
            "sprint_work_packages_collection",
            sprint_queries.sprint_work_package_filters(active_id, active_only=False),
        ),
        ("backlog_work_packages_collection", sprint_queries.backlog_filters(True)),
    ):
        save(
            name,
            *instance.call(
                "GET",
                f"/{scope}/{project_id}/work_packages?pageSize=50"
                f"&filters={quote(encode(filters) or '')}",
            ),
        )


def record_relations(instance, save, links: dict) -> None:
    """Relations as the relation tools receive them (#277): a follows with a
    lag and a description, a precedes without a lag (stored reversed, lag
    null), a relates (no lag), one read, one updated (lag 0, description
    cleared) and the list of a work package's relations; and the 422 of a
    second relation between the same two work packages (#238)."""

    def work_package(subject: str) -> int:
        status, wp = instance.call(
            "POST", "/work_packages", {"subject": subject, "_links": links}
        )
        assert status == 201, (status, wp)
        return int(wp["id"])

    pred, succ, other = (
        work_package(f"Contract relation {name}")
        for name in ("predecessor", "successor", "other")
    )

    def relate(from_id: int, to_id: int, **fields: Any):
        return instance.call(
            "POST",
            f"/work_packages/{from_id}/relations",
            {**fields, "_links": {"to": {"href": f"/api/v3/work_packages/{to_id}"}}},
        )

    status, follows = relate(
        succ, pred, type="follows", lag=2, description="Contract relation"
    )
    save("relation_created", status, follows)
    assert status == 201, follows
    save("relation_created_precedes", *relate(other, succ, type="precedes"))
    save("relation_created_relates", *relate(pred, other, type="relates"))
    save("relation", *instance.call("GET", f"/relations/{follows['id']}"))
    save(
        "relation_updated",
        *instance.call(
            "PATCH", f"/relations/{follows['id']}", {"lag": 0, "description": ""}
        ),
    )
    # As list_work_package_relations asks for it (the client's first page).
    filters = encode(relation_queries.involving(pred)) or ""
    save(
        "relations_collection",
        *instance.call(
            "GET", f"/relations?filters={quote(filters)}&offset=1&pageSize=100"
        ),
    )
    save("error_422_relation_exists", *relate(pred, succ, type="relates"))
    record_relation_candidates(instance, save, work_package, pred)


def record_relation_candidates(instance, save, work_package, pred: int) -> None:
    """list_relation_candidates (#241): the work packages a "follows" from
    the predecessor may point to, matched by their subjects, as the tool asks
    for them (its first page): the successor follows it and the other one
    relates to it, so the one unrelated work package is left; and the 400 of
    a blank query, which the tool refuses before asking."""
    work_package("Contract relation candidate")

    def candidates(**params: Any):
        query = "&".join(f"{key}={quote(str(value))}" for key, value in params.items())
        return instance.call(
            "GET", f"/work_packages/{pred}/available_relation_candidates?{query}"
        )

    save(
        "relation_candidates",
        *candidates(type="follows", query="Contract relation", offset=1, pageSize=20),
    )
    save(
        "error_400_relation_candidates_blank_query",
        *candidates(type="follows", query=" "),
    )


def _project_body(name: str, parent_id: int | None = None, **fields: Any) -> dict:
    body: dict[str, Any] = {"name": name, "identifier": name, "public": False}
    body.update(fields)
    if parent_id is not None:
        body["_links"] = {"parent": {"href": f"/api/v3/projects/{parent_id}"}}
    return body


def record_projects(instance, save, pid: int, member: dict) -> None:
    """Projects as the project tools receive them (#277): a subproject
    created, read, updated, listed and deleted; a parent the member can't
    see; a project with a status and its explanation (#484); on 17+ a
    portfolio, a program in it and a project in the program (#270, two
    rails runner calls)."""

    def create(body: dict[str, Any], name: str | None = None) -> dict[str, Any]:
        status, project = instance.call("POST", "/projects", body)
        if name:
            save(name, status, project)
        assert status == 201, project
        return project

    tag = secrets.token_hex(4)
    sub = create(
        _project_body(
            f"contract-sub-{tag}",
            pid,
            description={"raw": "Contract **project**\n\nSecond paragraph"},
        ),
        "project_created",
    )
    save("project_subproject", *instance.call("GET", f"/projects/{sub['id']}"))
    save(
        "project_updated",
        *instance.call(
            "PATCH",
            f"/projects/{sub['id']}",
            {"name": f"contract-sub-{tag} (edited)", "public": True},
        ),
    )
    filters = encode(project_queries.list_filters(True, None, pid)) or ""
    save(
        "projects_collection_subprojects",
        *instance.call("GET", f"/projects?pageSize=5&filters={quote(filters)}"),
    )

    # A parent the caller can't see: the member is a member of a subproject
    # only, whose parent is private.
    hidden = create(_project_body(f"contract-hidden-{tag}"))
    visible = create(_project_body(f"contract-visible-{tag}", hidden["id"]))
    role = seeded_role(
        instance, user_queries.project_role_filters(), "Member", or_first=True
    )
    membership(instance, member, visible["id"], role)
    caller = as_user(instance, member)
    save(
        "project_undisclosed_parent",
        *caller.call("GET", f"/projects/{visible['id']}"),
    )
    save(
        "projects_collection_as_member",
        *caller.call("GET", "/projects?pageSize=5"),
    )

    # Deleting answers 204 before the background job finishes. Wait for it:
    # a deletion still running can archive the next project in the nested
    # set (openproject_container.OpenProjectInstance.wait_until_deleted).
    doomed = create(_project_body(f"contract-doomed-{tag}"))
    save("project_deleted", *instance.call("DELETE", f"/projects/{doomed['id']}"))
    instance.wait_until_deleted(doomed["id"], timeout=300)

    # A project with a status and its explanation, as the UI sets them
    # (#484): get_project and list_projects publish both. A top-level
    # project of its own, so that no other recording changes.
    flagged = create(_project_body(f"contract-status-{tag}"))
    status, patched = instance.call(
        "PATCH",
        f"/projects/{flagged['id']}",
        {
            "statusExplanation": {
                "raw": "Supplier **late**: boards ship in week 12.\n\nSecond paragraph"
            },
            "_links": {"status": {"href": "/api/v3/project_statuses/at_risk"}},
        },
    )
    assert status == 200, patched
    save("project_with_status", *instance.call("GET", f"/projects/{flagged['id']}"))

    if major(instance) >= 17:
        ws = secrets.token_hex(4)  # its own tag: the list holds exactly these three
        portfolio = create(_project_body(f"contract-portfolio-{ws}"))
        instance.make_workspace(portfolio["id"], "portfolio")
        program = create(_project_body(f"contract-program-{ws}", portfolio["id"]))
        instance.make_workspace(program["id"], "program")
        inner = create(
            _project_body(f"contract-in-program-{ws}", program["id"]),
            "project_created_in_program",
        )
        save("project_program", *instance.call("GET", f"/projects/{program['id']}"))
        save("project_in_program", *instance.call("GET", f"/projects/{inner['id']}"))
        filters = encode(project_queries.list_filters(True, ws, None)) or ""
        save(
            "projects_collection_workspaces",
            *instance.call("GET", f"/projects?pageSize=5&filters={quote(filters)}"),
        )


def record_attachments(instance, save, wp_id: int, attachment_id: int) -> None:
    """Attachments as get_attachment, list_attachments and upload_attachment
    (with a description) receive them (#277)."""
    save(
        "attachment_uploaded_described",
        *upload_attachment(
            instance,
            wp_id,
            "contract-notes.md",
            b"# Contract notes\n",
            description=ATTACHMENT_DESCRIPTION,
            content_type="text/markdown",
        ),
    )
    save("attachment", *instance.call("GET", f"/attachments/{attachment_id}"))
    save(
        "attachments_collection",
        *instance.call("GET", f"/work_packages/{wp_id}/attachments"),
    )


def record_activities(instance, save, wp_id: int) -> None:
    """add_work_package_comment's answer and list_work_package_activities'
    input (#277). By now the work package was created, edited and given
    attachments, so its activities hold changes and comments."""
    save(
        "activity_comment_created",
        *instance.call(
            "POST",
            f"/work_packages/{wp_id}/activities",
            {"comment": {"format": "markdown", "raw": "Contract **comment**"}},
        ),
    )
    # OpenProject 15 and 16.0 ignore "internal" and post a comment everyone
    # sees (201, no "internal" key); 16.1+ refuse it without an Enterprise
    # token (422).
    save(
        "activity_comment_internal",
        *instance.call(
            "POST",
            f"/work_packages/{wp_id}/activities",
            {
                "comment": {"format": "markdown", "raw": "Contract internal comment"},
                "internal": True,
            },
        ),
    )
    save(
        "work_package_activities",
        *instance.call("GET", f"/work_packages/{wp_id}/activities"),
    )


def record_time_entries(instance, save, project_id: int, wp_id: int) -> None:
    """Time entries as list_time_entry_activities, create_time_entry,
    update_time_entry, list_time_entries and delete_time_entry receive them
    (#277)."""
    wp = {"workPackage": {"href": f"/api/v3/work_packages/{wp_id}"}}
    # list_time_entry_activities: the form's allowed activities, in each
    # scope the gateway sends (work package, project, none).
    status, form = instance.call("POST", "/time_entries/form", {"_links": wp})
    save("time_entry_form_work_package", status, form)
    save(
        "time_entry_form_project",
        *instance.call(
            "POST",
            "/time_entries/form",
            {"_links": {"project": {"href": f"/api/v3/projects/{project_id}"}}},
        ),
    )
    save("time_entry_form_unscoped", *instance.call("POST", "/time_entries/form", {}))
    schema = (form.get("_embedded") or {}).get("schema") or {}
    allowed = ((schema.get("activity") or {}).get("_embedded") or {}).get(
        "allowedValues"
    ) or []

    # create_time_entry: as the gateway sends it (an activity when the
    # project has one; it is optional on 15-18).
    links: dict[str, Any] = dict(wp)
    if allowed:
        links["activity"] = {
            "href": f"/api/v3/time_entries/activities/{allowed[0]['id']}"
        }
    status, entry = instance.call(
        "POST",
        "/time_entries",
        {
            "hours": "PT1H30M",
            "spentOn": "2026-11-03",
            "comment": {"raw": "Contract *fixture*"},
            "_links": links,
        },
    )
    save("time_entry_created", status, entry)
    assert status == 201, entry

    # update_time_entry: hours and comment.
    save(
        "time_entry_updated",
        *instance.call(
            "PATCH",
            f"/time_entries/{entry['id']}",
            {"hours": "PT2H", "comment": {"raw": "Contract fixture (edited)"}},
        ),
    )

    # An entry whose timer runs: hours is null (saved whatever the status;
    # it may be refused for the admin's user).
    save(
        "time_entry_ongoing",
        *instance.call(
            "POST",
            "/time_entries",
            {"ongoing": True, "spentOn": "2026-11-03", "_links": dict(links)},
        ),
    )

    # list_time_entries(work_package_id=...): the work-package filter differs
    # (entity_* on 16+, work_package on 15). Both variants are saved,
    # whatever the status, fetched as _get_all_pages fetches them.
    for variant in ("entity", "work_package"):
        filters = json.dumps(compat._time_entry_wp_filters(variant, [wp_id]))
        save(
            f"time_entries_by_{variant}",
            *instance.call(
                "GET",
                f"/time_entries?filters={quote(filters)}&offset=1&pageSize=100",
            ),
        )

    record_project_time(instance, save, project_id, links.get("activity"))

    # delete_time_entry: 204, no body.
    save(
        "time_entry_deleted",
        *instance.call("DELETE", f"/time_entries/{entry['id']}"),
    )


# A meeting in a project, with the meetings module on (16+ log time on one).
# Saved without validations: its start date and hour are form attributes
# that differ between versions, and the fixture needs only the record.
RUBY_MEETING = """
project = Project.find(%d)
project.enabled_module_names = project.enabled_module_names | ['meetings']
project.save!
admin = User.find_by(login: 'admin')
meeting = Meeting.new(project: project, author: admin, title: 'Contract meeting',
                      start_time: Time.current.beginning_of_hour + 1.day, duration: 1.0)
meeting.save!(validate: false)
puts 'JSON=' + {id: meeting.id}.to_json
"""

# Time logged on a meeting the way the web interface logs it, for a server
# whose API refuses a meeting as the entity.
RUBY_MEETING_TIME = """
meeting = Meeting.find(%d)
admin = User.find_by(login: 'admin')
entry = TimeEntry.new(project: meeting.project, entity: meeting, user: admin,
                      logged_by: admin, hours: 0.5, spent_on: Date.new(2026, 11, 5),
                      comments: 'Contract meeting time', activity_id: %s)
entry.save!(validate: false)
puts 'JSON=' + {id: entry.id}.to_json
"""


def record_project_time(
    instance, save, project_id: int, activity: dict[str, Any] | None
) -> None:
    """list_time_entries(project_id=...) (#258): time logged in the project
    in each way OpenProject allows besides a work package (on the project
    alone, the only way on 15; on a meeting, 16+) and on a work package of a
    subproject, then the project's time entries under each filter name the
    API may take, saved whatever the status."""
    extra = {"activity": activity} if activity else {}
    tag = secrets.token_hex(4)
    status, sub = instance.call(
        "POST", "/projects", _project_body(f"contract-time-{tag}", project_id)
    )
    assert status == 201, sub
    status, sub_wp = instance.call(
        "POST",
        "/work_packages",
        {
            "subject": "Contract subproject time",
            "_links": {
                "project": {"href": f"/api/v3/projects/{sub['id']}"},
                "type": {"href": f"/api/v3/types/{instance.type_id(sub['id'])}"},
            },
        },
    )
    assert status == 201, sub_wp
    save(
        "time_entry_in_subproject",
        *instance.call(
            "POST",
            "/time_entries",
            {
                "hours": "PT3H",
                "spentOn": "2026-11-04",
                "comment": {"raw": "Contract subproject time"},
                "_links": {
                    "workPackage": {"href": f"/api/v3/work_packages/{sub_wp['id']}"},
                    **extra,
                },
            },
        ),
    )
    save(
        "time_entry_on_project",
        *instance.call(
            "POST",
            "/time_entries",
            {
                "hours": "PT45M",
                "spentOn": "2026-11-05",
                "comment": {"raw": "Contract project time"},
                "_links": {
                    "project": {"href": f"/api/v3/projects/{project_id}"},
                    **extra,
                },
            },
        ),
    )
    # A failure here is raised after the lists are saved.
    failed: Exception | None = None
    if major(instance) >= 16:
        try:
            meeting = rails_json(instance, RUBY_MEETING % int(project_id))["id"]
            status, on_meeting = instance.call(
                "POST",
                "/time_entries",
                {
                    "hours": "PT30M",
                    "spentOn": "2026-11-05",
                    "comment": {"raw": "Contract meeting time"},
                    "_links": {
                        "entity": {"href": f"/api/v3/meetings/{meeting}"},
                        **extra,
                    },
                },
            )
            save("time_entry_on_meeting", status, on_meeting)
            if status != 201:
                activity_id = (
                    int(activity["href"].rsplit("/", 1)[1]) if activity else "nil"
                )
                rails_json(instance, RUBY_MEETING_TIME % (meeting, activity_id))
        except Exception as exc:
            traceback.print_exc()
            failed = exc

    for name in ("project", "project_id"):
        filters = json.dumps([{name: {"operator": "=", "values": [str(project_id)]}}])
        save(
            f"time_entries_by_{name}",
            *instance.call(
                "GET",
                f"/time_entries?filters={quote(filters)}&offset=1&pageSize=100",
            ),
        )
    # The subproject's own list, for comparison.
    filters = json.dumps([{"project": {"operator": "=", "values": [str(sub["id"])]}}])
    save(
        "time_entries_by_subproject",
        *instance.call(
            "GET", f"/time_entries?filters={quote(filters)}&offset=1&pageSize=100"
        ),
    )
    if failed is not None:
        raise failed


# --- #571: 2.1.0's areas (versions, categories, project copy, wiki pages) --
#
# Categories, wiki pages and work package custom fields can't be created
# through the API on 15-18, so one rails runner per recorder creates them.


def record_2_1_areas(areas: Areas, instance, save, pid: int, links: dict, scope: str):
    """The responses #58, #57, #568, #61 and #539 build on (#571)."""
    areas.run("version lifecycle", record_version_lifecycle, instance, save, pid, links)
    areas.run("categories", record_categories, instance, save, pid, links, scope)
    areas.run("project copy", record_project_copy, instance, save, pid)
    areas.run("wiki pages", record_wiki_pages, instance, save, pid)


def rails_json(instance, ruby: str) -> dict[str, Any]:
    """Run Ruby in the container; it prints one ``JSON=`` line, returned parsed."""
    result = oc.rails_runner(instance.container, ruby)
    match = re.search(r"^JSON=(.*)$", result.stdout, re.M)
    if not match:
        raise RuntimeError(
            f"rails runner: {result.stdout[-500:]} {result.stderr[-500:]}"
        )
    return json.loads(match.group(1))


# Makes a work package custom field available to one project's work packages
# of one type. 15-17 activate it per project (custom_fields_projects); 15-16
# add it to the type, 17 to the type's variant (a has_and_belongs_to_many).
# 18 has no per-project activation: its type_variants goes through the form
# configurations and is read-only, and a project's type uses a variant whose
# form configuration lists its fields, so the project gets its own variant,
# copied from the type's default one, with the field added.
RUBY_ENABLE_CUSTOM_FIELD = """
def enable_custom_field(project, cf, type)
  admin = User.find_by(login: 'admin')
  if cf.respond_to?(:types)
    cf.types << type unless cf.types.include?(type)
    cf.projects << project unless cf.projects.include?(project)
    cf.save!
  elsif cf.class.reflect_on_association(:type_variants)&.macro == :has_and_belongs_to_many
    variant = ProjectType.find_by(project: project, type: type)&.variant || type.default_variant
    cf.type_variants << variant unless cf.type_variants.include?(variant)
    cf.projects << project unless cf.projects.include?(project)
    cf.save!
  else
    link = ProjectType.find_by(project: project, type: type)
    variant = link&.variant
    if variant.nil? || variant.is_default_variant?
      base = type.default_variant
      label = "Contract #{project.identifier}"
      form = FormConfigurations::CreateService.new(user: admin)
        .call(name: FormConfiguration.available_name(label), copy_from_id: base.form_configuration_id).result
      flow = Workflows::CreateService.new(user: admin)
        .call(name: Workflow.available_name(label), copy_from_id: base.workflow_id).result
      variant = WorkPackageTypes::CreateVariantService.new(user: admin, type: type)
        .call(variant_name: label, project_id: project.id, form_configuration_id: form.id, workflow_id: flow.id).result
      link ||= ProjectType.new(project: project, type: type)
      link.variant = variant
      link.save!
    end
    form = variant.form_configuration
    form.custom_field_ids = form.custom_field_ids + [cf.id]
    form.save!
  end
end
"""


def record_version_lifecycle(instance, save, pid: int, links: dict) -> None:
    """get_version, update_version and delete_version (#58): a version read,
    its edit form, renamed with every field set, its fields cleared, refused
    for deletion while a work package uses it, and an unused one deleted."""
    defining = {"definingProject": {"href": f"/api/v3/projects/{pid}"}}
    status, version = instance.call(
        "POST", "/versions", {"name": "Contract round", "_links": defining}
    )
    assert status == 201, version
    vid = version["id"]
    save("version", *instance.call("GET", f"/versions/{vid}"))
    save(
        "version_form",
        *instance.call("POST", f"/versions/{vid}/form", {"name": "Contract round 2"}),
    )
    save(
        "version_updated",
        *instance.call(
            "PATCH",
            f"/versions/{vid}",
            {
                "name": "Contract round 2",
                "description": {"raw": "Contract **round**"},
                "startDate": "2026-01-05",
                "endDate": "2026-02-27",
                "status": "locked",
                "sharing": "descendants",
            },
        ),
    )
    save(
        "version_updated_cleared",
        *instance.call(
            "PATCH",
            f"/versions/{vid}",
            {
                "description": {"raw": ""},
                "startDate": None,
                "endDate": None,
                "status": "open",
                "sharing": "none",
            },
        ),
    )
    status, sample = instance.call(
        "POST", "/work_packages", {"subject": "Contract in round", "_links": links}
    )
    assert status == 201, sample
    status, planned = instance.call(
        "PATCH",
        f"/work_packages/{sample['id']}",
        {
            "lockVersion": sample["lockVersion"],
            "_links": version_links(sample, version),
        },
    )
    assert status == 200, planned
    save("error_422_version_in_use", *instance.call("DELETE", f"/versions/{vid}"))
    status, spare = instance.call(
        "POST", "/versions", {"name": "Contract spare", "_links": defining}
    )
    assert status == 201, spare
    save("version_deleted", *instance.call("DELETE", f"/versions/{spare['id']}"))


def record_categories(instance, save, pid: int, links: dict, scope: str) -> None:
    """list_categories and a work package's category (#57); what a move does
    with the category and with a custom field the target lacks (#568).

    Another project gets a category of the same name as one of the scratch
    project's, and none like the other: a move relinks the first and empties
    the second. A custom field is available in the scratch project only."""
    target = instance.create_scratch_project(prefix="contract-target")
    type_id = int(links["type"]["href"].rsplit("/", 1)[1])
    seeded = rails_json(
        instance,
        RUBY_ENABLE_CUSTOM_FIELD
        + f"""
source = Project.find({int(pid)}); target = Project.find({int(target["id"])})
kept = Category.create!(project: source, name: 'Contract assembly')
dropped = Category.create!(project: source, name: 'Contract spare part')
Category.create!(project: target, name: 'Contract assembly')
cf = WorkPackageCustomField.create!(name: 'Contract text {secrets.token_hex(3)}', field_format: 'string', is_for_all: false)
enable_custom_field(source, cf, Type.find({type_id}))
puts 'JSON=' + {{kept: kept.id, dropped: dropped.id, cf: cf.id}}.to_json
""",
    )
    save("categories_collection", *instance.call("GET", f"/{scope}/{pid}/categories"))
    save("category", *instance.call("GET", f"/categories/{seeded['kept']}"))

    def create(category: int, **fields: Any) -> dict[str, Any]:
        body = {
            "subject": "Contract categorised",
            "_links": {**links, "category": {"href": f"/api/v3/categories/{category}"}},
            **fields,
        }
        status, work_package = instance.call("POST", "/work_packages", body)
        assert status == 201, work_package
        return work_package

    def move(work_package: dict[str, Any]):
        return instance.call(
            "PATCH",
            f"/work_packages/{work_package['id']}",
            {
                "lockVersion": work_package["lockVersion"],
                "_links": {"project": {"href": f"/api/v3/projects/{target['id']}"}},
            },
        )

    kept = create(seeded["kept"])
    save("work_package_with_category", 201, kept)
    filters = json.dumps(
        [{"category": {"operator": "=", "values": [str(seeded["kept"])]}}]
    )
    save(
        "work_packages_by_category",
        *instance.call(
            "GET", f"/{scope}/{pid}/work_packages?pageSize=5&filters={quote(filters)}"
        ),
    )
    custom_field = f"customField{seeded['cf']}"
    dropped = create(seeded["dropped"], **{custom_field: "Contract value"})
    save("work_package_with_custom_field", 201, dropped)
    save("work_package_moved_category", *move(kept))
    save("work_package_moved_dropping", *move(dropped))


def _send_no_redirect(
    instance, method: str, path: str, body: dict[str, Any] | None = None
):
    """(status, Location, body text) of an API call, without following a
    redirect: the copy answers 303 to its job status."""

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args: Any, **kwargs: Any) -> None:
            return None

    req = urllib.request.Request(
        f"{instance.url}/api/v3{path}",
        data=None if body is None else json.dumps(body).encode(),
        method=method,
    )
    token = base64.b64encode(f"apikey:{instance.api_key}".encode()).decode()
    req.add_header("Authorization", f"Basic {token}")
    req.add_header("Content-Type", "application/json")
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(req, timeout=60) as resp:
            return resp.status, resp.headers.get("Location"), resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get("Location"), exc.read().decode()


def _poll_job(instance, path: str, timeout: float = 120.0) -> tuple[Any, ...]:
    """The first and the last answer of a job status, polled until it ends."""
    first = last = instance.call("GET", path)
    deadline = time.monotonic() + timeout
    while (
        last[0] == 200
        and last[1].get("status") in ("in_queue", "in_process")
        and time.monotonic() < deadline
    ):
        time.sleep(0.3)
        last = instance.call("GET", path)
    return first, last


def record_project_copy(instance, save, pid: int) -> None:
    """copy_project (#61): the copy form with its _meta options, the 303 to
    the job status, the job while it runs and once it ends, the copy, and the
    refusals: an identifier taken (422) and an unknown job (404).

    The scratch project holds work packages, versions and, after the
    categories area, categories, so the form counts something in each."""
    tag = secrets.token_hex(4)
    parent = instance.create_scratch_project(prefix="contract-copy-parent")
    body = {
        "name": f"contract-copy-{tag}",
        "identifier": f"contract-copy-{tag}",
        "_links": {"parent": {"href": f"/api/v3/projects/{parent['id']}"}},
        "_meta": {"copyMembers": False, "sendNotifications": False},
    }
    save(
        "project_copy_form", *instance.call("POST", f"/projects/{pid}/copy/form", body)
    )
    status, location, text = _send_no_redirect(
        instance, "POST", f"/projects/{pid}/copy", body
    )
    save("project_copy_started", status, {"location": location, "body": text})
    assert status == 303 and location, (status, text)
    first, last = _poll_job(instance, api_path(location))
    save("job_status_first", *first)
    save("job_status_ended", *last)
    project = ((last[1].get("payload") or {}).get("_links") or {}).get("project")
    if project:
        save("project_copied", *instance.call("GET", api_path(project["href"])))
    status, _, text = _send_no_redirect(
        instance, "POST", f"/projects/{pid}/copy", {**body, "name": "Duplicate"}
    )
    save("error_422_copy_identifier_taken", status, json.loads(text))
    save(
        "error_404_job_status",
        *instance.call("GET", "/job_statuses/00000000-0000-0000-0000-000000000000"),
    )


def record_wiki_pages(instance, save, pid: int) -> None:
    """get_wiki_page and upload_attachment(wiki_page_id=...) (#539): a wiki
    page (made in the container: the API can't), a file attached to it, the
    attachment read back, and the page's attachments."""
    page = rails_json(
        instance,
        f"""
project = Project.find({int(pid)})
project.enabled_module_names = (project.enabled_module_names + ['wiki']).uniq
project.save!
wiki = project.reload.wiki || Wiki.create!(project: project, start_page: 'Wiki')
page = WikiPage.create!(wiki: wiki, title: 'Contract report', text: 'Contract **report**', author: User.find_by(login: 'admin'))
puts 'JSON=' + {{id: page.id}}.to_json
""",
    )
    save("wiki_page", *instance.call("GET", f"/wiki_pages/{page['id']}"))
    status, attachment = upload_attachment(
        instance,
        page["id"],
        "contract-report.md",
        b"# Contract report\n",
        description=ATTACHMENT_DESCRIPTION,
        content_type="text/markdown",
        container="wiki_pages",
    )
    save("wiki_page_attachment_uploaded", status, attachment)
    assert status == 201, attachment
    save(
        "wiki_page_attachment",
        *instance.call("GET", f"/attachments/{attachment['id']}"),
    )
    save(
        "wiki_page_attachments_collection",
        *instance.call("GET", f"/wiki_pages/{page['id']}/attachments"),
    )


def record_2_2_areas(areas: Areas, instance, save):
    """The responses #540, #63 and #541 build on."""
    areas.run("project storages", record_project_storages, instance, save)
    areas.run("budgets", record_budgets, instance, save)
    areas.run("archiving", record_archiving, instance, save)


def _by_project(project_id: int) -> str:
    return quote(
        json.dumps([{"projectId": {"operator": "=", "values": [str(project_id)]}}])
    )


def record_project_storages(instance, save) -> None:
    """list_project_storages (#540): a project with a storage in each folder
    mode, one without a storage, and one that doesn't exist, whose ID the
    filter refuses (400). The storages are made in the container, since the
    API can't link one to a project, and lead nowhere."""
    project = instance.create_scratch_project(prefix="contract-storages")
    other = instance.create_scratch_project(prefix="contract-storages")
    tag = secrets.token_hex(3)
    made = rails_json(
        instance,
        f"""
project = Project.find({int(project["id"])}); admin = User.find_by(login: 'admin'); User.current = admin
project.enabled_module_names = (project.enabled_module_names + ['storages']).uniq
project.save!
ids = [['Contract drawings', 'manual', '4711'], ['Contract archive', 'inactive', nil], ['Contract reports', 'automatic', nil]].map do |name, mode, folder|
  key = "#{{name.split.last}}-{tag}"
  storage = Storages::NextcloudStorage.create!(name: "#{{name}} {tag}", host: "https://#{{key}}.example.test/", creator: admin)
  link = Storages::ProjectStorage.new(project: project, storage: storage, creator: admin, project_folder_mode: mode, project_folder_id: folder)
  link.save!(validate: false)
  link.id
end
puts 'JSON=' + {{ids: ids}}.to_json
""",
    )
    assert len(made["ids"]) == 3, made

    def storages(project_id: int):
        return instance.call(
            "GET", f"/project_storages?filters={_by_project(project_id)}"
        )

    status, listed = storages(project["id"])
    save("project_storages_collection", status, listed)
    assert listed.get("total") == 3, listed
    save("project_storages_collection_empty", *storages(other["id"]))
    save("error_400_project_storages_unknown_project", *storages(999_999_999))


def record_budgets(instance, save) -> None:
    """A project's budgets, and what the work packages filed under one have
    cost (#63): labour (3 h at 50) and units (2 at 20) on one budget, nothing
    on the other; and the same sums for a member who may not see costs. The
    API only reads budgets, so they are made in the container."""
    project = instance.create_scratch_project(prefix="contract-budgets")
    pid = project["id"]
    member = instance.create_user_with_token()
    role = seeded_role(instance, user_queries.project_role_filters(), "Member")
    instance.request(
        "POST",
        "/memberships",
        {
            "_links": {
                "project": {"href": f"/api/v3/projects/{pid}"},
                "principal": {"href": f"/api/v3/users/{member['id']}"},
                "roles": [{"href": f"/api/v3/roles/{role}"}],
            }
        },
    )
    work = instance.request(
        "POST",
        "/work_packages",
        {
            "subject": "Contract prototype",
            "_links": {
                "project": {"href": f"/api/v3/projects/{pid}"},
                "type": {"href": f"/api/v3/types/{instance.type_id(pid)}"},
            },
        },
    )
    made = rails_json(
        instance,
        f"""
project = Project.find({int(pid)}); admin = User.find_by(login: 'admin'); User.current = admin
user = User.find({int(member["id"])}); wp = WorkPackage.find({int(work["id"])})
project.enabled_module_names = (project.enabled_module_names + ['budgets', 'costs']).uniq
project.save!
used = Budget.create!(project: project, author: admin, subject: 'Contract prototype budget', description: 'x', fixed_date: Date.today)
unused = Budget.create!(project: project, author: admin, subject: 'Contract tooling budget', description: 'x', fixed_date: Date.today)
wp.update_columns(budget_id: used.id)
who = HourlyRate.new.respond_to?(:principal=) ? :principal : :user
HourlyRate.create!(project: project, who => user, valid_from: Date.today - 30, rate: 50)
on = ->(entry) {{ entry.respond_to?(:entity=) ? entry.entity = wp : entry.work_package = wp; entry.save!; entry }}
time = on.(TimeEntry.new(project: project, user: user, logged_by: admin, activity: TimeEntryActivity.first, hours: 3, spent_on: Date.today))
type = CostType.create!(name: 'Contract unit {secrets.token_hex(3)}', unit: 'piece', unit_plural: 'pieces')
CostRate.create!(cost_type: type, valid_from: Date.today - 30, rate: 20)
units = on.(CostEntry.new(project: project, user: user, logged_by: admin, cost_type: type, units: 2, spent_on: Date.today, comments: ''))
puts 'JSON=' + {{used: used.id, unused: unused.id, labor: time.reload.costs.to_s, units: units.reload.costs.to_s}}.to_json
""",
    )
    assert float(made["labor"]) == 150 and float(made["units"]) == 40, made
    save("budgets_collection", *instance.call("GET", f"/projects/{pid}/budgets"))
    save("budget", *instance.call("GET", f"/budgets/{made['used']}"))

    def spent(api, budget: int):
        filters = quote(
            json.dumps(
                [
                    {"status": {"operator": "*", "values": []}},
                    {"budget": {"operator": "=", "values": [str(budget)]}},
                ]
            )
        )
        return api.call(
            "GET",
            f"/projects/{pid}/work_packages?pageSize=1&showSums=true&filters={filters}",
        )

    save("budget_work_packages", *spent(instance, made["used"]))
    save("budget_work_packages_none", *spent(instance, made["unused"]))
    as_member = as_user(instance, member)
    save(
        "budgets_collection_as_member",
        *as_member.call("GET", f"/projects/{pid}/budgets"),
    )
    save("budget_work_packages_as_member", *spent(as_member, made["used"]))
    plain = instance.create_scratch_project(prefix="contract-budgets")
    save(
        "budgets_collection_module_off",
        *instance.call("GET", f"/projects/{plain['id']}/budgets"),
    )


def record_archiving(instance, save) -> None:
    """Archiving a project and restoring it (#541): the subproject goes with
    it and stays archived when the parent is back, a subproject can't come
    back before its parent (422), and a project whose version another
    project's work uses can't be archived (422)."""
    parent = instance.create_scratch_project(prefix="contract-archive")
    child = instance.request(
        "POST", "/projects", _project_body("contract-archive-child", parent["id"])
    )
    path = f"/projects/{parent['id']}"

    def active(value: bool, project_id: int):
        return instance.call("PATCH", f"/projects/{project_id}", {"active": value})

    save("project_archived", *active(False, parent["id"]))
    save("project_archived_read", *instance.call("GET", path))
    save(
        "project_archived_subproject",
        *instance.call("GET", f"/projects/{child['id']}"),
    )
    save("error_422_project_archived_ancestor", *active(True, child["id"]))
    save("project_unarchived", *active(True, parent["id"]))
    save("project_unarchived_subproject", *active(True, child["id"]))
    archived = quote(json.dumps([{"active": {"operator": "=", "values": ["f"]}}]))
    active(False, child["id"])
    save(
        "projects_collection_archived",
        *instance.call("GET", f"/projects?offset=1&pageSize=100&filters={archived}"),
    )
    owner = instance.create_scratch_project(prefix="contract-archive")
    user = instance.create_scratch_project(prefix="contract-archive")
    version = instance.request(
        "POST",
        "/versions",
        {
            "name": "Contract shared",
            "sharing": "system",
            "_links": {"definingProject": {"href": f"/api/v3/projects/{owner['id']}"}},
        },
    )
    work = instance.request(
        "POST",
        "/work_packages",
        {
            "subject": "Contract shared version",
            "_links": {
                "project": {"href": f"/api/v3/projects/{user['id']}"},
                "type": {"href": f"/api/v3/types/{instance.type_id(user['id'])}"},
            },
        },
    )
    status, planned = instance.call(
        "PATCH",
        f"/work_packages/{work['id']}",
        {"lockVersion": work["lockVersion"], "_links": version_links(work, version)},
    )
    assert status == 200, planned
    save("error_422_project_archive_version_in_use", *active(False, owner["id"]))


def record_watchers(instance, save) -> None:
    """A work package's watchers (#53), as the watcher tools receive them: the
    candidates, a page at a time; adding one, also a second time; the list,
    with a watcher and with none; removing one, also one who isn't watching.
    And the refusals: a user who can't see the work package and one who
    doesn't exist, a work package that doesn't exist, and a member whose role
    may not see the watchers."""
    project = instance.create_scratch_project(prefix="contract-watchers")
    pid = project["id"]
    watcher, reader, outsider = (instance.create_user_with_token() for _ in range(3))
    member = seeded_role(instance, user_queries.project_role_filters(), "Member")
    membership(instance, watcher, pid, member)
    made = rails_json(
        instance,
        f"""
role = ProjectRole.create!(name: 'Contract reader {secrets.token_hex(3)}', permissions: [:view_work_packages])
puts 'JSON=' + {{role: role.id}}.to_json
""",
    )
    membership(instance, reader, pid, made["role"])
    work = instance.request(
        "POST",
        "/work_packages",
        {
            "subject": "Contract watched",
            "_links": {
                "project": {"href": f"/api/v3/projects/{pid}"},
                "type": {"href": f"/api/v3/types/{instance.type_id(pid)}"},
            },
        },
    )
    path = f"/work_packages/{work['id']}"

    def add(user_id: int, work_package: str = path):
        # The payload add_work_package_watcher's client method sends.
        return instance.call(
            "POST",
            f"{work_package}/watchers",
            {"user": {"href": f"/api/v3/users/{user_id}"}},
        )

    def remove(user_id: int, work_package: str = path):
        return instance.call("DELETE", f"{work_package}/watchers/{user_id}")

    # Whoever creates a work package may watch it: start from none.
    for user in instance.request("GET", f"{path}/watchers")["_embedded"]["elements"]:
        remove(user["id"])
    save("watchers_collection_empty", *instance.call("GET", f"{path}/watchers"))
    save(
        "available_watchers_collection",
        *instance.call("GET", f"{path}/available_watchers?offset=1&pageSize=20"),
    )
    status, added = add(watcher["id"])
    save("watcher_added", status, added)
    assert status == 201, added
    save("watcher_added_again", *add(watcher["id"]))
    save("watchers_collection", *instance.call("GET", f"{path}/watchers"))

    missing = 99_999_999
    save("error_watcher_outsider", *add(outsider["id"]))
    save("error_watcher_unknown_user", *add(missing))
    save(
        "error_watcher_unknown_work_package",
        *add(watcher["id"], f"/work_packages/{missing}"),
    )
    as_reader = as_user(instance, reader)
    save("error_403_watchers", *as_reader.call("GET", f"{path}/watchers"))
    save(
        "error_403_available_watchers",
        *as_reader.call("GET", f"{path}/available_watchers?offset=1&pageSize=20"),
    )

    save("watcher_removed", *remove(watcher["id"]))
    save("watcher_removed_again", *remove(watcher["id"]))
    save("error_watcher_removed_unknown_user", *remove(missing))

    # An outsider again, for a member's key, which can't see them; and a
    # locked account.
    adder = instance.create_user_with_token()
    made = rails_json(
        instance,
        f"""
role = ProjectRole.create!(name: 'Contract adder {secrets.token_hex(3)}', permissions: %i[view_work_packages add_work_package_watchers])
puts 'JSON=' + {{role: role.id}}.to_json
""",
    )
    membership(instance, adder, pid, made["role"])
    save(
        "error_watcher_outsider_as_member",
        *as_user(instance, adder).call(
            "POST",
            f"{path}/watchers",
            {"user": {"href": f"/api/v3/users/{outsider['id']}"}},
        ),
    )
    status, locked = instance.call("POST", f"/users/{watcher['id']}/lock")
    assert status == 200, locked
    save("error_watcher_locked", *add(watcher["id"]))


# The custom fields record_custom_fields makes: name -> format. Hierarchy and
# weighted item list fields need OpenProject's Enterprise plan.
CUSTOM_FIELD_FORMATS = {
    "Contract serial": "string",
    "Contract remarks": "text",
    "Contract quantity": "int",
    "Contract weight": "float",
    "Contract delivery": "date",
    "Contract approved": "bool",
    "Contract datasheet": "link",
    "Contract finish": "list",
    "Contract options": "list",
    "Contract reviewer": "user",
    "Contract release": "version",
}


def record_custom_fields(instance, save, scope: str) -> None:
    """What list_custom_fields reads (#56): the project's types; the schema of
    a type with a custom field of each format, and of one without any; the
    form for a new work package, which gives the allowed values, and the
    collection it links for a user field. And the refusals: a member who may
    not create work packages, a type and a project that don't exist. The
    schema of a type the project doesn't use is no refusal, which is why the
    tool reads the project's types."""
    project = instance.create_scratch_project(prefix="contract-fields")
    pid, type_id = project["id"], instance.type_id(project["id"])
    seeded = rails_json(
        instance,
        RUBY_ENABLE_CUSTOM_FIELD
        + f"""
project = Project.find({pid})
type = Type.find({type_id})
Version.create!(project: project, name: 'Contract version')
JSON.parse({json.dumps(json.dumps(CUSTOM_FIELD_FORMATS))}).each do |name, format|
  cf = WorkPackageCustomField.new(name: name, field_format: format, is_for_all: false)
  cf.is_required = true if format == 'int'
  cf.multi_value = true if name == 'Contract options'
  %w[Anodised Painted Raw].each {{ |value| cf.custom_options.build(value: value) }} if format == 'list'
  cf.save!
  enable_custom_field(project, cf, type)
end
role = ProjectRole.create!(name: 'Contract viewer', permissions: [:view_work_packages])
puts 'JSON=' + {{role: role.id}}.to_json
""",
    )
    reader = instance.create_user_with_token()
    membership(instance, reader, pid, seeded["role"])

    status, types = instance.call("GET", f"/{scope}/{pid}/types")
    save("custom_fields_types", status, types)
    used = {t["id"] for t in types["_embedded"]["elements"]}
    every = instance.request("GET", "/types")["_embedded"]["elements"]

    def schema(name: str, caller, type_: int) -> Any:
        return save(name, *caller.call("GET", f"/work_packages/schemas/{pid}-{type_}"))

    def form(name: str, caller) -> Any:
        body = {"_links": {"type": {"href": f"/api/v3/types/{type_id}"}}}
        return save(
            name, *caller.call("POST", f"/{scope}/{pid}/work_packages/form", body)
        )

    schema("custom_fields_schema", instance, type_id)
    schema("custom_fields_schema_none", instance, min(used - {type_id}))
    schema(
        "custom_fields_schema_type_not_in_project",
        instance,
        min(t["id"] for t in every if t["id"] not in used),
    )
    schema("error_404_custom_fields_unknown_type", instance, 99_999_999)
    save(
        "error_404_custom_fields_unknown_project",
        *instance.call("GET", f"/{scope}/99999999/types"),
    )
    fields = form("custom_fields_form", instance)["_embedded"]["schema"]
    href = next(
        field["_links"]["allowedValues"]["href"]
        for field in fields.values()
        if isinstance(field, dict) and field.get("name") == "Contract reviewer"
    )
    path = href.split("/api/v3", 1)[1]
    save(
        "custom_fields_users",
        *instance.call("GET", f"{path}&pageSize={ALLOWED_VALUES_LIMIT}"),
    )
    as_reader = as_user(instance, reader)
    schema("custom_fields_schema_as_viewer", as_reader, type_id)
    form("error_403_custom_fields_form", as_reader)
    # On 15-17 a new project takes over the custom fields of its types: the
    # required one would refuse the work packages of the areas after this one.
    rails_json(
        instance,
        "WorkPackageCustomField.where(name: 'Contract quantity')"
        ".update_all(is_required: false); puts 'JSON={}'",
    )


def record_queries(instance, save) -> None:
    """Saved queries (#54), as the saved-query tools receive them: a project's,
    of every sort the tools tell apart (filtered, grouped with sums, in manual
    order, without a view), and their views; running them, a page at a time;
    and as another member: someone's public query, and someone's private one,
    which reads as missing."""
    project = instance.create_scratch_project(prefix="contract-queries")
    pid = project["id"]
    owner, reader = (instance.create_user_with_token() for _ in range(2))
    admin = seeded_role(instance, user_queries.project_role_filters(), "Project admin")
    member = seeded_role(instance, user_queries.project_role_filters(), "Member")
    membership(instance, owner, pid, admin)
    membership(instance, reader, pid, member)
    as_owner = as_user(instance, owner)

    def href(path: str) -> dict[str, str]:
        return {"href": f"/api/v3/{path}"}

    for number, assigned in ((1, True), (2, True), (3, False)):
        links = {
            "project": href(f"projects/{pid}"),
            "type": href(f"types/{instance.type_id(pid)}"),
        }
        if assigned:
            links["assignee"] = href(f"users/{owner['id']}")
        instance.request(
            "POST",
            "/work_packages",
            {
                "subject": f"Contract queried {number}",
                "estimatedTime": f"PT{number}H30M",
                "dueDate": f"2027-01-1{number}",
                "_links": links,
            },
        )
    version = instance.request(
        "POST",
        "/versions",
        {
            "name": "Contract queried version",
            "_links": {"definingProject": href(f"projects/{pid}")},
        },
    )

    def condition(name: str, operator: str, values: list[str], linked: str = ""):
        links: dict[str, Any] = {
            "filter": href(f"queries/filters/{name}"),
            "operator": href(f"queries/operators/{quote(operator, safe='')}"),
        }
        if linked:
            links["values"] = [href(f"{linked}/{value}") for value in values]
            return {"_links": links}
        return {"values": values, "_links": links}

    def query(name: str, view: str | None, *filters: Any, **fields: Any) -> int:
        links = {"project": href(f"projects/{pid}")} | fields.pop("links", {})
        made = as_owner.request(
            "POST",
            "/queries",
            {"name": name, "public": True, "filters": filters, "_links": links}
            | fields,
        )
        if view:
            shown = {"_links": {"query": href(f"queries/{made['id']}")}}
            as_owner.request("POST", f"/views/{view}", shown)
        return made["id"]

    def run(query_id: int, page: int = 1, size: int = 20, api=as_owner):
        # The request run_query's client method sends.
        return api.call("GET", f"/queries/{query_id}?offset={page}&pageSize={size}")

    table = "work_packages_table"
    grouped = query(
        "Contract grouped",
        "gantt",
        condition("status", "o", []),
        condition("dueDate", "<>d", ["2027-01-01", "2027-01-31"]),
        sums=True,
        links={"groupBy": href("queries/group_bys/assignee")},
    )
    by_hand = query(
        "Contract by hand",
        table,
        links={"sortBy": [href("queries/sort_bys/manualSorting-asc")]},
    )
    private = query("Contract same name", table, public=False)
    public = query(
        "Contract same name",
        table,
        condition("assignee", "=", [owner["id"]], "users"),
    )
    query("Contract without a view", None)
    filters = quote(encode(query_services.project_filters(pid)) or "")
    save("queries_collection", *as_owner.call("GET", f"/queries?filters={filters}"))
    save(
        "views_collection",
        *as_owner.call("GET", f"/views?filters={filters}&offset=1&pageSize=100"),
    )
    empty = instance.create_scratch_project(prefix="contract-no-queries")
    none = quote(encode(query_services.project_filters(empty["id"])) or "")
    save("queries_collection_empty", *instance.call("GET", f"/queries?filters={none}"))

    save("query_run_grouped", *run(grouped, 1, 2))
    # The second page asked for: OpenProject answers with all of them.
    status, whole = run(by_hand, 2, 2)
    save("query_run_by_hand", status, whole)
    assert whole["_embedded"]["results"]["count"] == 3, whole
    save("query_run_public", *run(public, api=as_user(instance, reader)))
    save("error_404_query_private", *run(private, api=as_user(instance, reader)))

    # A filter that no longer holds is dropped, and the query finds more.
    doomed = query(
        "Contract deleted version",
        table,
        condition("version", "=", [version["id"]], "versions"),
    )
    assert run(doomed)[1]["_embedded"]["results"]["total"] == 0
    instance.call("DELETE", f"/versions/{version['id']}")
    save("query_run_dropped_filter", *run(doomed))


def record_comment_edits(instance, save) -> None:
    """Editing a comment (#59), as update_work_package_comment receives it:
    the activity it reads first, a comment and one that only records changes;
    an author's edit of their own comment and an administrator's of another
    person's. And what OpenProject refuses, or does that the tool prevents: a
    member's edit of another person's comment, a text on an activity that
    only records changes, an empty text, and activities that don't exist or
    aren't a work package's."""
    project = instance.create_scratch_project(prefix="contract-comments")
    pid = project["id"]
    author, other = (instance.create_user_with_token() for _ in range(2))
    # OpenProject 15 calls the permission edit_own_work_package_notes.
    made = rails_json(
        instance,
        f"""
known = OpenProject::AccessControl.permissions.map(&:name)
wanted = %i[view_work_packages add_work_package_comments add_work_package_notes
            edit_own_work_package_comments edit_own_work_package_notes]
role = ProjectRole.create!(name: 'Contract author {secrets.token_hex(3)}', permissions: wanted & known)
journal = Journal.where(journable_type: 'Project', journable_id: {int(pid)}).last
puts 'JSON=' + {{role: role.id, project_activity: journal.id}}.to_json
""",
    )
    membership(instance, author, pid, made["role"])
    membership(instance, other, pid, made["role"])
    work = instance.request(
        "POST",
        "/work_packages",
        {
            "subject": "Contract commented",
            "_links": {
                "project": {"href": f"/api/v3/projects/{pid}"},
                "type": {"href": f"/api/v3/types/{instance.type_id(pid)}"},
            },
        },
    )
    activities = f"/work_packages/{work['id']}/activities"
    as_author, as_other = as_user(instance, author), as_user(instance, other)

    def edit(who, activity_id: int, text: str):
        # The payload update_work_package_comment's client method sends.
        return who.call("PATCH", f"/activities/{activity_id}", {"comment": text})

    comment = as_author.request(
        "POST", activities, {"comment": {"raw": "Contract *first* text"}}
    )["id"]
    save("activity_comment", *as_author.call("GET", f"/activities/{comment}"))
    save(
        "error_403_comment_update",
        *edit(as_other, comment, "Contract text of another member"),
    )
    status, updated = edit(as_author, comment, "Contract **second** text\n\n- one")
    save("activity_comment_updated", status, updated)
    assert status == 200, updated
    status, updated = edit(instance, comment, "Contract text of an administrator")
    save("activity_comment_updated_by_admin", status, updated)
    assert status == 200, updated
    save("activity_comment_emptied", *edit(as_author, comment, ""))

    created = instance.request("GET", activities)["_embedded"]["elements"][0]["id"]
    save("activity_changes", *instance.call("GET", f"/activities/{created}"))
    save(
        "error_403_changes_update",
        *edit(as_author, created, "Contract text on another's changes"),
    )
    save(
        "activity_changes_updated",
        *edit(instance, created, "Contract text on one's own changes"),
    )
    save("error_404_activity", *instance.call("GET", "/activities/99999999"))
    save(
        "error_500_project_activity",
        *instance.call("GET", f"/activities/{made['project_activity']}"),
    )


def record_file_links(instance, save) -> None:
    """The files linked to a work package (#707), as list_work_package_file_links
    receives them, from made-up storages (tests/fake_storage.py): a list with
    every state a file can have, the count alone (pageSize=0), no files, and
    what a member without the permission to see them gets, for the list (empty,
    not refused) and for the work package (no fileLinks link). The storages, by
    how the sign-in to each stands, and where OpenProject forwards to for a
    file: an address, or an error without a sign-in."""
    project = instance.create_scratch_project(prefix="contract-files")
    pid = project["id"]
    type_id = instance.type_id(pid)

    def work_package(subject: str) -> int:
        return instance.request(
            "POST",
            "/work_packages",
            {
                "subject": subject,
                "_links": {
                    "project": {"href": f"/api/v3/projects/{pid}"},
                    "type": {"href": f"/api/v3/types/{type_id}"},
                },
            },
        )["id"]

    work, none, slow = (
        work_package(f"Contract {name}") for name in ("files", "no files", "slow")
    )
    reader = instance.create_user_with_token()
    made = rails_json(
        instance,
        f"""
role = ProjectRole.create!(name: 'Contract no files {secrets.token_hex(3)}', permissions: [:view_work_packages])
puts 'JSON=' + {{role: role.id}}.to_json
""",
    )
    membership(instance, reader, pid, made["role"])
    storage = FakeStorage(instance.container)
    try:
        kinds = ("up", "new", "expired", "broken", "onedrive")
        links = storage.link(pid, dict.fromkeys(kinds, work) | {"slow": slow})
        path = f"/work_packages/{work}/file_links"
        status, listed = instance.call("GET", f"{path}?offset=1&pageSize=20")
        save("file_links_collection", status, listed)
        save("file_links_count", *instance.call("GET", f"{path}?pageSize=0"))
        save(
            "file_links_collection_empty",
            *instance.call(
                "GET", f"/work_packages/{none}/file_links?offset=1&pageSize=20"
            ),
        )
        as_reader = as_user(instance, reader)
        save(
            "file_links_collection_hidden",
            *as_reader.call("GET", f"{path}?offset=1&pageSize=20"),
        )
        save(
            "work_package_files_hidden",
            *as_reader.call("GET", f"/work_packages/{work}"),
        )
        save(
            "work_package_files_visible",
            *instance.call("GET", f"/work_packages/{none}"),
        )
        for key in kinds:
            save(
                f"storage_{key}",
                *instance.call("GET", f"/storages/{storage.storages[key]}"),
            )
        for name, link in (("", links["7101"]), ("_onedrive", links["7601"])):
            status, location, text = _send_no_redirect(
                instance, "GET", f"/file_links/{link}/open"
            )
            save(f"file_link_open{name}", status, {"location": location, "body": text})
        started = time.monotonic()
        answer = instance.call("GET", f"/work_packages/{slow}/file_links")
        print(f"  slow storage: {time.monotonic() - started:.1f}s", flush=True)
        save("file_links_collection_slow", *answer)
    finally:
        storage.close()
    states = {
        link["_links"]["status"]["title"] for link in listed["_embedded"]["elements"]
    }
    assert states == {"View allowed", "View not allowed", "Not found", "Error"}, states


def record_meetings(instance, save) -> None:
    """Meetings (#661), as list_meetings and get_meeting receive them: a past
    and an upcoming one, with a place, participants and a file; from 17.4 on
    an agenda (two sections and the backlog; items with notes, a duration and
    a presenter, for a work package, for a deleted one and for one the reader
    can't see), its outcomes and a meeting of a series; and the refusals: a
    cancelled meeting, no permission, the module off, and the time filter in
    the other versions' form. Then what the writing tools get
    (``record_meeting_writes``).

    The meetings are made in the container (15 and 16 can't create one through
    the API), with the backlog OpenProject gives a new one; notifications
    stay off, so nothing is sent."""
    project = instance.create_scratch_project(prefix="contract-meetings")
    hidden_project = instance.create_scratch_project(prefix="contract-hidden")
    pid = project["id"]
    reader, outsider = (instance.create_user_with_token() for _ in range(2))
    tag = secrets.token_hex(3)
    made = rails_json(
        instance,
        f"""
project = Project.find({int(pid)}); admin = User.find_by(login: 'admin'); User.current = admin
reader = User.find({int(reader["id"])}); outsider = User.find({int(outsider["id"])})
project.enabled_module_names = (project.enabled_module_names + ['meetings']).uniq
project.save!
{{reader => %i[view_meetings view_work_packages], outsider => %i[view_work_packages]}}.each do |user, permissions|
  role = ProjectRole.create!(name: "Contract meetings {tag} #{{user.id}}", permissions: permissions)
  Member.create!(project: project, principal: user, roles: [role])
end
hour = Time.current.beginning_of_hour
ids = {{past: ['Contract kick-off', hour - 2.days, :closed], weekly: ['Contract weekly', hour + 2.days, :in_progress],
       cancelled: ['Contract cancelled', hour + 3.days, :cancelled]}}.to_h do |key, (title, start, state)|
  meeting = Meeting.new(project: project, author: admin, title: title, start_time: start, duration: 1.5, state: state,
                        location: 'Room 4, first floor')
  meeting.notify = false if meeting.respond_to?(:notify=)
  [admin, reader].each {{ |user| meeting.participants.build(user: user, invited: true) }}
  meeting.save!(validate: false)
  MeetingSection.new(meeting: meeting, backlog: true, title: 'Agenda backlog').save!(validate: false) if {major(instance)} >= 17
  [key, meeting.id]
end
puts 'JSON=' + ids.to_json
""",
    )
    weekly = f"/meetings/{made['weekly']}"
    status, attachment = upload_attachment(
        instance,
        made["weekly"],
        "contract-minutes.txt",
        ATTACHMENT_TEXT,
        description=ATTACHMENT_DESCRIPTION,
        container="meetings",
    )
    assert status == 201, attachment

    def listed(api, timing: str, project_id: int, variant: str | None = None):
        filters: list[dict[str, Any]] = list(meeting_queries.list_filters(project_id))
        if variant:
            filters.append(compat._meeting_time_filter(variant, timing))
        return api.call(
            "GET",
            f"/meetings?filters={quote(json.dumps(filters))}"
            f"&sortBy={quote(meeting_queries.order(timing))}&offset=1&pageSize=20",
        )

    as_reader, as_outsider = as_user(instance, reader), as_user(instance, outsider)
    if major(instance) >= 17:
        record_meeting_agenda(instance, save, as_reader, pid, hidden_project, weekly)
        record_meeting_series(instance, save, pid)

    save("meeting", *instance.call("GET", weekly))
    save("meetings_collection", *listed(instance, "all", pid))
    # The form of the time filter this version takes, and what it answers to
    # the other one.
    for timing in ("upcoming", "past"):
        answers = [listed(instance, timing, pid, v) for v in ("operator", "value")]
        accepted = [answer for answer in answers if answer[0] == 200]
        refused = [answer for answer in answers if answer[0] != 200]
        assert len(accepted) == 1, answers
        save(f"meetings_collection_{timing}", *accepted[0])
        save(f"error_meetings_time_filter_{timing}", *refused[0])
    save("meetings_collection_unknown_project", *listed(instance, "all", 99_999_999))
    save("meetings_collection_no_permission", *listed(as_outsider, "all", pid))

    save("error_404_meeting", *instance.call("GET", "/meetings/99999999"))
    save("error_404_meeting_no_permission", *as_outsider.call("GET", weekly))
    # 15 and 16 still give a cancelled meeting, 17.4 and later don't.
    save("meeting_cancelled", *instance.call("GET", f"/meetings/{made['cancelled']}"))
    new = {
        "title": "Contract new meeting",
        "startTime": f"{date.today() + timedelta(days=9)}T09:00:00+01:00",
        "duration": "PT90M",
        "location": "Room 5",
        "notify": False,
        "_links": {"project": {"href": f"/api/v3/projects/{pid}"}},
    }
    if major(instance) >= 17:
        record_meeting_writes(instance, save, new, reader["id"], weekly)
        save(
            "error_meeting_create_no_permission",
            *as_reader.call("POST", "/meetings", new),
        )
    else:
        # 15 and 16 have no such endpoint.
        save("error_meeting_create", *instance.call("POST", "/meetings", new))
    rails_json(
        instance,
        f"""
project = Project.find({int(pid)})
project.enabled_module_names = project.enabled_module_names - ['meetings']
project.save!
puts 'JSON={{}}'
""",
    )
    save("error_404_meeting_module_off", *instance.call("GET", weekly))
    if major(instance) >= 17:
        save(
            "error_meeting_create_module_off", *instance.call("POST", "/meetings", new)
        )
    save("meetings_collection_module_off", *listed(instance, "all", pid))


def record_meeting_agenda(
    instance, save, as_reader, pid: int, hidden_project: dict, weekly: str
) -> None:
    """The agenda of a meeting in progress (17.4+), empty and filled, for an
    administrator and for a reader who can't see one of its work packages."""
    save("meeting_agenda_items_empty", *instance.call("GET", f"{weekly}/agenda_items"))
    save("meeting_sections_empty", *instance.call("GET", f"{weekly}/sections"))
    meeting = {"meeting": {"href": f"/api/v3{weekly}"}}

    def made(path: str, body: dict[str, Any], **links: str) -> dict[str, Any]:
        body["_links"] = {name: {"href": href} for name, href in links.items()}
        if path != "/meeting_outcomes" and path != "/work_packages":
            body["_links"] |= meeting
        status, answer = instance.call("POST", path, body)
        assert status == 201, answer
        return answer

    def work_package(subject: str, project_id: int) -> str:
        work = made(
            "/work_packages",
            {"subject": subject},
            project=f"/api/v3/projects/{project_id}",
            type=f"/api/v3/types/{instance.type_id(project_id)}",
        )
        return f"/api/v3/work_packages/{work['id']}"

    shown = work_package("Contract pump test", pid)
    hidden = work_package("Contract hidden work", hidden_project["id"])
    doomed = work_package("Contract deleted work", pid)
    sections = [
        f"/api/v3/meeting_sections/{made('/meeting_sections', {'title': title})['id']}"
        for title in ("Contract status", "Contract any other business")
    ]
    admin = instance.request("GET", "/users/me")["id"]
    budget = made(
        "/meeting_agenda_items",
        {
            "title": "Contract budget",
            "notes": {"raw": "Contract **notes**:\n\n- labour\n- parts"},
            "durationInMinutes": 15,
        },
        section=sections[0],
        presenter=f"/api/v3/users/{admin}",
    )
    for href in (shown, hidden, doomed):
        made(
            "/meeting_agenda_items",
            {"itemType": "work_package"},
            section=sections[0],
            workPackage=href,
        )
    instance.call("DELETE", api_path(doomed))
    item = f"/api/v3/meeting_agenda_items/{budget['id']}"
    decision = {"kind": "decision", "notes": {"raw": "Contract decision:\nbuy two"}}
    made("/meeting_outcomes", decision, agendaItem=item)
    for href in (shown, hidden):
        made(
            "/meeting_outcomes",
            {"kind": "work_package"},
            agendaItem=item,
            workPackage=href,
        )
    backlog = next(
        section
        for section in instance.request("GET", f"{weekly}/sections")["_embedded"][
            "elements"
        ]
        if section.get("backlog")
    )
    made(
        "/meeting_agenda_items",
        {"title": "Contract later topic"},
        section=f"/api/v3/meeting_sections/{backlog['id']}",
    )
    save("meeting_agenda_items", *instance.call("GET", f"{weekly}/agenda_items"))
    save("meeting_sections", *instance.call("GET", f"{weekly}/sections"))
    save(
        "meeting_agenda_items_as_reader",
        *as_reader.call("GET", f"{weekly}/agenda_items"),
    )


def record_meeting_writes(
    instance, save, new: dict[str, Any], reader: int, weekly: str
) -> None:
    """Creating and changing a meeting and its agenda (17.4+), as the writing
    tools do it, and the refusals: a stale lock version, a closed meeting, an
    outcome before the meeting is in progress, and the agenda's path before
    17.6. Notifications stay off, so nothing is sent."""
    admin = instance.request("GET", "/users/me")["id"]

    def users(*ids: int) -> dict[str, Any]:
        return {"participants": [{"href": f"/api/v3/users/{number}"} for number in ids]}

    def patch(path: str, body: dict[str, Any], read: str = "") -> tuple[int, Any]:
        lock = instance.request("GET", read or path)["lockVersion"]
        return instance.call("PATCH", path, {"lockVersion": lock, **body})

    status, meeting = instance.call("POST", "/meetings", new)
    save("meeting_created", status, meeting)
    assert status == 201, meeting
    path = f"/meetings/{meeting['id']}"
    own = {"meeting": {"href": f"/api/v3{path}"}}
    both = {"location": "Room 6", "_links": users(admin, reader)}
    save("meeting_updated", *patch(path, both))
    one = {"state": "open", "_links": users(reader)}
    save("meeting_updated_participants_replaced", *patch(path, one))
    stale = {"lockVersion": 0, "title": "Contract stale"}
    save("error_409_meeting", *instance.call("PATCH", path, stale))
    status, item = instance.call(
        "POST", "/meeting_agenda_items", {"title": "Contract first", "_links": own}
    )
    save("meeting_agenda_item_created_without_section", status, item)
    assert status == 201, item
    early = {
        "kind": "information",
        "notes": {"raw": "Contract early"},
        "_links": {
            "agendaItem": {"href": f"/api/v3/meeting_agenda_items/{item['id']}"}
        },
    }
    save(
        "error_meeting_outcome_not_in_progress",
        *instance.call("POST", "/meeting_outcomes", early),
    )
    save(
        "error_404_meeting_agenda_item_nested",
        *instance.call("POST", f"{path}/agenda_items", {"title": "Contract nested"}),
    )
    save("meeting_updated_closed", *patch(path, {"state": "closed"}))
    save("error_meeting_closed", *patch(path, {"title": "Contract closed"}))
    late = {"title": "Contract late", "_links": own}
    save(
        "error_meeting_closed_agenda",
        *instance.call("POST", "/meeting_agenda_items", late),
    )
    save("meeting_deleted", *instance.call("DELETE", path))
    save("error_404_meeting_deleted", *instance.call("GET", path))

    # The rest in the meeting in progress, whose agenda is recorded.
    in_weekly = {"meeting": {"href": f"/api/v3{weekly}"}}
    status, section = instance.call(
        "POST", "/meeting_sections", {"title": "Contract actions", "_links": in_weekly}
    )
    save("meeting_section_created", status, section)
    assert status == 201, section
    save("meeting_section", *instance.call("GET", f"{weekly}/sections/{section['id']}"))
    here = in_weekly | {"section": {"href": section["_links"]["self"]["href"]}}
    presenter = {"presenter": {"href": f"/api/v3/users/{admin}"}}
    status, item = instance.call(
        "POST",
        "/meeting_agenda_items",
        {
            "itemType": "simple",
            "title": "Contract order",
            "notes": {"raw": "Contract *old* notes:\n\n- one"},
            "durationInMinutes": 10,
            "_links": here | presenter,
        },
    )
    save("meeting_agenda_item_created", status, item)
    assert status == 201, item
    read = f"{weekly}/agenda_items/{item['id']}"
    save("meeting_agenda_item_before_update", *instance.call("GET", read))
    change = {"title": "Contract new order", "notes": {"raw": "Contract new notes"}}
    save(
        "meeting_agenda_item_updated",
        *patch(f"/meeting_agenda_items/{item['id']}", change, read),
    )
    on_item = {"agendaItem": {"href": f"/api/v3/meeting_agenda_items/{item['id']}"}}
    decision = {"kind": "decision", "notes": {"raw": "Contract yes:\nbuy two"}}
    status, outcome = instance.call(
        "POST", "/meeting_outcomes", decision | {"_links": on_item}
    )
    save("meeting_outcome_created", status, outcome)
    assert status == 201, outcome
    shown = next(
        listed["_links"]["workPackage"]
        for listed in instance.request("GET", f"{weekly}/agenda_items")["_embedded"][
            "elements"
        ]
        if (listed["_links"].get("workPackage") or {}).get("title")
        == "Contract pump test"
    )
    linked = {"workPackage": {"href": shown["href"]}}
    save(
        "meeting_outcome_created_work_package",
        *instance.call(
            "POST",
            "/meeting_outcomes",
            {"kind": "work_package", "_links": on_item | linked},
        ),
    )
    save(
        "meeting_agenda_item_created_work_package",
        *instance.call(
            "POST",
            "/meeting_agenda_items",
            {"itemType": "work_package", "_links": here | linked},
        ),
    )
    save("meeting_agenda_item", *instance.call("GET", read))
    save(
        "meeting_agenda_items_of_section",
        *instance.call("GET", f"{weekly}/agenda_items"),
    )
    save(
        "error_404_meeting_agenda_item",
        *instance.call("GET", f"{weekly}/agenda_items/99999999"),
    )


def record_meeting_series(instance, save, pid: int) -> None:
    """A series' template and its first meeting (17.4+), as get_meeting reads
    them, with the series' own backlog."""
    status, series = instance.call(
        "POST",
        "/recurring_meetings",
        {
            "title": "Contract series",
            "startTime": f"{date.today() + timedelta(days=7)}T09:00:00Z",
            "duration": 0.5,
            "frequency": "weekly",
            "interval": 1,
            "endAfter": "iterations",
            "iterations": 3,
            "notify": False,
            "_links": {"project": {"href": f"/api/v3/projects/{pid}"}},
        },
    )
    assert status == 201, series
    path = f"/recurring_meetings/{series['id']}"
    template = api_path(series["_links"]["template"]["href"])
    save("meeting_series_template", *instance.call("GET", template))
    # This opens the series' first date: it becomes a meeting.
    status, answer = instance.call(
        "POST", f"{path}/template_completed", {"notify": False}
    )
    assert status == 200, answer
    occurrences = instance.request("GET", f"{path}/occurrences/upcoming")["_embedded"][
        "elements"
    ]
    meeting = api_path(occurrences[0]["_links"]["meeting"]["href"])
    save("meeting_in_series", *instance.call("GET", meeting))
    save(
        "meeting_in_series_agenda_items",
        *instance.call("GET", f"{meeting}/agenda_items"),
    )
    save("meeting_in_series_sections", *instance.call("GET", f"{meeting}/sections"))


def record_notifications(instance, save) -> None:
    """A user's notifications (#55), as the notification tools ask for them:
    one of every reason, made in the container, since most take a setting or
    a night job; the unread, the read and all of them; marking one, one
    again, and all of them read, and one unread; and the refusals: a reason
    OpenProject doesn't know, a notification of someone else, by the filter
    (400) and alone (404), and dateAlert, which 15-17.8 refuse without the
    Enterprise plan.

    One notification is for email only (its read state is null): it is never
    listed, and marking all must not bring it up."""
    project = instance.create_scratch_project(prefix="contract-notifications")
    pid = project["id"]
    user, actor = (instance.create_user_with_token() for _ in range(2))
    member = seeded_role(instance, user_queries.project_role_filters(), "Member")
    membership(instance, user, pid, member)
    membership(instance, actor, pid, member)

    def work(subject: str, type_id: int, **fields) -> int:
        links = {
            "project": {"href": f"/api/v3/projects/{pid}"},
            "type": {"href": f"/api/v3/types/{type_id}"},
        }
        body = {"subject": subject, "_links": links, **fields}
        return int(instance.request("POST", "/work_packages", body)["id"])

    dates = {"startDate": "2027-03-01", "dueDate": "2027-03-05"}
    task = work("Contract notified", instance.type_id(pid), **dates)
    milestone = work(
        "Contract milestone", milestone_type_id(instance, pid), date="2027-03-08"
    )
    undated = work("Contract undated", instance.type_id(pid))
    made = rails_json(
        instance,
        f"""
user = User.find({int(user["id"])}); actor = User.find({int(actor["id"])})
task, milestone, undated = [{task}, {milestone}, {undated}].map {{ |id| WorkPackage.find(id) }}
note = lambda do |recipient, wp, reason, by: actor, read: false|
  Notification.create!(recipient: recipient, actor: by, journal: by && wp.journals.last, resource: wp, reason: reason, read_ian: read).id
end
ids = Notification::REASONS.keys.map do |reason|
  by = reason.to_s.match?(/date_alert|reminder/) ? nil : actor
  [reason, note.call(user, task, reason, by: by)]
end.to_h
ids[:milestone] = note.call(user, milestone, :date_alert_start_date, by: nil)
ids[:undated] = note.call(user, undated, :date_alert_due_date, by: nil)
ids[:email_only] = note.call(user, task, :watched, read: nil)
ids[:foreign] = note.call(actor, task, :watched, by: user)
puts 'JSON=' + ids.to_json
""",
    )
    as_recipient = as_user(instance, user)

    def listed(filters, page_size: int = 20):
        # The query list_notifications sends.
        selected = f"filters={quote(encode(filters) or '')}&" if filters else ""
        return as_recipient.call(
            "GET",
            f"/notifications?{selected}sortBy={quote(notification_queries.NEWEST_FIRST)}"
            f"&offset=1&pageSize={page_size}",
        )

    def mark(ids, read: bool):
        # The request mark_notifications_read's client method sends.
        action = "read_ian" if read else "unread_ian"
        filters = encode(notification_queries.to_mark(ids, read)) or ""
        return as_recipient.call(
            "POST", f"/notifications/{action}?filters={quote(filters)}"
        )

    unread = notification_queries.list_filters(read=False)
    status, everything = listed(unread)
    save("notifications_collection", status, everything)
    count = len(made) - 2  # not the email-only one, nor the other user's
    assert everything["total"] == count, everything["total"]
    save(
        "notifications_collection_empty",
        *listed(notification_queries.list_filters(read=True)),
    )
    # Every reason the tool offers, dateAlert apart, in one filter.
    others = [r for r in notification_queries.REASONS if r != "dateAlert"]
    status, by_reason = listed(
        notification_queries.list_filters(reasons=others, project_id=pid)
    )
    save("notifications_collection_reasons", status, by_reason)
    assert {n["reason"] for n in by_reason["_embedded"]["elements"]} == set(others)
    save(
        "notifications_date_alert_filter",
        *listed(notification_queries.list_filters(reasons=["dateAlert"])),
    )
    save(
        "error_notifications_unknown_reason",
        *listed(notification_queries.list_filters(reasons=["overdue"])),
    )

    one = [made["mentioned"], made["assigned"]]
    save("notifications_marked_read", *mark(one, True))
    save("notifications_marked_read_again", *mark(one, True))
    save(
        "notifications_marked_collection",
        *listed(notification_queries.marked(one, True), 100),
    )
    save("notifications_unread_count", *listed(unread, 1))
    save("notifications_collection_all", *listed(notification_queries.list_filters()))
    save("notifications_marked_unread", *mark(one[:1], False))
    save(
        "notifications_unmarked_collection",
        *listed(notification_queries.marked(one[:1], False), 100),
    )

    save("error_notifications_foreign_id", *mark([one[0], made["foreign"]], True))
    save(
        "error_notification_foreign",
        *as_recipient.call("POST", f"/notifications/{made['foreign']}/read_ian"),
    )
    save("notifications_all_marked_read", *mark([], True))
    status, left = listed(unread, 1)
    save("notifications_unread_count_none", status, left)
    assert left["total"] == 0, left
    save("notifications_all_marked_unread", *mark([], False))
    assert listed(notification_queries.list_filters())[1]["total"] == count


if __name__ == "__main__":
    print(
        f"recorded into {record(sys.argv[1] if len(sys.argv) > 1 else oc.DEFAULT_IMAGE)}"
    )
