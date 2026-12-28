"""Live checks for 2.2.0 (#540, #63, #541). A probe: never merged."""

import json
import re
from urllib.parse import quote

import openproject_container as oc
import pytest

pytestmark = pytest.mark.integration

RUBY = """
p = Project.find(%(project)d); admin = User.find_by(login: "admin"); User.current = admin
def probe_step(name); r = yield; puts "PROBE=" + {name => r}.to_json; rescue => e; puts "PROBE=" + {name => "ERR #{e.class}: #{e.message[0,300]}"}.to_json; end
probe_step("modules") { p.enabled_module_names = (p.enabled_module_names + %%w[budgets costs storages]).uniq; p.save!; p.reload.enabled_module_names }
old = Storages::Storage.where("name LIKE ?", "Probe %%"); Storages::ProjectStorage.where(storage_id: old.pluck(:id)).delete_all; old.delete_all
b = nil
probe_step("budget") { b = Budget.create!(project: p, author: admin, subject: "Prototype", description: "x", fixed_date: Date.today); b.id }
probe_step("budget_labor") { b.labor_budget_items.create!(hours: 10, principal: admin, amount: 1000, comments: "x").id }
probe_step("rate") { HourlyRate.create!(project: p, principal: admin, valid_from: Date.today - 30, rate: 50).id }
probe_step("wp_budget") { WorkPackage.where(id: %(wp)d).update_all(budget_id: b.id) }
probe_step("time") { a = TimeEntryActivity.first; t = TimeEntry.new(project: p, user: admin, logged_by: admin, activity: a, hours: 3, spent_on: Date.today); t.respond_to?(:entity=) ? t.entity = WorkPackage.find(%(wp)d) : t.work_package = WorkPackage.find(%(wp)d); t.save!; [t.id, t.costs.to_s] }
probe_step("planned") { b.reload; {budget: b.budget.to_s, spent: b.spent.to_s} }
s = nil
probe_step("storage") { s = Storages::NextcloudStorage.create!(name: "Probe %(project)d", host: "https://nc%(project)d.example.test/", creator: admin); s.id }
probe_step("project_storage") { Storages::ProjectStorage.create!(project: p, storage: s, creator: admin, project_folder_mode: "manual", project_folder_id: "4711").id }
"""


def brief(x, n=900):
    return json.dumps(x, ensure_ascii=False)[:n]


