"""The live tests in shards (#584).

A pytest plugin, loaded by tests/conftest.py. With ``--shard K/N``, a run
keeps the test files of shard K of N and deselects the rest:

    uv run pytest -m integration --shard 2/3

The integration workflow runs each OpenProject major's live tests as N
parallel jobs, each with its own container and scratch project
(.github/workflows/integration.yml), so a pull request waits for the
slowest shard instead of the whole suite.

Files are split, not tests: a file's tests share its module fixtures and
may build on each other's data. The split is deterministic. Each file
selected by the rest of the command line (``-m integration``) is dealt,
longest first, to the shard with the least time so far, the lowest number
on a tie. A file's time is its entry in SECONDS, measured in CI on the
slowest major; a file not listed counts DEFAULT_SECONDS for each of its
tests. A stale table only makes the shards uneven: every selected file is
in exactly one shard (tests/test_shards.py).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

# Seconds each live test file took on OpenProject 18 in CI, its fixtures'
# setup included (integration.yml's sharded run on #586, December 2026).
# Refresh them from a run's log when the shards drift apart; the files under
# about 10 s are left to DEFAULT_SECONDS.
SECONDS = {
    "tests/test_integration_skill_recipes.py": 241,
    "tests/test_integration_compat.py": 235,
    "tests/test_integration_list_sweep.py": 151,
    "tests/test_integration_semantic_ids.py": 125,
    "tests/test_integration_workspaces.py": 76,
    "tests/test_integration_rescheduling.py": 69,
    "tests/test_integration_unreached_behaviours.py": 60,
    "tests/test_integration_work_package_output.py": 56,
    "tests/test_integration_versions.py": 52,
    "tests/test_integration_activity_users.py": 38,
    # An estimate until a run measures it (#61): two copies of a small
    # template, each waited for, read back and deleted.
    "tests/test_integration_copy_project.py": 30,
    "tests/test_integration_write_path.py": 23,
    "tests/test_integration_agent_evals.py": 18,
    # Estimated, not measured yet: two projects and two rails runners (#568).
    "tests/test_integration_move_custom_fields.py": 18,
    "tests/test_integration_relations.py": 15,
    "tests/test_integration_sorted_lists.py": 14,
    "tests/test_integration_output_polish.py": 13,
}
DEFAULT_SECONDS = 3.0

_SHARD = re.compile(r"(\d+)/(\d+)")


def parse(value: str) -> tuple[int, int]:
    """``"K/N"`` as (K, N), with 1 <= K <= N."""
    match = _SHARD.fullmatch(value.strip())
    if not match or not 1 <= int(match.group(1)) <= int(match.group(2)):
        raise pytest.UsageError(f"--shard {value!r}: expected K/N with 1 <= K <= N")
    return int(match.group(1)), int(match.group(2))


def seconds(path: str, tests: int) -> float:
    """The time a file of ``tests`` selected tests is counted for."""
    return SECONDS.get(path, DEFAULT_SECONDS * tests)


def split(tests: dict[str, int], shards: int) -> list[list[str]]:
    """Deal the files (path: number of selected tests) to ``shards`` shards,
    longest first, each to the one with the least time so far."""
    dealt: list[list[str]] = [[] for _ in range(shards)]
    load = [0.0] * shards
    for path in sorted(tests, key=lambda p: (-seconds(p, tests[p]), p)):
        lightest = min(range(shards), key=lambda i: (load[i], i))
        dealt[lightest].append(path)
        load[lightest] += seconds(path, tests[path])
    return dealt


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--shard",
        metavar="K/N",
        help="run only the test files of shard K of N (tests/shards.py, #584)",
    )


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """After the other deselections (``-m``, ``-k``, ``--docs-only``), so
    the files are dealt by what the run would select."""
    value = config.getoption("--shard")
    if value is None:
        return
    shard, shards = parse(value)

    def path(item: pytest.Item) -> str:
        return Path(item.path).relative_to(config.rootpath).as_posix()

    tests: dict[str, int] = {}
    for item in items:
        tests[path(item)] = tests.get(path(item), 0) + 1
    mine = set(split(tests, shards)[shard - 1])
    keep, drop = [], []
    for item in items:
        (keep if path(item) in mine else drop).append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = keep
