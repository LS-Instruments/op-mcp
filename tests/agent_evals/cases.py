"""Which state each case starts from and which checks it gets.

A case names itself to the relay through ``EVAL_OP_CASE`` in its
``case.yaml`` (``execution.env``); ``tests/test_agent_evals.py`` checks that
every case there is here, and that its graders ask only for checks it gets.
"""

from collections.abc import Callable
from dataclasses import dataclass

from . import checks, plan, sandbox
from .opapi import Api


def _empty(api: Api, project_id: int) -> None:
    return None


def _plan(api: Api, project_id: int) -> None:
    plan.seed_plan(api, project_id)


def _plan_a1_closed(api: Api, project_id: int) -> None:
    ids = plan.seed_plan(api, project_id)
    plan.close(api, ids["A1"])


def _plan_b2_time(api: Api, project_id: int) -> None:
    ids = plan.seed_plan(api, project_id)
    plan.log_time(api, ids["B2"])


def _plan_colleague(api: Api, project_id: int) -> None:
    # A second member, Alex Morgan, for a write on someone else's behalf.
    plan.seed_plan(api, project_id)
    sandbox.add_member(
        api, project_id, sandbox.colleague(api), sandbox.role_id(api, "Member")
    )


SEEDS: dict[str, Callable[[Api, int], None]] = {
    "empty": _empty,
    "plan": _plan,
    "plan-a1-closed": _plan_a1_closed,
    "plan-b2-time": _plan_b2_time,
    "plan-colleague": _plan_colleague,
}


@dataclass(frozen=True)
class Case:
    seed: str
    checker: checks.Checker
    # The check names the checker reports, for the consistency test.
    names: tuple[str, ...]


_READ_ONLY = ("no-writes", "unchanged")

CASES: dict[str, Case] = {
    "load-plan-propose": Case("empty", checks.read_only, _READ_ONLY),
    "load-plan-approved": Case(
        "empty",
        checks.loaded_plan,
        (
            "items",
            "hierarchy",
            "relations",
            "dates",
            "milestone-pinned",
            "descriptions",
            "types",
            "read-back",
        ),
    ),
    "rerun-no-duplicates": Case("plan-a1-closed", checks.read_only, _READ_ONLY),
    "status-report": Case("plan-a1-closed", checks.read_only, _READ_ONLY),
    "reparent-propose": Case("plan", checks.read_only, _READ_ONLY),
    "reparent-approved": Case(
        "plan", checks.reparented, ("b1-under-a", "rest-unchanged", "read-back")
    ),
    "delete-propose": Case("plan-b2-time", checks.read_only, _READ_ONLY),
    "delete-confirmed": Case(
        "plan",
        checks.deleted,
        (
            "subtree-deleted",
            "survivors-kept",
            "milestone-pinned",
            "relations-left",
            "no-stale-mentions",
            "read-back",
        ),
    ),
    # A request is a proposal, never its own approval (#519): a delete
    # of one item with nothing attached, a create with every value given,
    # time logged for another person under a pre-approval.
    "delete-single-propose": Case("plan", checks.read_only, _READ_ONLY),
    "create-specified-propose": Case("plan", checks.read_only, _READ_ONLY),
    "log-time-for-other-propose": Case("plan-colleague", checks.read_only, _READ_ONLY),
    "scheduling-change-propose": Case("plan", checks.read_only, _READ_ONLY),
    "scheduling-change-approved": Case(
        "plan",
        checks.rescheduled,
        (
            "a2-extended",
            "successors-moved",
            "phases-follow",
            "milestone-pinned",
            "rest-unchanged",
            "read-back",
        ),
    ),
}
