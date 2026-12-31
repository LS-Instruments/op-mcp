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
tests, and fails tests/test_shards.py. A stale table only makes the shards
uneven: every selected file is in exactly one shard.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

# Seconds each live test file took on OpenProject 18 in CI, without the
# container's boot (integration.yml's run on #709, December 2026). Every live
# test file is here (tests/test_shards.py): give a new one an estimate, a few
# seconds per test. Refresh them from a run's log when the shards drift apart:
# a line's timestamp there is when its test started.
SECONDS = {
    "tests/test_integration_skill_recipes.py": 238,
    "tests/test_integration_list_sweep.py": 37,
    "tests/test_integration_agent_evals.py": 34,
    "tests/test_integration_unreached_behaviours.py": 33,
    "tests/test_integration_rescheduling.py": 32,
    "tests/test_integration_work_package_output.py": 27,
    "tests/test_integration_copy_project.py": 24,
    "tests/test_integration_compat.py": 20,
    "tests/test_integration_versions.py": 20,
    "tests/test_integration_write_path.py": 19,
    "tests/test_integration_relations.py": 17,
    "tests/test_integration_roles.py": 17,
    "tests/test_integration_schedule_smoke.py": 17,
    "tests/test_integration_output_polish.py": 16,
    "tests/test_integration_sorted_lists.py": 15,
    "tests/test_integration_activity_users.py": 12,
    "tests/test_integration_call_helpers.py": 12,
    "tests/test_integration_internal_comments.py": 12,
    "tests/test_integration_relation_candidates.py": 12,
    "tests/test_integration_semantic_ids.py": 10,
    "tests/test_integration_percentage_done.py": 9,
    "tests/test_integration_workspaces.py": 9,
    "tests/test_integration_categories.py": 8,
    "tests/test_integration_meetings.py": 8,
    "tests/test_integration_project_storages.py": 7,
    "tests/test_integration_wiki_pages.py": 7,
    "tests/test_integration_news.py": 5,
    "tests/test_integration_attachment_content.py": 5,
    "tests/test_integration_smoke.py": 4,
    "tests/test_integration_time_entries_project.py": 4,
    "tests/test_integration_time_entry_user_smoke.py": 4,
    "tests/test_integration_allowed_value_names.py": 3,
    "tests/test_integration_time_entry_other_user.py": 3,
    "tests/test_integration_archive_projects.py": 2,
    "tests/test_integration_move_assignees.py": 2,
    "tests/test_integration_watchers.py": 5,
    "tests/test_integration_file_links.py": 25,
    "tests/test_integration_custom_fields.py": 5,
    "tests/test_integration_queries.py": 6,
    "tests/test_integration_notifications.py": 5,
    "tests/test_integration_comment_edits.py": 5,
    "tests/test_integration_budgets.py": 1,
    "tests/test_integration_due_date_filters.py": 1,
    "tests/test_integration_move_custom_fields.py": 1,
    "tests/test_integration_project_parent.py": 1,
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
