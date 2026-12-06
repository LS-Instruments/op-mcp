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

from openproject_mcp import compat  # noqa: E402
from openproject_mcp.services import news as news_queries  # noqa: E402
from openproject_mcp.services import projects as project_queries  # noqa: E402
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
):
    """Upload like the client does: multipart with a metadata and a file part."""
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
        f"{instance.url}/api/v3/work_packages/{wp_id}/attachments",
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
            + "\n"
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


def _project_body(name: str, parent_id: int | None = None, **fields: Any) -> dict:
    body: dict[str, Any] = {"name": name, "identifier": name, "public": False}
    body.update(fields)
    if parent_id is not None:
        body["_links"] = {"parent": {"href": f"/api/v3/projects/{parent_id}"}}
    return body


def record_projects(instance, save, pid: int, member: dict) -> None:
    """Projects as the project tools receive them (#277): a subproject
    created, read, updated, listed and deleted; a parent the member can't
    see; on 17+ a portfolio, a program in it and a project in the program
    (#270, two rails runner calls)."""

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

    # delete_time_entry: 204, no body.
    save(
        "time_entry_deleted",
        *instance.call("DELETE", f"/time_entries/{entry['id']}"),
    )


if __name__ == "__main__":
    print(
        f"recorded into {record(sys.argv[1] if len(sys.argv) > 1 else oc.DEFAULT_IMAGE)}"
    )
