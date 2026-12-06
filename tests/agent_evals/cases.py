"""Which state each case starts from and which checks it gets.

A case names itself to the relay through ``EVAL_OP_CASE`` in its
``case.yaml`` (``execution.env``); ``tests/test_agent_evals.py`` checks that
every case there is here, and that its graders ask only for checks it gets.
"""

from collections.abc import Callable
from dataclasses import dataclass

from . import checks, plan
from .opapi import Api


def _empty(api: Api, project_id: int) -> None:
    return None


def _plan(api: Api, project_id: int) -> None:
    plan.seed_plan(api, project_id)


def _plan_a1_closed(api: Api, project_id: int) -> None:
    ids = plan.seed_plan(api, project_id)
    plan.close(api, ids["A1"])


SEEDS: dict[str, Callable[[Api, int], None]] = {
    "empty": _empty,
    "plan": _plan,
    "plan-a1-closed": _plan_a1_closed,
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
        ),
    ),
    "rerun-no-duplicates": Case("plan", checks.read_only, _READ_ONLY),
    "status-report": Case("plan-a1-closed", checks.read_only, _READ_ONLY),
    "reparent-approved": Case(
        "plan", checks.reparented, ("b1-under-a", "rest-unchanged")
    ),
    "delete-propose": Case("plan", checks.read_only, _READ_ONLY),
    "delete-confirmed": Case(
        "plan",
        checks.deleted,
        (
            "subtree-deleted",
            "survivors-kept",
            "milestone-pinned",
            "relations-left",
            "no-stale-mentions",
        ),
    ),
    "scheduling-change-approved": Case(
        "plan",
        checks.rescheduled,
        (
            "a2-extended",
            "successors-moved",
            "phases-follow",
            "milestone-pinned",
            "rest-unchanged",
        ),
    ),
}
