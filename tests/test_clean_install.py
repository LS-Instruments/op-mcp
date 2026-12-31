"""The Clean install workflow tests a pull request's own wheel even when the
newest release on PyPI doesn't install (#234, from the #207 review).

On a pull request the install job checks two things: the newest op-mcp on
PyPI, which the pull request can't change, and the wheel built from the pull
request. A PyPI failure mustn't hide the second: the wheel's steps run after a
failed PyPI step, need nothing from it, and the PyPI failure is still
reported. The `Which Python` step runs here in bash, from the parsed workflow.
No network.
"""

import json
import subprocess
from pathlib import Path

import pytest
import yaml
from system_env import posix_only

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = yaml.safe_load(
    (ROOT / ".github" / "workflows" / "install-smoke.yml").read_text(encoding="utf-8")
)
STEPS = WORKFLOW["jobs"]["install"]["steps"]
BY_ID = {step["id"]: step for step in STEPS if "id" in step}
REPORT = next(step for step in STEPS if step.get("name") == "Report a failure")
PYPI_STEPS = ["what", "pypi", "plugin"]  # the newest release, from PyPI
WHEEL_STEPS = ["wheel", "pr", "pr-plugin"]  # the pull request's own wheel


def _condition(step: dict) -> str:
    condition = " ".join(str(step.get("if", "")).split())
    return condition.removeprefix("${{ ").removesuffix(" }}")


def test_the_steps_are_where_the_tests_expect_them():
    order = [step.get("id") for step in STEPS]
    assert max(map(order.index, PYPI_STEPS)) < min(map(order.index, WHEEL_STEPS))
    assert order.index("python") < order.index("what")


@pytest.mark.parametrize("step", WHEEL_STEPS)
def test_a_wheel_step_runs_after_a_failed_pypi_step(step: str):
    """Without a status function an `if:` means success() && ..., and a
    failed step before it skips it. !cancelled() runs it after a failure, but
    not when the run is cancelled."""
    condition = _condition(BY_ID[step])
    assert condition.startswith("!cancelled() && github.event_name == 'pull_request'")
    assert "||" not in condition
    assert not {"success()", "failure()", "always()"} & set(condition.split())


@pytest.mark.parametrize("step", WHEEL_STEPS)
def test_a_wheel_step_needs_nothing_from_pypi(step: str):
    text = json.dumps(BY_ID[step])
    assert not [other for other in PYPI_STEPS if f"steps.{other}." in text]


@pytest.mark.parametrize("step", WHEEL_STEPS)
def test_a_wheel_step_runs_only_on_a_known_python(step: str):
    """After a failed checkout or setup the "Which Python" step doesn't run,
    and neither do the wheel steps: no second, noisier error."""
    assert "steps.python.outcome == 'success'" in _condition(BY_ID[step])


@pytest.mark.parametrize("step", ["pr", "pr-plugin"])
def test_a_wheel_step_runs_only_on_what_it_needs(step: str):
    """After a failure it runs only on a built wheel and a known Python, so a
    failed build isn't reported twice and the pinned job never installs on
    uv's default Python by mistake."""
    condition = _condition(BY_ID[step])
    assert "steps.wheel.outcome == 'success'" in condition
    assert "steps.python.outcome == 'success'" in condition
    assert BY_ID[step]["env"]["PYTHON_ARGS"] == "${{ steps.python.outputs.args }}"


def test_the_wheel_must_install_in_the_pinned_jobs():
    assert "continue-on-error" not in BY_ID["wheel"]
    assert BY_ID["pr"]["continue-on-error"] == "${{ matrix.python == 'uv-default' }}"
    assert "continue-on-error" not in BY_ID["pr-plugin"]


def test_a_pypi_failure_is_still_reported():
    """The lookup fails the job; a failed install fails the nightly run and,
    on a pull request, shows as a warning (#272)."""
    assert "continue-on-error" not in BY_ID["what"]
    assert BY_ID["pypi"]["continue-on-error"] == (
        "${{ matrix.python == 'uv-default' || github.event_name == 'pull_request' }}"
    )
    assert BY_ID["plugin"]["continue-on-error"] == (
        "${{ github.event_name == 'pull_request' }}"
    )
    condition = _condition(REPORT)
    for reported in ["failure()", "steps.pypi.outcome == 'failure'"]:
        assert reported in condition
    assert "steps.plugin.outcome == 'failure'" in condition
    assert "The newest op-mcp on PyPI no longer installs" in REPORT["run"]


def test_the_python_step_needs_no_network():
    assert "curl" not in BY_ID["python"]["run"]
    assert "continue-on-error" not in BY_ID["python"]


@pytest.mark.parametrize(
    ("mode", "args"),
    [
        (
            "pinned",
            f"--python {(ROOT / '.python-version').read_text(encoding='utf-8').strip()}",
        ),
        ("uv-default", ""),
    ],
)
def test_the_python_step_picks_the_python(tmp_path: Path, mode: str, args: str):
    posix_only("/bin/bash")
    output = tmp_path / "output"
    subprocess.run(
        ["bash", "-eo", "pipefail", "-c", BY_ID["python"]["run"]],
        cwd=ROOT,
        env={"MODE": mode, "GITHUB_OUTPUT": str(output), "PATH": "/usr/bin:/bin"},
        check=True,
        capture_output=True,
    )
    assert output.read_text(encoding="utf-8") == f"args={args}\n"


def _report(tmp_path: Path, **outcomes: str) -> tuple[str, str]:
    """Run "Report a failure" in bash: its warnings, and its summary line."""
    posix_only("/bin/bash")
    summary = tmp_path / "summary"
    env = {"WHAT": "success", "PYPI": "success", "PLUGIN": "success", "PR": "skipped"}
    env |= outcomes
    result = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", REPORT["run"]],
        env={
            **env,
            "EVENT": "pull_request",
            "RUNNER_OS": "Linux",
            "GITHUB_STEP_SUMMARY": str(summary),
            "PATH": "/usr/bin:/bin",
        },
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.stdout, summary.read_text(encoding="utf-8")


@pytest.mark.parametrize("mode", ["pinned", "uv-default"])
def test_a_failed_lookup_is_reported_as_one(tmp_path: Path, mode: str):
    """A failed lookup skips the PyPI installs: the warning says the lookup
    failed, not that an install did."""
    warnings, summary = _report(
        tmp_path, MODE=mode, WHAT="failure", PYPI="skipped", PLUGIN="skipped"
    )
    assert summary == f"- Linux, {mode}: **failed**, see the log\n"
    assert warnings.count("::warning") == 1
    assert "::warning title=The PyPI lookup failed::" in warnings


@pytest.mark.parametrize(
    ("outcomes", "warned"),
    [
        ({"PYPI": "failure"}, True),
        ({"PR": "failure"}, True),
        ({"PR": "success"}, False),  # e.g. the wheel build failed
    ],
)
def test_the_uv_default_warning_needs_a_failed_install(
    tmp_path: Path, outcomes: dict[str, str], warned: bool
):
    warnings, _ = _report(tmp_path, MODE="uv-default", **outcomes)
    assert ("Install with uv's default Python fails" in warnings) is warned
