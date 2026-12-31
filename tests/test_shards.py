"""The live tests' shards (tests/shards.py, #584)."""

import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import shards
import yaml

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / ".github" / "workflows" / "integration.yml"
LIVE = sorted(
    p.relative_to(ROOT).as_posix() for p in ROOT.glob("tests/test_integration_*.py")
)


def _tests(names, each=1):
    return dict.fromkeys(names, each)


@pytest.mark.parametrize("count", [1, 2, 3, 4, 7])
def test_every_file_is_in_exactly_one_shard(count):
    dealt = shards.split(_tests(LIVE), count)
    assert len(dealt) == count
    every = [name for shard in dealt for name in shard]
    assert sorted(every) == LIVE


def test_the_split_is_the_same_every_time():
    tests = _tests(LIVE)
    assert shards.split(tests, 3) == shards.split(dict(reversed(tests.items())), 3)


def test_the_longest_files_go_to_different_shards():
    first, second, third = shards.split(_tests(LIVE), 3)
    heavy = sorted(shards.SECONDS, key=shards.SECONDS.get, reverse=True)[:3]
    assert [heavy[0] in first, heavy[1] in second, heavy[2] in third] == [True] * 3


def test_the_shards_come_out_even_on_the_measured_times():
    dealt = shards.split(_tests(LIVE), 3)
    loads = [sum(shards.seconds(name, 1) for name in shard) for shard in dealt]
    assert max(loads) - min(loads) <= max(shards.SECONDS.values()) / 2, loads


def test_a_file_not_measured_counts_by_its_tests():
    dealt = shards.split(
        {"tests/test_a.py": 10, "tests/test_b.py": 1, "tests/test_c.py": 1}, 2
    )
    assert dealt == [["tests/test_a.py"], ["tests/test_b.py", "tests/test_c.py"]]


def test_the_table_has_every_live_test_file():
    """A new file needs an estimate, or the shards drift apart unseen; a
    renamed or deleted one leaves the table."""
    assert sorted(shards.SECONDS) == LIVE


@pytest.mark.parametrize("value", ["0/3", "4/3", "1", "a/b", "1/0", ""])
def test_a_shard_must_be_k_of_n(value):
    with pytest.raises(pytest.UsageError, match="expected K/N"):
        shards.parse(value)


def test_the_workflow_runs_every_shard():
    """integration.yml's matrix: one job per major and shard, 1 to N, each
    passing its K/N to --shard."""
    workflow = yaml.safe_load(INTEGRATION.read_text(encoding="utf-8"))
    job = workflow["jobs"]["integration"]
    matrix = job["strategy"]["matrix"]
    (count,) = matrix["shards"]
    assert matrix["shard"] == list(range(1, count + 1))
    (step,) = [s for s in job["steps"] if s.get("name") == "Integration tests"]
    assert step["env"]["SHARD"] == "${{ matrix.shard }}/${{ matrix.shards }}"
    assert re.search(r"\bpytest -m integration --shard \"\$SHARD\" ", step["run"])
    assert "${{ matrix.shard }}" in job["name"]


def _collected(*options: str) -> list[str]:
    """The node IDs ``pytest -m integration --collect-only`` selects, from
    every test file, as the workflow runs it."""
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"]
        + ["-p", "no:cacheprovider", "-m", "integration", *options],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
        encoding="utf-8",
    )
    assert run.returncode == 0, run.stdout + run.stderr
    return [line for line in run.stdout.splitlines() if "::" in line]


def test_the_shards_together_run_every_live_test_once():
    """As the workflow runs them: each shard's selection, and all of them
    together the unsharded run's. And the workflow runs when a file with a
    live test changes."""
    runs = [(), *(("--shard", f"{k}/3") for k in (1, 2, 3))]
    with ThreadPoolExecutor(2) as pool:
        every, *parts = pool.map(lambda options: _collected(*options), runs)
    assert len(every) > 100
    assert all(parts)
    assert sorted(test for part in parts for test in part) == sorted(every)

    workflow = yaml.safe_load(INTEGRATION.read_text(encoding="utf-8"))
    patterns = workflow["jobs"]["changes"]["with"]["patterns"].split()
    for name in {test.partition("::")[0] for test in every}:
        assert any(re.search(pattern, name) for pattern in patterns), name
