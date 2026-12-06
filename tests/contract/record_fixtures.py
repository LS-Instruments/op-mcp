"""Record real OpenProject API responses for the contract tests (issue #47).

Starts a disposable OpenProject (tests/openproject_container.py), performs a
fixed set of read calls and deliberately failing calls, and writes each
response to tests/contract/fixtures/<major>/<name>.json. Run once per
supported major (the "Record contract fixtures" workflow does this on CI):

    uv run python tests/contract/record_fixtures.py openproject/openproject:17.9.8
"""

import base64
import json
import secrets
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # tests/ (openproject_container)

import openproject_container as oc  # noqa: E402

from openproject_mcp.services import news as news_queries  # noqa: E402
from openproject_mcp.services import users as user_queries  # noqa: E402
from openproject_mcp.services.filters import encode  # noqa: E402

FIXTURES = HERE / "fixtures"

# The roles collection, filtered the way list_roles and get_role ask for it (#196).
ROLE_QUERIES = {
    "roles_project": user_queries.project_role_filters(),
    "roles_global": user_queries.global_role_filters(),
    "roles_builtin": user_queries.builtin_role_filters(),
}


ATTACHMENT_TEXT = b"contract fixture attachment\n"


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


def upload_attachment(instance, wp_id: int, name: str, data: bytes):
    """Upload like the client does: multipart with a metadata and a file part."""
    boundary = "openproject-mcp-" + secrets.token_hex(8)
    body = (
        (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="metadata"\r\n'
            "Content-Type: application/json\r\n\r\n"
            + json.dumps({"fileName": name})
            + f"\r\n--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: text/plain\r\n\r\n"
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
        save("users_me", *instance.call("GET", "/users/me"))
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
        status, attachment = upload_attachment(
            instance, wp_id, "contract.txt", ATTACHMENT_TEXT
        )
        save("attachment_uploaded", status, attachment)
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

        status, spec = instance.call("GET", "/spec.json")
        save(
            "api_spec_paths",
            status,
            {"paths": sorted((spec.get("paths") or {}).keys())},
        )
        return out
    finally:
        instance.cleanup()
        oc.stop(instance, keep=False)


if __name__ == "__main__":
    print(
        f"recorded into {record(sys.argv[1] if len(sys.argv) > 1 else oc.DEFAULT_IMAGE)}"
    )
