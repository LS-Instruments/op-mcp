"""scripts/coverage_badge.py writes the coverage badge's data (#198)."""

import importlib.util
import json
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "coverage_badge", ROOT / "scripts" / "coverage_badge.py"
)
assert _spec and _spec.loader
coverage_badge = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(coverage_badge)


def _report(tmp_path: Path, covered: int, valid: int) -> Path:
    path = tmp_path / "coverage.xml"
    path.write_text(
        f'<?xml version="1.0" ?><coverage lines-valid="{valid}" '
        f'lines-covered="{covered}" line-rate="0"></coverage>',
        encoding="utf-8",
    )
    return path


def test_the_total_comes_from_the_line_counts(tmp_path):
    assert coverage_badge.total(_report(tmp_path, 947, 1000)) == pytest.approx(94.7)


def test_an_empty_report_is_zero(tmp_path):
    assert coverage_badge.total(_report(tmp_path, 0, 0)) == 0.0


def test_the_floor_is_pyprojects_fail_under():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert coverage_badge.floor() == config["tool"]["coverage"]["report"]["fail_under"]


@pytest.mark.parametrize(
    ("percent", "message", "color"),
    [
        (94.7, "95%", "brightgreen"),
        (93.0, "93%", "brightgreen"),
        (92.6, "93%", "brightgreen"),  # passes CI: coverage rounds it to 93
        (92.4, "92%", "red"),
        (99.7, "99%", "brightgreen"),  # never 100% unless it is
    ],
)
def test_the_badge_is_red_where_ci_fails(percent, message, color):
    badge = coverage_badge.badge(percent, 93)
    assert badge == {
        "schemaVersion": 1,
        "label": "coverage",
        "message": message,
        "color": color,
    }


def test_main_prints_the_endpoint_json(tmp_path, capsys):
    assert coverage_badge.main(["x", str(_report(tmp_path, 95, 100))]) == 0
    assert json.loads(capsys.readouterr().out)["message"] == "95%"


def test_only_the_badge_job_writes_and_only_from_main():
    """The tests run pull requests' code, so they keep a read-only token; the
    job that pushes runs no code from the repository."""
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    assert ci["permissions"] == {"contents": "read"}
    writers = {
        name
        for name, job in ci["jobs"].items()
        if "write" in (job.get("permissions") or {}).values()
    }
    assert writers == {"coverage-badge"}
    job = ci["jobs"]["coverage-badge"]
    assert job["needs"] == "test"
    assert job["if"] == "github.event_name == 'push' && github.ref == 'refs/heads/main'"
    assert job["permissions"] == {"contents": "write"}
    assert job["continue-on-error"] is True  # a failed push leaves main green
    assert not any("checkout" in step.get("uses", "") for step in job["steps"])