def test_probe(openproject_instance, capsys):
    op, out = openproject_instance, []

    def rec(name, value):
        out.append(f"{name}: {brief(value)}")

    def call(name, method, path, body=None, api=op, keep=None):
        status, b = api.call(method, path, body)
        if status >= 400:
            b = {"id": b.get("errorIdentifier"), "msg": b.get("message")}
        elif keep:
            b = keep(b)
        rec(f"{name} -> {status}", b)

    def f(**k):
        return quote(
            json.dumps(
                [{n: {"operator": "=", "values": [str(v)]}} for n, v in k.items()]
            )
        )

    pid = op.create_scratch_project()["id"]
    child = op.request(
        "POST",
        "/projects",
        {
            "name": f"probe child {pid}",
            "_links": {"parent": {"href": f"/api/v3/projects/{pid}"}},
        },
    )["id"]
    wp = op.request(
        "POST",
        f"/projects/{pid}/work_packages",
        {
            "subject": "probe",
            "_links": {"type": {"href": f"/api/v3/types/{op.type_id(pid)}"}},
        },
    )["id"]
    r = oc.rails_runner(op.container, RUBY % {"project": pid, "wp": wp})
    facts = {}
    for line in re.findall(r"^PROBE=(.*)$", r.stdout, re.M):
        facts |= json.loads(line)
    rec("setup", facts)
    if not facts:
        rec("stderr", r.stderr[-800:])
    member = op.create_user_with_token()
    other = oc.OpenProjectInstance(op.url, member["api_key"], op.container)
    roles = {
        x["name"]: x["id"]
        for x in op.request("GET", "/roles?pageSize=100")["_embedded"]["elements"]
    }
    rec("roles", roles)
    role = roles.get("Project admin") or next(iter(roles.values()))
    for p in (pid, child):
        call(
            f"member of {'parent' if p == pid else 'child'}",
            "POST",
            "/memberships",
            {
                "_links": {
                    "project": {"href": f"/api/v3/projects/{p}"},
                    "principal": {"href": f"/api/v3/users/{member['id']}"},
                    "roles": [{"href": f"/api/v3/roles/{role}"}],
                }
            },
            keep=lambda b: b["id"],
        )

    def els(b):
        return {
            "total": b.get("total"),
            "els": [
                {
                    "id": e.get("id"),
                    "subject": e.get("subject"),
                    "mode": e.get("projectFolderMode"),
                    "keys": sorted(e),
                    "links": e.get("_links"),
                }
                for e in b["_embedded"]["elements"]
            ][:2],
        }

    for who, api in (("admin", op), ("project admin", other)):
        call(
            f"[540 {who}] filter projectId",
            "GET",
            f"/project_storages?filters={f(projectId=pid)}",
            api=api,
            keep=els,
        )
        call(
            f"[540 {who}] filter project_id",
            "GET",
            f"/project_storages?filters={f(project_id=pid)}",
            api=api,
            keep=lambda b: b["total"],
        )
        call(
            f"[540 {who}] other project",
            "GET",
            f"/project_storages?filters={f(projectId=child)}",
            api=api,
            keep=lambda b: b["total"],
        )
        if isinstance(facts.get("project_storage"), int):
            call(
                f"[540 {who}] one",
                "GET",
                f"/project_storages/{facts['project_storage']}",
                api=api,
                keep=lambda b: b,
            )
            call(
                f"[540 {who}] storage",
                "GET",
                f"/storages/{facts['storage']}",
                api=api,
                keep=lambda b: {k: v for k, v in b.items() if k != "_embedded"},
            )
            call(
                f"[540 {who}] files",
                "GET",
                f"/storages/{facts['storage']}/files?parent=/",
                api=api,
                keep=lambda b: b,
            )
        call(
            f"[63 {who}] budgets", "GET", f"/projects/{pid}/budgets", api=api, keep=els
        )
        call(
            f"[63 {who}] budget",
            "GET",
            f"/budgets/{facts['budget'] if isinstance(facts.get('budget'), int) else 0}",
            api=api,
            keep=lambda b: b,
        )
        cost = lambda b: (
            {k: v for k, v in b.items() if "ost" in k or k == "spentTime"}
            | {
                "budget": b["_links"].get("budget"),
                "costLinks": [k for k in b["_links"] if "ost" in k],
            }
        )
        call(f"[63 {who}] wp costs", "GET", f"/work_packages/{wp}", api=api, keep=cost)
        for name in ("budget", "budgetId", "costObject"):
            call(
                f"[63 {who}] filter {name}",
                "GET",
                f"/projects/{pid}/work_packages?showSums=true&filters={f(**{name: facts.get('budget')})}",
                api=api,
                keep=lambda b: {
                    "total": b["total"],
                    "sums": b.get("totalSums"),
                    "els": [cost(e) for e in b["_embedded"]["elements"]][:1],
                },
            )
        call(
            f"[63 {who}] sums",
            "GET",
            f"/projects/{pid}/work_packages?showSums=true",
            api=api,
            keep=lambda b: b.get("totalSums"),
        )

    def act(b):
        return {
            "active": b.get("active"),
            "links": [k for k in b["_links"] if "elete" in k or "pdate" in k],
        }

    for who, api in (("project admin", other), ("admin", op)):
        call(
            f"[541 {who}] archive parent",
            "PATCH",
            f"/projects/{pid}",
            {"active": False},
            api=api,
            keep=act,
        )
        call(f"[541 {who}] parent after", "GET", f"/projects/{pid}", api=api, keep=act)
        call("[541] child after (admin)", "GET", f"/projects/{child}", keep=act)
        call(
            f"[541 {who}] wp in archived",
            "GET",
            f"/work_packages/{wp}",
            api=api,
            keep=lambda b: b["id"],
        )
        q = quote(json.dumps([{"active": {"operator": "=", "values": ["f"]}}]))
        call(
            f"[541 {who}] archived list",
            "GET",
            f"/projects?pageSize=200&filters={q}",
            api=api,
            keep=lambda b: pid in [e["id"] for e in b["_embedded"]["elements"]],
        )
        call(
            f"[541 {who}] unarchive child first",
            "PATCH",
            f"/projects/{child}",
            {"active": True},
            api=api,
            keep=act,
        )
        call(
            f"[541 {who}] unarchive parent",
            "PATCH",
            f"/projects/{pid}",
            {"active": True},
            api=api,
            keep=act,
        )
        call(
            "[541] unarchive parent (admin)",
            "PATCH",
            f"/projects/{pid}",
            {"active": True},
            keep=act,
        )
        call("[541] child after parent is back", "GET", f"/projects/{child}", keep=act)
        call(
            "[541] unarchive child (admin)",
            "PATCH",
            f"/projects/{child}",
            {"active": True},
            keep=act,
        )
        call(
            f"[541 {who}] archive with a name",
            "PATCH",
            f"/projects/{pid}",
            {"active": False, "name": f"probe {pid}"},
            api=api,
            keep=act,
        )
        op.call("PATCH", f"/projects/{pid}", {"active": True})
        op.call("PATCH", f"/projects/{child}", {"active": True})
    if isinstance(facts.get("storage"), int):
        oc.rails_runner(
            op.container,
            f"Storages::ProjectStorage.where(storage_id: {int(facts['storage'])}).delete_all; Storages::Storage.where(id: {int(facts['storage'])}).delete_all",
        )
    with capsys.disabled():
        print(f"\nPROBE-BEGIN {op.core_version}")
        for line in out:
            print("PROBE|", line)
        print("PROBE-END")
