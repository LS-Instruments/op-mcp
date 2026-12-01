"""Record real OpenProject API responses for the contract tests (issue #47).

Starts a disposable OpenProject (tests/openproject_container.py), performs a
fixed set of read calls and deliberately failing calls, and writes each
response to tests/contract/fixtures/<major>/<name>.json. Run once per
supported major (the "Record contract fixtures" workflow does this on CI):

    uv run python tests/contract/record_fixtures.py openproject/openproject:17.9.8
"""

import json
import sys
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # tests/ (openproject_container)

import openproject_container as oc  # noqa: E402

FIXTURES = HERE / "fixtures"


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


def record(image: str) -> Path:
    instance = oc.start(image=image, keep=False)
    try:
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
