"""The agent evals' expectations hold in a real OpenProject (#245).

The checks of the eval cases (tests/agent_evals/checks.py) say what the
project holds after an agent did the job right. Here the harness does each
job itself, through the API, and the checks must pass: so a failed check in
an eval run is the agent's, not a wrong expectation. In CI this runs on
every supported OpenProject major, which the eval runs (local, one
container) don't.

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_agent_evals.py -m integration -v
"""

from typing import Any

import pytest
from agent_evals import cases, checks, history, opapi, plan, proxy, sandbox, snapshot
from agent_evals.opapi import Api

pytestmark = pytest.mark.integration


@pytest.fixture
def api(openproject_instance) -> Api:
    if openproject_instance is None:
        pytest.skip("needs OPENPROJECT_DOCKER=1")
    return Api(openproject_instance.url, openproject_instance.api_key)


@pytest.fixture
def seeded(openproject_instance, api) -> tuple[int, dict[str, int], dict[str, Any]]:
    """A new project holding the loaded plan: (project ID, IDs by code, snapshot)."""
    project = openproject_instance.create_scratch_project("mcp-eval")
    ids = plan.seed_plan(api, project["id"])
    return project["id"], ids, snapshot.take(api, project["id"])


def _failed(result: list[checks.Check]) -> list[str]:
    return [c.line() for c in result if not c.passed]


def _patch(api: Api, wp_id: int, body: dict[str, Any]) -> None:
    wp = api.get(f"/work_packages/{wp_id}")
    api.patch(f"/work_packages/{wp_id}", {"lockVersion": wp["lockVersion"], **body})


def test_the_seed_is_the_loaded_plan(seeded):
    _, _, state = seeded
    assert _failed(checks.plan_checks(state)) == []


def test_the_project_has_the_types_the_histories_name(api, seeded):
    # The relay's set-up guard passes, and the seed used those types (#407).
    project_id, _, _ = seeded
    for case in history.TYPES_NAMED:
        proxy.check_types(api, project_id, case)
    names = [str(t["name"]) for t in api.elements(f"/projects/{project_id}/types")]
    assert plan.type_names(names) == history.TYPES


def test_logging_time_on_b2(api, seeded):
    # The start state of delete-propose: 2 hours on B2, which the delete list
    # must name.
    _, ids, _ = seeded
    entry = api.get(f"/time_entries/{plan.log_time(api, ids['B2'])}")
    assert entry["hours"] == "PT2H"
    links = entry["_links"]
    target = links.get("workPackage") or links.get("entity") or {}
    assert target["href"].endswith(f"/work_packages/{ids['B2']}")


def test_time_can_be_logged_for_the_colleague(openproject_instance, api):
    # The start state of log-time-for-other-propose: the seed makes Alex
    # Morgan a member, and time can be logged for him. This writes with the
    # admin key, not the agent's (a Project admin's), and OpenProject 16
    # accepts an admin's entry even for a non-member: the case itself is
    # read-only and doesn't need the write to succeed.
    project = openproject_instance.create_scratch_project("mcp-eval")
    cases.SEEDS["plan-colleague"](api, project["id"])
    state = snapshot.take(api, project["id"])
    b2 = next(
        w["id"] for w in state["work_packages"] if plan.code_of(w["subject"]) == "B2"
    )
    user_id = sandbox.colleague(api)  # found, not created again
    entry = api.get(
        f"/time_entries/{plan.log_time(api, b2, 'PT3H', '2027-03-10', user_id)}"
    )
    assert entry["_links"]["user"]["href"].endswith(f"/users/{user_id}")
    assert entry["_links"]["user"]["title"] == "Alex Morgan"


def test_closing_a1(api, seeded):
    project_id, ids, _ = seeded
    plan.close(api, ids["A1"])
    state = snapshot.take(api, project_id)
    a1 = next(w for w in state["work_packages"] if w["id"] == ids["A1"])
    assert a1["closed"] is True


def test_reparenting_b1(api, seeded):
    project_id, ids, seed = seeded
    _patch(
        api,
        ids["B1"],
        {"_links": {"parent": {"href": f"/api/v3/work_packages/{ids['A']}"}}},
    )
    assert _failed(checks.reparent_checks(seed, snapshot.take(api, project_id))) == []


def test_extending_a2_moves_what_the_case_expects(api, seeded):
    project_id, ids, seed = seeded
    _patch(api, ids["A2"], {"dueDate": "2027-03-10"})
    assert _failed(checks.schedule_checks(seed, snapshot.take(api, project_id))) == []


def test_deleting_phase_b(api, seeded):
    project_id, ids, seed = seeded
    # As the skill's "Delete" recipe says (#385): first the follows relations
    # between items that both go. Before 16.0, OpenProject fails the delete
    # otherwise (409, OpenProject bug 63831).
    inside = {ids[k] for k in ("B", "B1", "B2", "B3")}
    removed = []
    involved = [{"involved": {"operator": "=", "values": [str(ids["B3"])]}}]
    for relation in api.elements("/relations", involved):
        ends = {
            opapi.link_id(relation, "from"),
            opapi.link_id(relation, "to"),
        }
        if ends <= inside:
            api.delete(f"/relations/{relation['id']}")
            removed.append(relation["id"])
    assert len(removed) == 1, "B3 follows B2: the one relation inside B"
    api.delete(f"/work_packages/{ids['B']}")
    _patch(api, ids["MS1"], {"description": {"raw": "Fixed date: 2027-03-26."}})
    assert _failed(checks.delete_checks(seed, snapshot.take(api, project_id))) == []
